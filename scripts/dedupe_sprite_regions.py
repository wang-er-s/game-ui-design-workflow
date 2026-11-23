#!/usr/bin/env python3
"""Remove exact duplicate draft regions; flag near matches without merging them."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path
from typing import Any

IDENTITY_FIELDS = ("component_id", "state", "semantic_name", "id", "name", "label")


def dedupe_regions(data: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    """Keep first occurrences and their order, preserving all region metadata."""
    size = data.get("image_size") if isinstance(data, dict) else None
    if (not isinstance(size, list) or len(size) != 2
            or any(type(v) is not int or v <= 0 for v in size)):
        raise ValueError("image_size must contain two positive integers")
    regions = data.get("regions")
    if not isinstance(regions, list) or not regions:
        raise ValueError("regions must be a non-empty list")
    kept: list[dict[str, Any]] = []
    indices: list[int] = []
    removed: list[dict[str, int]] = []
    conflicts: list[dict[str, int]] = []
    groups: dict[tuple[int, ...], list[int]] = {}
    for index, region in enumerate(regions, 1):
        box = region.get("bbox") if isinstance(region, dict) else None
        if (not isinstance(box, list) or len(box) != 4
                or any(type(v) is not int for v in box)):
            raise ValueError(f"region {index}: bbox must contain four integers")
        x, y, w, h = box
        if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > size[0] or y + h > size[1]:
            raise ValueError(f"region {index}: bbox outside image or empty")
        previous = groups.get(tuple(box), [])
        # Extra metadata, including conflicting states, must never be silently lost.
        same = next((k for k in previous if kept[k] == region), None)
        if same is not None:
            removed.append({"removed_index": index, "kept_index": indices[same]})
            continue
        for k in previous:
            conflicts.append({"first_index": indices[k], "second_index": index})
        groups.setdefault(tuple(box), []).append(len(kept))
        kept.append(copy.deepcopy(region))
        indices.append(index)

    candidates = []
    for i, first in enumerate(kept):
        x, y, w, h = first["bbox"]
        a = (x, y, x + w, y + h)
        for j in range(i + 1, len(kept)):
            second = kept[j]
            if any(first.get(key) != second.get(key) for key in IDENTITY_FIELDS):
                continue
            xx, yy, ww, hh = second["bbox"]
            b = (xx, yy, xx + ww, yy + hh)
            # Almost-identical containment may also be a duplicate; flag only.
            contained = ((a[0] <= b[0] and a[1] <= b[1] and a[2] >= b[2] and a[3] >= b[3])
                         or (b[0] <= a[0] and b[1] <= a[1] and b[2] >= a[2] and b[3] >= a[3]))
            overlap = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
            iou = overlap / (w * h + ww * hh - overlap)
            tolerance = max(3.0, min(8.0, min(w, h, ww, hh) * 0.06))
            if iou >= 0.90 and max(abs(left - right) for left, right in zip(a, b, strict=True)) <= tolerance:
                candidates.append({"first_index": indices[i], "second_index": indices[j],
                                   "iou": round(iou, 6), "contained": contained})
    result = copy.deepcopy(data)
    result["regions"] = kept
    report = {
        "input_count": len(regions), "output_count": len(kept),
        "kept_original_indices": indices, "removed_exact_duplicates": removed,
        "exact_metadata_conflicts": conflicts, "near_duplicate_candidates": candidates,
        "needs_review": bool(conflicts or candidates),
        "policy": "Exact identical records only; keep first. Near matches and metadata conflicts require review; never auto-merge nested regions.",
    }
    return result, report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Draft regions JSON; original is never overwritten.")
    parser.add_argument("--output", type=Path, required=True, help="New deduplicated draft JSON.")
    parser.add_argument("--report", type=Path, help="New audit JSON; defaults beside output.")
    args = parser.parse_args()
    report_path = args.report or args.output.with_name(args.output.stem + "-dedupe-report.json")
    try:
        paths = [args.source.resolve(), args.output.resolve(), report_path.resolve()]
        if len(set(paths)) != 3:
            raise ValueError("source, output and report must be different paths")
        for target in (args.output, report_path):
            if target.exists():
                raise ValueError(f"output already exists; choose a new version: {target}")
        raw = args.source.read_bytes()
        result, report = dedupe_regions(json.loads(raw))
        report["source_sha256"] = hashlib.sha256(raw).hexdigest()
        for target, payload in ((args.output, result), (report_path, report)):
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("x", encoding="utf-8") as stream:
                json.dump(payload, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
    except (OSError, ValueError) as error:
        parser.exit(2, f"error: {error}\n")
    print(f"Regions: {report['input_count']} -> {report['output_count']}; exact duplicates removed: {len(report['removed_exact_duplicates'])}")
    print(f"Review required: {len(report['near_duplicate_candidates'])} near pairs, {len(report['exact_metadata_conflicts'])} metadata conflicts. Report: {report_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
