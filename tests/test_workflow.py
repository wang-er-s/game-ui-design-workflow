from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

import yaml
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from layout_review_server import layout_snapshot  # noqa: E402
from shared_resource_review import load_batch  # noqa: E402
from split_sprite_sheet import file_digest, regions_digest  # noqa: E402
from workflow import workflow  # noqa: E402


class WorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name) / "workflow-test"
        self.page = dict(id="page-home", kind="page", screen_id="home", status="approved",
                         approved=True, path="home.png", source_type="user-supplied",
                         provenance="Uploaded source page", dimensions=[24, 20])
        self.source = self.project / self.page["path"]
        self.project.mkdir()
        Image.new("RGBA", (24, 20), "red").save(self.source)
        self.page["sha256"] = file_digest(self.source)
        self.write("contracts/screen-contract.yaml", {"screens": [{"id": "home"}]})
        self.assets = [self.page]
        self.save_assets()
        self.approvals = []
        self.approve("constraints", "project")
        for gate in ("page-selection", "page-final"):
            self.approve(gate, "home", asset=self.page["id"], asset_sha256=self.page["sha256"])
        self.regions = {"image_size": [24, 20], "regions": [{"region_id": "button", "bbox": [2, 3, 8, 6]}]}
        self.review_regions()

    def write(self, name: str, data: dict) -> Path:
        path = self.project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data) if path.suffix == ".json" else yaml.safe_dump(data), encoding="utf-8")
        return path

    def save_assets(self) -> None:
        self.write("contracts/asset-manifest.yaml", {"assets": self.assets})

    def approve(self, gate: str, target: str, **details: str) -> None:
        self.approvals.append(dict(gate=gate, target=target, quote="Approved this version",
                                   recorded_at="2026-01-01", **details))
        self.write("contracts/approvals.yaml", {"project_id": self.project.name, "approvals": self.approvals})

    def review_regions(self) -> None:
        self.regions["confirmation"] = dict(confirmed_at="2026-01-01", reviewed_by="user",
                                            source_sha256=file_digest(self.source),
                                            regions_sha256=regions_digest(self.regions))
        self.write("sprite-regions.json", self.regions)

    def test_cli_status_is_read_only_and_resume_reuses_the_cut(self) -> None:
        (self.project / "tasks.md").write_text("- [x] Everything done\n", encoding="utf-8")
        before = {p: file_digest(p) for p in self.project.rglob("*") if p.is_file()}
        args = [sys.executable, str(ROOT / "scripts/workflow.py")]
        output = subprocess.check_output([*args, "status", str(self.project)], text=True)
        ready = json.loads(output)["next"]
        self.assertEqual((ready["state"], ready["step"]), ("ready", "reference-cut"))
        self.assertEqual({p: file_digest(p) for p in self.project.rglob("*") if p.is_file()}, before)

        output = subprocess.check_output([*args, "resume", str(self.project)], text=True)
        cut = json.loads(output)["pages"]["home"]
        self.assertTrue(cut["wrote"])
        manifest = self.project / cut["manifest"]
        parsed = yaml.safe_load(manifest.read_text())
        self.assertEqual(parsed["placements"][0]["bbox"], [2, 3, 8, 6])
        package = self.project / cut["package"]
        digests = (file_digest(manifest), file_digest(package))
        again = workflow(self.project, resume=True)["pages"]["home"]
        self.assertEqual(again["state"], "complete")
        self.assertEqual((again["manifest"], again["package"]), (cut["manifest"], cut["package"]))
        self.assertNotIn("wrote", again)
        self.assertEqual((file_digest(manifest), file_digest(package)), digests)

    def test_draft_and_agent_review_wait_for_user(self) -> None:
        region_file = self.project / "sprite-regions.json"
        region_file.rename(self.project / "draft.json")
        self.write("review-pages.json", {"pages": [dict(id="home", source="home.png", regions=region_file.name, draft="draft.json")]})
        for reviewer in (None, "agent"):
            if reviewer:
                self.regions["confirmation"]["reviewed_by"] = reviewer
                self.write(region_file.name, self.regions)
            step = workflow(self.project, resume=True)["next"]
            self.assertEqual((step["state"], step["step"]), ("needs-user", "review-regions"))
            self.assertFalse((self.project / "references").exists())
        self.review_regions()
        self.assertTrue(workflow(self.project, resume=True)["pages"]["home"]["wrote"])

    def test_review_changes_and_damage_create_new_versions(self) -> None:
        first = workflow(self.project, resume=True)["pages"]["home"]
        package = self.project / first["package"]
        package.write_bytes(b"damaged ZIP")
        repaired = workflow(self.project, resume=True)["pages"]["home"]
        self.assertTrue(repaired["wrote"])
        self.assertNotEqual(repaired["package"], first["package"])
        self.assertEqual(package.read_bytes(), b"damaged ZIP")
        self.regions["regions"][0]["bbox"] = [2, 3, 9, 6]
        self.write("sprite-regions.json", self.regions)
        self.assertEqual(workflow(self.project, resume=True)["next"]["step"], "review-regions")
        self.review_regions()
        new = workflow(self.project, resume=True)["pages"]["home"]
        self.assertTrue(new["wrote"])
        self.assertNotEqual(new["manifest"], repaired["manifest"])
        self.assertTrue((self.project / repaired["package"]).is_file())

    def test_resume_requires_real_approvals_for_current_source(self) -> None:
        self.approvals[-1]["source"] = "test"
        self.write("contracts/approvals.yaml", {"approvals": self.approvals})
        result = workflow(self.project, resume=True)["next"]
        self.assertEqual((result["state"], result["missing_gates"]), ("needs-user", ["page-final"]))
        self.assertFalse((self.project / "references").exists())
        self.approvals[-1].pop("source")
        Image.new("RGBA", (24, 20), "blue").save(self.source)
        self.assertEqual(workflow(self.project, resume=True)["next"]["step"], "register-source")
        self.page["sha256"] = file_digest(self.source)
        self.save_assets()
        self.approve("page-final", "home", asset=self.page["id"], asset_sha256=self.page["sha256"])
        result = workflow(self.project, resume=True)["next"]
        self.assertEqual((result["state"], result["missing_gates"]), ("needs-user", ["page-selection"]))
        self.assertFalse((self.project / "references").exists())

    def test_ready_original_can_resume_while_another_page_needs_input(self) -> None:
        self.write("contracts/screen-contract.yaml", {"screens": [{"id": "shop"}, {"id": "home"}]})
        self.write("review-pages.json", {"pages": [{"id": "home", "source": "home.png",
                                                    "regions": "sprite-regions.json"}]})
        result = workflow(self.project, resume=True)
        self.assertEqual((result["next"]["screen_id"], result["next"]["state"]), ("shop", "missing-input"))
        self.assertTrue(result["pages"]["home"]["wrote"])

    def test_generated_pages_still_require_selection_and_manual_cut(self) -> None:
        self.page.update(source_type="generated", status="generated", approved=False)
        another = dict(self.page, id="page-home-alt", path="alternate.png")
        (self.project / "alternate.png").write_bytes(self.source.read_bytes())
        self.assets.append(another)
        self.save_assets()
        self.approvals = self.approvals[:1]
        self.write("contracts/approvals.yaml", {"approvals": self.approvals})
        self.assertEqual(workflow(self.project, resume=True)["next"]["step"], "page-selection")
        self.approve("page-selection", "home", asset=self.page["id"], asset_sha256=self.page["sha256"])
        self.assertEqual(workflow(self.project, resume=True)["next"]["step"], "page-final")
        self.approve("page-final", "home", asset=self.page["id"], asset_sha256=self.page["sha256"])
        self.assertEqual(workflow(self.project, resume=True)["next"]["step"], "register-approved-page")
        self.page.update(status="approved", approved=True)
        self.save_assets()
        result = workflow(self.project, resume=True)["next"]
        self.assertEqual((result["state"], result["step"]), ("needs-agent", "reference-cut"))
        self.assertFalse((self.project / "references").exists())

    def test_shared_queue_uses_only_rejected_items_in_a_current_submission(self) -> None:
        self.regions["regions"][0].update(shared=True, component_id="button", state="normal")
        self.review_regions()
        result = workflow(self.project, resume=True)
        self.assertEqual(result["pages"]["home"]["shared_keys"], ["button@normal"])
        self.assertEqual(result["next"]["step"], "prepare-shared-review")
        image = {"path": "../home.png", "sha256": self.page["sha256"], "size": [24, 20]}
        items = [dict(id=name, index=i, name=name, resource_id=name, component_id=name, state="normal",
                      candidate=image, reference=image) for i, name in enumerate(("badge", "button"), 1)]
        manifest_name = "shared-review/manifest.json"
        manifest = self.write(manifest_name, {"project_id": self.project.name, "items": items})
        batch = load_batch(manifest, manifest.with_name("index.html"), self.project)
        self.assertEqual(workflow(self.project)["next"]["state"], "needs-user")
        submission = dict(type="shared-resource-human-review", batch_id=batch["batch_id"], project_id=self.project.name,
                          submitted_at="2026-01-01", items=[dict(items[0], status="pass"),
                                                            dict(items[1], status="reject", note="Fix edge")],
                          regenerate=[{"id": "badge"}])
        result_name = f"shared-review/review-result-{batch['batch_id']}.json"
        self.write(result_name, submission)
        self.assertEqual(workflow(self.project)["next"]["step"], "record-shared-review")
        self.approve("shared-assets", "shared-v1", review_manifest=manifest_name, review_result=result_name)
        result = workflow(self.project)["next"]
        self.assertEqual(result["step"], "regenerate-shared")
        self.assertEqual([(item["id"], item["note"]) for item in result["regenerate"]], [("button", "Fix edge")])
        submission["batch_id"] = "stale"
        self.write(result_name, submission)
        result = workflow(self.project)["next"]
        self.assertEqual((result["state"], result["step"]), ("needs-user", "shared-assets"))
        self.assertNotIn("regenerate", result)

    def test_delivery_approval_binds_layout_images_and_zip(self) -> None:
        workflow(self.project, resume=True)
        Image.new("RGBA", (3, 3), "red").save(self.project / "button.png")
        layout = dict(schema_version=1, coordinate_system="top-left", pages=[
            dict(id="home", size=[24, 20], source="home.png", nodes=[
                dict(id="button", bbox=[2, 3, 3, 3], asset="button.png"),
            ]),
        ])
        self.write("layout.json", layout)
        package = self.project / "delivery.zip"
        with ZipFile(package, "w") as archive:
            archive.write(self.project / "button.png", "button.png")
        self.assets.append(dict(id="delivery", kind="package", status="generated", path=package.name))
        self.save_assets()
        pending = workflow(self.project)["next"]
        self.assertEqual((pending["state"], pending["step"]), ("needs-user", "delivery"))
        snapshot = pending["snapshots"][0]
        self.assertEqual((snapshot["layout_sha256"], snapshot["images_sha256"]), layout_snapshot(self.project, layout))
        self.approve(**snapshot)
        self.assertEqual(workflow(self.project)["next"]["step"], "register-delivery")
        self.assets[-1].update(status="approved", approved=True)
        self.save_assets()
        self.assertEqual(workflow(self.project)["next"]["step"], "validate-delivery")

        layout["pages"][0]["nodes"][0]["bbox"][0] += 1
        self.write("layout.json", layout)
        self.assertEqual(workflow(self.project)["next"]["step"], "delivery")
        layout["pages"][0]["nodes"][0]["bbox"][0] -= 1
        self.write("layout.json", layout)
        Image.new("RGBA", (3, 3), "blue").save(self.project / "button.png")
        self.assertEqual(workflow(self.project)["next"]["step"], "delivery")
        Image.new("RGBA", (3, 3), "red").save(self.project / "button.png")
        with ZipFile(package, "a") as archive:
            archive.writestr("version.txt", "changed")
        self.assertEqual(workflow(self.project)["next"]["step"], "delivery")
