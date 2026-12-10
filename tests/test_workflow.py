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

from asset_library import build_library_from_shared_dir, check_shared_reviews  # noqa: E402
from layout_utils import layout_snapshot, sha256_file  # noqa: E402
from shared_resource_review import load_batch  # noqa: E402
from workflow import workflow  # noqa: E402


class WorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name) / "workflow-test"
        self.project.mkdir()
        self.source = self.project / "home.png"
        Image.new("RGBA", (24, 20), "red").save(self.source)
        self.page = dict(
            id="page-home", kind="page", screen_id="home", status="approved",
            approved=True, path="home.png", source_type="user-supplied",
            provenance="Uploaded source page", dimensions=[24, 20],
            sha256=sha256_file(self.source),
        )
        self.write("contracts/screen-contract.yaml", {"screens": [{"id": "home"}]})
        self.assets = [self.page]
        self.save_assets()
        self.approvals: list[dict] = []
        self.approve("constraints", "project")
        for gate in ("page-selection", "page-final"):
            self.approve(gate, "home", asset=self.page["id"], asset_sha256=self.page["sha256"])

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

    def test_cli_status_is_read_only_and_waits_for_direct_layer_split(self) -> None:
        (self.project / "tasks.md").write_text("- [x] Done\n", encoding="utf-8")
        before = {p: sha256_file(p) for p in self.project.rglob("*") if p.is_file()}
        output = subprocess.check_output(
            [sys.executable, str(ROOT / "scripts/workflow.py"), "status", str(self.project)],
            text=True,
        )
        status = json.loads(output)
        self.assertEqual((status["next"]["state"], status["next"]["step"]), ("needs-agent", "direct-layer-split"))
        self.assertEqual({p: sha256_file(p) for p in self.project.rglob("*") if p.is_file()}, before)

    def test_missing_approvals_or_source_block_pages_before_layer_split(self) -> None:
        self.approvals.pop()
        self.write("contracts/approvals.yaml", {"approvals": self.approvals})
        nxt = workflow(self.project)["next"]
        self.assertEqual((nxt["state"], nxt["missing_gates"]), ("needs-user", ["page-final"]))
        self.approvals[-1].pop("source", None)
        Image.new("RGBA", (24, 20), "blue").save(self.source)
        self.assertEqual(workflow(self.project)["next"]["step"], "register-source")
        self.page["sha256"] = sha256_file(self.source)
        self.save_assets()
        self.approve("page-final", "home", asset=self.page["id"], asset_sha256=self.page["sha256"])
        self.page.update(source_type="generated", status="generated", approved=False)
        another = dict(self.page, id="page-home-alt", path="alternate.png")
        (self.project / "alternate.png").write_bytes(self.source.read_bytes())
        self.assets.append(another)
        self.save_assets()
        self.approvals = self.approvals[:1]
        self.write("contracts/approvals.yaml", {"approvals": self.approvals})
        self.assertEqual(workflow(self.project)["next"]["step"], "page-selection")

    def test_single_page_v3_layout_source_kebab_matching_and_delivery_binding(self) -> None:
        self.write("contracts/component-contract.yaml", {"components": [
            {"id": "btn-green", "reusable": True},
        ]})
        layer_path = self.project / "layers_1to1" / "01_bg.png"
        layer_path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (24, 20), "red").save(layer_path)

        # Single-page layout missing screen_id and referencing other screen source must be rejected (P2 fix).
        other_src = self.project / "other.png"
        Image.new("RGB", (24, 20), "blue").save(other_src)
        layout = {
            "schema_version": 3,
            "canvas": {"width": 24, "height": 20},
            "coordinateOrigin": "top-left",
            "source": "other.png",
            "layers": [{"zIndex": 0, "id": "bg", "file": "layers_1to1/01_bg.png", "x": 0, "y": 0, "width": 24, "height": 20}],
        }
        self.write("layout.json", layout)
        bad = workflow(self.project)
        self.assertEqual(bad["pages"]["home"]["state"], "needs-agent")

        # Valid source + kebab-case component 'btn-green' matching snake_case 'btn_green.png' (P1 #7).
        layout["source"] = "home.png"
        self.write("layout.json", layout)
        shared_png = self.project / "assets" / "shared" / "layers" / "btn_green.png"
        shared_png.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGBA", (8, 8), (0, 200, 0, 255)).save(shared_png)
        build_library_from_shared_dir(self.project / "contracts" / "asset-library.json", shared_png.parent)

        status = workflow(self.project)
        self.assertEqual(status["pages"]["home"]["state"], "complete")
        self.assertEqual(status["shared"]["state"], "complete")
        self.assertEqual(status["next"]["step"], "prepare-delivery")

        # Package + delivery snapshot binding & stale detection.
        package = self.project / "delivery.zip"
        with ZipFile(package, "w") as archive:
            archive.write(self.project / "layout.json", "layout.json")
            archive.write(layer_path, "layers_1to1/01_bg.png")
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

        layout["layers"][0]["x"] += 1
        self.write("layout.json", layout)
        self.assertEqual(workflow(self.project)["next"]["step"], "delivery")
        layout["layers"][0]["x"] -= 1
        self.write("layout.json", layout)
        Image.new("RGB", (24, 20), "green").save(layer_path)
        self.assertEqual(workflow(self.project)["next"]["step"], "delivery")

    def test_multipage_v3_invalid_entry_conflicting_source_and_shared_batch_gate(self) -> None:
        shop_source = self.project / "shop.png"
        Image.new("RGBA", (24, 20), "green").save(shop_source)
        shop_page = dict(
            id="page-shop", kind="page", screen_id="shop", status="approved",
            approved=True, path="shop.png", source_type="user-supplied",
            provenance="Uploaded shop page", dimensions=[24, 20], sha256=sha256_file(shop_source),
        )
        self.assets.append(shop_page)
        self.save_assets()
        self.write("contracts/screen-contract.yaml", {"screens": [{"id": "home"}, {"id": "shop"}]})
        self.write("contracts/component-contract.yaml", {"components": [{"id": "shared_btn", "reusable": True}]})
        for gate in ("page-selection", "page-final"):
            self.approve(gate, "shop", asset=shop_page["id"], asset_sha256=shop_page["sha256"])

        shared_png = self.project / "assets" / "shared" / "layers" / "shared_btn.png"
        shared_png.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGBA", (10, 6), (20, 200, 50, 255)).save(shared_png)
        lib = build_library_from_shared_dir(self.project / "contracts" / "asset-library.json", shared_png.parent)

        # Invalid escaping entry_layout in index MUST NOT raise UnboundLocalError (P1 #2).
        for pid, src_name, color in (("home", "home.png", "red"), ("shop", "shop.png", "green")):
            p1to1 = self.project / "pages" / pid / "layers_1to1"
            p1to1.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (24, 20), color).save(p1to1 / "01_bg.png")
            self.write(f"pages/{pid}/layout.json", {
                "schema_version": 3,
                "screen_id": pid,
                "canvas": {"width": 24, "height": 20},
                "coordinateOrigin": "top-left",
                "source": src_name,
                "layers": [{"zIndex": 0, "id": "bg", "file": f"pages/{pid}/layers_1to1/01_bg.png", "x": 0, "y": 0, "width": 24, "height": 20}],
            })
        self.write("layout.json", {
            "schema_version": 3,
            "pages": [
                {"page_id": "home", "layout_path": "../escape.json", "source": "home.png"},
                {"page_id": "shop", "layout_path": "pages/shop/layout.json", "source": "home.png"},  # wrong source for shop
            ],
        })
        invalid_status = workflow(self.project)
        self.assertEqual((invalid_status["next"]["state"], invalid_status["next"]["step"]), ("needs-agent", "prepare-delivery"))

        # Valid index + ZIP advances to delivery.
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

        # Explicit shared-review batch_id in approvals cannot fall back to another batch (P2 #2).
        manifest_name = "shared-review/manifest.json"
        image = {"path": "../home.png", "sha256": self.page["sha256"], "size": [24, 20]}
        items = [dict(id="shared_btn", index=1, name="shared_btn", resource_id="shared_btn", component_id="shared_btn",
                      state="default", candidate=image, reference=image)]
        manifest = self.write(manifest_name, {"project_id": self.project.name, "items": items})
        batch = load_batch(manifest, manifest.with_name("index.html"), self.project)
        result_name = f"shared-review/review-result-{batch['batch_id']}.json"
        self.write(result_name, {
            "type": "shared-resource-human-review", "batch_id": batch["batch_id"], "project_id": self.project.name,
            "submitted_at": "2026-01-01", "items": [dict(items[0], status="reject", note="Fix edge")], "regenerate": [],
        })
        self.approve("shared-assets", "shared-v1", review_manifest=manifest_name, review_result=result_name)
        rej = workflow(self.project)["next"]
        self.assertEqual(rej["step"], "regenerate-shared")
        self.assertEqual(rej["regenerate"][0]["id"], "shared_btn")

        # Explicit batch_id on asset cannot fall back to another batch (P2 #2).
        with self.assertRaisesRegex(ValueError, "nonexistent_batch: missing user shared-assets approval"):
            check_shared_reviews(self.project, [{**lib["assets"][0], "shared": True, "batch_id": "nonexistent_batch"}])


if __name__ == "__main__":
    unittest.main()
