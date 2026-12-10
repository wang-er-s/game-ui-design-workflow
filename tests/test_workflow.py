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

    def test_direct_layer_split_single_page_with_reusable_components_skips_shared_review(self) -> None:
        (self.project / "sprite-regions.json").unlink()
        self.write("contracts/component-contract.yaml", {"components": [
            {"id": "btn_green", "reusable": True},
            {"id": "icon_video", "reusable": True},
        ]})
        layer_path = self.project / "layers_1to1" / "01_bg.png"
        layer_path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (24, 20), "blue").save(layer_path)
        self.write("layout.json", {
            "schema_version": 3,
            "screen_id": "home",
            "canvas": {"width": 24, "height": 20},
            "coordinateOrigin": "top-left",
            "source": "home.png",
            "layers": [{"zIndex": 0, "id": "bg", "file": "layers_1to1/01_bg.png", "x": 0, "y": 0, "width": 24, "height": 20}],
        })
        status = workflow(self.project)
        self.assertEqual(status["pages"]["home"]["step"], "direct-layer-split")
        self.assertEqual(status["shared"]["state"], "complete")
        self.assertEqual(status["next"]["step"], "prepare-delivery")

    def test_multipage_direct_layer_split_per_page_layouts_shared_library_and_index(self) -> None:
        (self.project / "sprite-regions.json").unlink()
        # Add a second screen `shop` alongside `home`.
        shop_source = self.project / "shop.png"
        Image.new("RGBA", (24, 20), "green").save(shop_source)
        shop_page = dict(
            id="page-shop", kind="page", screen_id="shop", status="approved",
            approved=True, path="shop.png", source_type="user-supplied",
            provenance="Uploaded shop page", dimensions=[24, 20], sha256=file_digest(shop_source),
        )
        self.assets.append(shop_page)
        self.save_assets()
        self.write("contracts/screen-contract.yaml", {"screens": [{"id": "home"}, {"id": "shop"}]})
        self.write("contracts/component-contract.yaml", {"components": [{"id": "shared_btn", "reusable": True}]})
        for gate in ("page-selection", "page-final"):
            self.approve(gate, "shop", asset=shop_page["id"], asset_sha256=shop_page["sha256"])

        # Shared layer directory + asset-library.json (Direct Layer Split mode, no legacy shared-review/).
        shared_png = self.project / "assets" / "shared" / "layers" / "shared_btn.png"
        shared_png.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGBA", (10, 6), (20, 200, 50, 255)).save(shared_png)
        from asset_library import build_library_from_shared_dir  # noqa: E402
        build_library_from_shared_dir(self.project / "contracts" / "asset-library.json", shared_png.parent)

        # 1. A root layout.json for `home` MUST NOT mark `shop` complete!
        root_bg = self.project / "layers_1to1" / "bg.png"
        root_bg.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (24, 20), "red").save(root_bg)
        self.write("layout.json", {
            "schema_version": 3,
            "screen_id": "home",
            "canvas": {"width": 24, "height": 20},
            "coordinateOrigin": "top-left",
            "source": "home.png",
            "layers": [{"zIndex": 0, "id": "bg", "file": "layers_1to1/bg.png", "x": 0, "y": 0, "width": 24, "height": 20}],
        })
        partial = workflow(self.project)
        self.assertEqual(partial["pages"]["home"]["state"], "complete")
        self.assertEqual(partial["pages"]["shop"]["state"], "needs-agent")
        self.assertEqual(partial["pages"]["shop"]["step"], "direct-layer-split")
        (self.project / "layout.json").unlink()

        # 2. Per-page pages/<screen_id>/layout.json + layers_1to1/ marks each page complete (never review-regions).
        for pid, src_name, color in (("home", "home.png", "red"), ("shop", "shop.png", "green")):
            p1to1 = self.project / "pages" / pid / "layers_1to1"
            p1to1.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (24, 20), color).save(p1to1 / "01_bg.png")
            Image.new("RGBA", (10, 6), (20, 200, 50, 255)).save(p1to1 / "02_btn.png")
            self.write(f"pages/{pid}/layout.json", {
                "schema_version": 3,
                "screen_id": pid,
                "canvas": {"width": 24, "height": 20},
                "coordinateOrigin": "top-left",
                "source": src_name,
                "layers": [
                    {"zIndex": 0, "id": "bg", "file": f"pages/{pid}/layers_1to1/01_bg.png", "x": 0, "y": 0, "width": 24, "height": 20},
                    {"zIndex": 10, "id": "btn", "file": f"pages/{pid}/layers_1to1/02_btn.png", "shared_ref": "shared_btn", "x": 7, "y": 7, "width": 10, "height": 6},
                ],
            })

        # Before root multi-page index layout.json exists, both pages & shared are complete, delivery reports 2/2 layouts.
        status = workflow(self.project)
        self.assertEqual(status["pages"]["home"]["step"], "direct-layer-split")
        self.assertEqual(status["pages"]["shop"]["step"], "direct-layer-split")
        self.assertEqual(status["shared"]["state"], "complete")
        self.assertEqual(status["shared"]["shared_count"], 1)
        self.assertEqual(status["next"]["step"], "prepare-delivery")
        self.assertEqual(status["next"]["complete_layouts"], 2)
        self.assertEqual(status["next"]["total_pages"], 2)

        # 3. With a multi-page v3 layout index + candidate ZIP, workflow advances cleanly to user delivery approval!
        index_layout = {
            "schema_version": 3,
            "coordinateOrigin": "top-left",
            "pages": [
                {"page_id": "home", "layout_path": "pages/home/layout.json", "source": "home.png"},
                {"page_id": "shop", "layout_path": "pages/shop/layout.json", "source": "shop.png"},
            ],
        }
        self.write("layout.json", index_layout)
        package = self.project / "delivery.zip"
        with ZipFile(package, "w") as archive:
            archive.write(self.project / "layout.json", "layout.json")
        self.assets.append(dict(id="pkg-all", kind="package", screen_id="shared", status="generated", path=package.name))
        self.save_assets()

        ready = workflow(self.project)["next"]
        self.assertEqual((ready["state"], ready["step"]), ("needs-user", "delivery"))
        snap = ready["snapshots"][0]
        self.assertEqual((snap["layout_sha256"], snap["images_sha256"]), layout_snapshot(self.project, index_layout))

        # Removing pages/home/layout.json marks home incomplete even though layers_1to1 PNGs still exist!
        (self.project / "pages/home/layout.json").unlink()
        stale_status = workflow(self.project)
        self.assertEqual(stale_status["pages"]["home"]["state"], "needs-agent")
        self.assertEqual(stale_status["pages"]["home"]["step"], "direct-layer-split")
        self.assertNotEqual(stale_status["next"]["step"], "delivery")
