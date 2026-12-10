from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "install.sh"
SKILL_NAMES = {path.parent.name for path in (ROOT / "skills").glob("*/SKILL.md")}


def _find_posix_sh() -> str | None:
    candidates: list[str] = []
    found = shutil.which("sh")
    if found:
        candidates.append(found)
    for path in (
        r"C:\Program Files\Git\bin\sh.exe",
        r"C:\Program Files\Git\usr\bin\sh.exe",
        r"C:\Program Files (x86)\Git\bin\sh.exe",
    ):
        if Path(path).is_file() and path not in candidates:
            candidates.append(path)
    for candidate in candidates:
        try:
            probe = subprocess.run([candidate, "-c", "true"], capture_output=True, check=False)
            if probe.returncode == 0:
                return candidate
        except OSError:
            continue
    return None


SH_BIN = _find_posix_sh()


@unittest.skipUnless(SH_BIN is not None, "POSIX sh is unavailable on this host")
class InstallScriptTests(unittest.TestCase):
    def run_installer(
        self, *args: str, env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        assert SH_BIN is not None
        return subprocess.run(
            [SH_BIN, str(INSTALLER), *args],
            cwd=ROOT,
            env=env,
            text=True,
            capture_output=True,
            check=False,
        )

    def test_installs_all_skills_into_project(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp)

            result = self.run_installer("--project", str(project))

            self.assertEqual(result.returncode, 0, result.stderr)
            installed = sorted((project / ".cursor" / "skills").glob("*/SKILL.md"))
            self.assertEqual({path.parent.name for path in installed}, SKILL_NAMES)
            skill = project / ".cursor" / "skills" / "game-ui-component-breakdown"
            self.assertTrue((skill / "scripts" / "regenerate_asset.py").is_file())
            self.assertTrue(
                {"layer-bg", "layer-element"}.issubset(
                    {path.stem for path in (skill / "references" / "regeneration-prompts").glob("*.txt")}
                )
            )
            wf = project / ".cursor" / "skills" / "game-ui-workflow"
            self.assertTrue((wf / "references" / "subagent-execution.md").is_file())

    def test_existing_skills_are_skipped_without_force(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp)
            self.assertEqual(
                self.run_installer("--project", str(project)).returncode,
                0,
            )

            result = self.run_installer("--project", str(project))

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(f"0 installed, {len(SKILL_NAMES)} skipped", result.stdout)

    def test_force_replaces_existing_skill_directory(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp)
            self.run_installer("--project", str(project))
            stale = (
                project
                / ".cursor"
                / "skills"
                / "game-ui-workflow"
                / "stale.txt"
            )
            stale.write_text("old")

            result = self.run_installer("--project", str(project), "--force")

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(stale.exists())

    def test_dry_run_does_not_create_target(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp)

            result = self.run_installer(
                "--project", str(project), "--dry-run"
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse((project / ".cursor").exists())
            self.assertIn("WOULD INSTALL", result.stdout)

    def test_personal_install_uses_home(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            env = os.environ.copy()
            env["HOME"] = temp

            result = self.run_installer("--personal", env=env)

            self.assertEqual(result.returncode, 0, result.stderr)
            installed = sorted((Path(temp) / ".cursor" / "skills").glob("*/SKILL.md"))
            self.assertEqual({path.parent.name for path in installed}, SKILL_NAMES)


if __name__ == "__main__":
    unittest.main()
