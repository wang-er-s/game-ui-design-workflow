from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('reconstruction_experiment', ROOT / 'experiments/reconstruction-fidelity/run_experiment.py')
experiment = importlib.util.module_from_spec(spec)
spec.loader.exec_module(experiment)


class IsolatedExperimentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        repo = self.root / 'fixture-repo'
        files = ['experiments/reconstruction-fidelity/run_experiment.py',
                 'experiments/reconstruction-fidelity/case.json',
                 'experiments/reconstruction-fidelity/requirements.lock',
                 'scripts/reconstruction_review.py', 'scripts/split_sprite_sheet.py', 'scripts/asset_library.py']
        for name in files:
            target = repo / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, target)
        self.source = self.root / 'original.png'
        image = Image.new('RGBA', (1080, 1920), '#234567')
        ImageDraw.Draw(image).rectangle((250, 50, 300, 120), fill='#fedcba')
        image.save(self.source)
        case_path = repo / 'experiments/reconstruction-fidelity/case.json'
        case = json.loads(case_path.read_text())
        case['source_sha256'] = experiment.sha256(self.source)
        experiment.write_json(case_path, case)
        self.cli = self.root / 'fake-image-cli.py'
        self.cli.write_text('# fixture; subprocess is mocked, never calls an API\n')
        self.config = self.root / 'config.json'
        experiment.write_json(self.config, {'provider': 'fixture', 'providers': {'fixture': {
            'baseUrl': 'https://example.invalid/v1', 'apiKey': 'fixture-only', 'model': 'fixture'}}})
        for attribute, value in [('ROOT', repo), ('HERE', case_path.parent)]:
            mock = patch.object(experiment, attribute, value)
            mock.start()
            self.addCleanup(mock.stop)
        platform_mock = patch.object(experiment.platform, 'platform', return_value='isolated-test-fixture')
        platform_mock.start()
        self.addCleanup(platform_mock.stop)

    def prepare(self, name: str = 'run') -> Path:
        output = self.root / name
        experiment.prepare(self.source, output, self.cli)
        return output

    @staticmethod
    def fake_request(argv: list[str], **kwargs) -> subprocess.CompletedProcess:
        image = Image.new('RGBA', (1024, 1024))
        ImageDraw.Draw(image).rectangle((300, 100, 699, 899), fill='yellow')
        image.save(Path(argv[argv.index('--output') + 1]))
        return subprocess.CompletedProcess(argv, 0, 'synthetic fixture\n', '')

    def test_two_preparations_have_identical_frozen_inputs_and_no_old_assets(self) -> None:
        first, second = self.prepare('first'), self.prepare('second')
        a, b = experiment.verify_frozen(first), experiment.verify_frozen(second)
        self.assertEqual(a['frozen_files'], b['frozen_files'])
        self.assertEqual(a['frozen_files']['source.png'], experiment.sha256(self.source))
        self.assertFalse((first / 'raw').exists())
        self.assertFalse((second / 'raw').exists())
        self.assertNotIn('config.json', a['frozen_files'])
        self.assertFalse(any('assets/components' in path or '/regen/' in path for path in a['frozen_files']))

    def test_existing_workspace_and_wrong_original_are_rejected(self) -> None:
        output = self.prepare()
        with self.assertRaises(FileExistsError):
            experiment.prepare(self.source, output, self.cli)
        self.source.write_bytes(b'not the frozen original')
        with self.assertRaisesRegex(ValueError, 'source does not match'):
            experiment.prepare(self.source, self.root / 'wrong', self.cli)
        self.assertFalse((self.root / 'wrong').exists())

    def test_changed_input_or_code_invalidates_the_run(self) -> None:
        for name in ('icon-input.png', 'code/scripts/reconstruction_review.py'):
            with self.subTest(name=name):
                output = self.prepare(name.replace('/', '-'))
                (output / name).write_bytes(b'tampered synthetic fixture')
                with self.assertRaisesRegex(ValueError, 'frozen input changed'):
                    experiment.verify_frozen(output)

    def test_generation_never_reuses_outputs_or_retries_a_workspace(self) -> None:
        output = self.prepare()
        with patch.object(experiment, 'check_environment'), patch.object(experiment.subprocess, 'run', side_effect=self.fake_request) as run:
            experiment.generate(output, self.config)
            self.assertEqual(run.call_count, 2)
            for call in run.call_args_list:
                argv = call.args[0]
                self.assertEqual(Path(argv[argv.index('--edit') + 1]).parent, output)
                self.assertNotIn('/raw/', argv[argv.index('--edit') + 1])
            with self.assertRaises(FileExistsError):
                experiment.generate(output, self.config)
            self.assertEqual(run.call_count, 2)
        self.assertEqual(json.loads((output / 'generation.json').read_text())['status'], 'completed')

    def test_failed_request_is_recorded_without_automatic_retry(self) -> None:
        output = self.prepare()
        with patch.object(experiment, 'check_environment'), patch.object(experiment.subprocess, 'run', return_value=subprocess.CompletedProcess([], 1, '', 'fixture failure')) as run:
            with self.assertRaisesRegex(ValueError, 'no retry'):
                experiment.generate(output, self.config)
            self.assertEqual(run.call_count, 1)
        self.assertEqual(json.loads((output / 'generation.json').read_text())['status'], 'failed')

    def test_modified_raw_output_is_rejected_before_evaluation(self) -> None:
        output = self.prepare()
        with patch.object(experiment, 'check_environment'), patch.object(experiment.subprocess, 'run', side_effect=self.fake_request):
            experiment.generate(output, self.config)
            (output / 'raw/icon.png').write_bytes(b'substituted synthetic fixture')
            with self.assertRaisesRegex(ValueError, 'never modify or substitute'):
                experiment.evaluate(output)
        self.assertFalse((output / 'evaluated').exists())

    def test_repository_code_cannot_execute_a_frozen_run(self) -> None:
        output = self.prepare()
        with self.assertRaisesRegex(ValueError, 'frozen code snapshot'):
            experiment.check_environment(output, experiment.verify_frozen(output))

    def test_roundtrip_includes_explicit_unassigned_background(self) -> None:
        output = self.prepare()
        result, report = experiment.roundtrip(output / 'source.png', output / 'regions.json', output / 'baseline')
        self.assertEqual(result.size, (1080, 1920))
        self.assertTrue(report['residual_background_added'])
        self.assertEqual(report['metrics']['changed_pixels'], 0)


if __name__ == '__main__':
    unittest.main()
