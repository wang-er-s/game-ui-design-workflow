#!/usr/bin/env python3
"""Build an offline element gallery directly from the approved home screenshot."""
import argparse
import hashlib
import json
import platform
from pathlib import Path

import PIL
from PIL import Image

HERE = Path(__file__).resolve().parent
KINDS = {"图标", "文字", "按钮", "组合", "装饰"}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def validate(catalog: dict, size: tuple[int, int]) -> None:
    if catalog.get("schema_version") != 1 or catalog.get("size") != list(size):
        raise ValueError("Catalog schema or source dimensions do not match")
    items = catalog.get("items")
    if not isinstance(items, list) or not items:
        raise ValueError("Catalog must contain elements")
    seen = set()
    for item in items:
        name = item.get("id", "")
        if not isinstance(name, str) or not name or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789-" for c in name) or name in seen:
            raise ValueError("Element IDs must be unique safe filenames")
        seen.add(name)
        if item.get("kind") not in KINDS or not all(isinstance(item.get(key), str) and item[key].strip() for key in ("name", "group")):
            raise ValueError(f"Missing element labels: {name}")
        box = item.get("bbox")
        if not isinstance(box, list) or len(box) != 4 or any(type(v) is not int for v in box):
            raise ValueError(f"Invalid integer bounds: {name}")
        x, y, width, height = box
        if min(x, y) < 0 or min(width, height) <= 0 or x + width > size[0] or y + height > size[1]:
            raise ValueError(f"Element outside source: {name}")


def build(source: Path, output: Path) -> dict:
    source = source.resolve()
    output = output.resolve()
    if output.exists():
        raise FileExistsError("Use a new empty output path; existing runs are immutable")
    catalog_bytes = (HERE / "catalog.json").read_bytes()
    template = (HERE / "viewer.html").read_text(encoding="utf-8")
    catalog = json.loads(catalog_bytes)
    if digest(source) != catalog["source_sha256"]:
        raise ValueError("Source hash does not match the approved original screenshot")
    with Image.open(source) as original:
        image = original.convert("RGB")
    validate(catalog, image.size)
    if template.count("__GALLERY_DATA__") != 1:
        raise ValueError("Expected exactly one gallery data placeholder")
    output.mkdir(parents=True, exist_ok=False)
    (output / "items").mkdir()
    (output / "code").mkdir()
    (output / "source.png").write_bytes(source.read_bytes())
    for filename in ("build.py", "catalog.json", "viewer.html"):
        (output / "code" / filename).write_bytes((HERE / filename).read_bytes())
    items = []
    for item in catalog["items"]:
        x, y, width, height = item["bbox"]
        crop = image.crop((x, y, x + width, y + height))
        relative = f"items/{item['id']}.png"
        path = output / relative
        crop.save(path)
        with Image.open(path) as saved:
            if saved.convert("RGB").tobytes() != crop.tobytes():
                raise ValueError(f"Crop verification failed: {item['id']}")
        items.append({**item, "src": relative, "sha256": digest(path)})
    manifest = {
        "schema_version": 1,
        "source_sha256": catalog["source_sha256"],
        "size": list(image.size),
        "provenance": "Original screenshot crops. No regeneration, background removal or rescaling.",
        "python_version": platform.python_version(),
        "pillow_version": PIL.__version__,
        "code_sha256": {p.name: digest(p) for p in sorted((output / "code").iterdir())},
        "items": items,
    }
    encoded = json.dumps(manifest, ensure_ascii=False, indent=2)
    (output / "manifest.json").write_text(encoded + "\n", encoding="utf-8")
    (output / "index.html").write_text(template.replace("__GALLERY_DATA__", encoded.replace("<", "\\u003c")), encoding="utf-8")
    report = {"items": len(items), "groups": len({item["group"] for item in items}), "all_crops_pixel_identical": True, "source_unchanged": digest(source) == manifest["source_sha256"], "browser_review": "pending"}
    (output / "review.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.source, args.output), ensure_ascii=False))


if __name__ == "__main__":
    main()
