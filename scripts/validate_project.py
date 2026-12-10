#!/usr/bin/env python3
"""Validate a game UI Spec-Kit project and its cross-file contracts."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import struct
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, TypeGuard

from layout_review_server import confirmed_layout, layout_confirmed, layout_snapshot, project_file, validate_layout

try:
    import yaml
except ImportError:
    print("ERROR: PyYAML is required. Run: python3 -m pip install -r requirements.txt")
    raise SystemExit(2)


ID_PATTERN = re.compile(r"^[a-z0-9]+(?:[-_][a-z0-9]+)*$")
MARKDOWN_FILES = ("spec.md", "tasks.md")
# Written only when a project asks for them; checked when present.
OPTIONAL_FILES = ("research.md", "plan.md", "quickstart.md")
PLANNING_FILES = ("gdd.md", "prd.md", "interaction.md")
PLANNING_STATUS_PATTERN = re.compile(
    r"^-\s*status:\s*(draft|approved)\s*$", re.MULTILINE
)
CONTRACT_FILES = (
    "style-contract.yaml",
    "screen-contract.yaml",
    "component-contract.yaml",
    "asset-manifest.yaml",
)
OPTIONAL_CONTRACT_FILES = (
    "sprite-contract.yaml",
    "atlas-contract.yaml",
    "export-contract.yaml",
    "approvals.yaml",
)
APPROVAL_GATES = {"constraints", "shared-assets", "page-selection", "page-final", "delivery"}
PAGE_GATES = ("page-selection", "page-final")
APPROVAL_SOURCES = {"user", "test"}


class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def error(self, message: str) -> None:
        self.errors.append(message)

    def warn(self, message: str) -> None:
        self.warnings.append(message)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project_dir", type=Path)
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Treat incomplete draft values and warnings as validation errors.",
    )
    parser.add_argument(
        "--delivery", action="store_true",
        help="Require approvals for the exact approved page, layout, image, and package versions.",
    )
    return parser.parse_args()


def load_yaml(path: Path, report: Report) -> dict[str, Any]:
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as error:
        report.error(f"{path}: invalid YAML: {error}")
        return {}
    if not isinstance(value, dict):
        report.error(f"{path}: YAML root must be a mapping")
        return {}
    return value


def require_mapping(
    value: dict[str, Any], key: str, source: str, report: Report
) -> dict[str, Any]:
    item = value.get(key)
    if not isinstance(item, dict):
        report.error(f"{source}: '{key}' must be a mapping")
        return {}
    return item


def require_list(
    value: dict[str, Any], key: str, source: str, report: Report
) -> list[Any]:
    item = value.get(key)
    if not isinstance(item, list):
        report.error(f"{source}: '{key}' must be a list")
        return []
    return item


def validate_id(value: Any, label: str, report: Report, *, snake_case: bool = False) -> TypeGuard[str]:
    if not isinstance(value, str) or not ID_PATTERN.fullmatch(value) or (snake_case and "-" in value):
        convention = "snake_case ID" if snake_case else "ID"
        report.error(f"{label}: expected lowercase {convention}, got {value!r}")
        return False
    return True


def validate_dimensions(value: Any, label: str, report: Report) -> None:
    if (
        not isinstance(value, list)
        or len(value) != 2
        or not all(isinstance(item, int) and item > 0 for item in value)
    ):
        report.error(f"{label}: dimensions must be two positive integers")


def inspect_png(path: Path) -> tuple[list[int], bool]:
    with path.open("rb") as stream:
        header = stream.read(33)
        if len(header) < 33 or header[:8] != b"\x89PNG\r\n\x1a\n":
            raise ValueError("invalid PNG signature or IHDR")
        width, height = struct.unpack(">II", header[16:24])
        color_type = header[25]
        has_alpha = color_type in {4, 6}
        while True:
            length_bytes = stream.read(4)
            if len(length_bytes) != 4:
                break
            length = struct.unpack(">I", length_bytes)[0]
            chunk_type = stream.read(4)
            if chunk_type == b"tRNS":
                has_alpha = True
            stream.seek(length + 4, 1)
            if chunk_type == b"IEND":
                break
    return [width, height], has_alpha


def parse_svg_length(value: str | None) -> int | None:
    if not value:
        return None
    match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(?:px)?\s*", value)
    return round(float(match.group(1))) if match else None


def inspect_svg(path: Path) -> tuple[list[int], bool]:
    root = ET.parse(path).getroot()
    width = parse_svg_length(root.get("width"))
    height = parse_svg_length(root.get("height"))
    if width is None or height is None:
        view_box = root.get("viewBox", "").replace(",", " ").split()
        if len(view_box) == 4:
            width = round(float(view_box[2]))
            height = round(float(view_box[3]))
    if width is None or height is None or width <= 0 or height <= 0:
        raise ValueError("SVG requires positive width/height or viewBox")
    return [width, height], True


def inspect_image(path: Path) -> tuple[list[int], bool] | None:
    suffix = path.suffix.lower()
    if suffix == ".png":
        return inspect_png(path)
    if suffix == ".svg":
        return inspect_svg(path)
    return None


def validate_markdown(project: Path, report: Report) -> None:
    for name in MARKDOWN_FILES + OPTIONAL_FILES + PLANNING_FILES:
        path = project / name
        if not path.is_file():
            if name in MARKDOWN_FILES:
                report.error(f"missing required document: {path}")
            continue
        text = path.read_text(encoding="utf-8")
        if "{{PROJECT_ID}}" in text:
            report.error(f"{path}: unresolved PROJECT_ID placeholder")
        if not text.strip():
            report.error(f"{path}: document is empty")


def planning_doc_status(text: str) -> str | None:
    match = PLANNING_STATUS_PATTERN.search(text)
    return match.group(1) if match else None


def validate_planning_docs(project: Path, report: Report) -> None:
    """Validate status fields for optional planning documents that exist."""
    for name in PLANNING_FILES:
        path = project / name
        if not path.is_file():
            continue
        if planning_doc_status(path.read_text(encoding="utf-8")) is None:
            report.error(
                f"{path}: missing status field under 文档状态 "
                "(expected `- status: draft` or `- status: approved`)"
            )


def validate_contract_headers(
    contracts: dict[str, dict[str, Any]], project_id: str, report: Report
) -> None:
    for name, data in contracts.items():
        if data.get("schema_version") != 1:
            report.error(f"{name}: schema_version must be 1")
        if data.get("project_id") != project_id:
            report.error(
                f"{name}: project_id {data.get('project_id')!r} "
                f"does not match directory {project_id!r}"
            )


def validate_style(style: dict[str, Any], report: Report) -> None:
    source = "style-contract.yaml"
    if style.get("status") not in {"draft", "approved"}:
        report.error(f"{source}: status must be draft or approved")
    for key in ("platform", "visual", "colors", "typography", "geometry", "effects"):
        require_mapping(style, key, source, report)
    platform = style.get("platform", {})
    if isinstance(platform, dict):
        validate_dimensions(platform.get("reference_size"), f"{source}: reference_size", report)
    visual = style.get("visual", {})
    colors = style.get("colors", {})
    incomplete = []
    if isinstance(visual, dict):
        incomplete.extend(
            f"visual.{key}" for key in ("theme", "mood") if not visual.get(key)
        )
    if isinstance(colors, dict):
        incomplete.extend(f"colors.{key}" for key, value in colors.items() if not value)
    tokens = style.get("tokens")
    if tokens is not None:
        if not isinstance(tokens, dict):
            report.error(f"{source}: tokens must be a mapping")
        else:
            for group, values in tokens.items():
                if not isinstance(values, dict):
                    report.error(f"{source}: tokens.{group} must be a mapping")
    if incomplete:
        report.warn(f"{source}: incomplete draft values: {', '.join(incomplete)}")


def validate_screens(
    screen_contract: dict[str, Any], report: Report
) -> tuple[set[str], dict[str, str]]:
    screens = require_list(screen_contract, "screens", "screen-contract.yaml", report)
    ids: set[str] = set()
    statuses: dict[str, str] = {}
    for index, screen in enumerate(screens):
        label = f"screen-contract.yaml: screens[{index}]"
        if not isinstance(screen, dict):
            report.error(f"{label}: must be a mapping")
            continue
        screen_id = screen.get("id")
        if not validate_id(screen_id, f"{label}.id", report):
            continue
        if screen_id in ids:
            report.error(f"{label}: duplicate screen ID {screen_id!r}")
        ids.add(screen_id)
        statuses[screen_id] = str(screen.get("status", ""))
        if screen.get("priority") not in {"must-have", "genre-specific", "optional"}:
            report.error(f"{label}: invalid priority {screen.get('priority')!r}")
        for key in ("entry_points", "primary_actions", "dependencies", "components", "states"):
            require_list(screen, key, label, report)
        output = require_mapping(screen, "output", label, report)
        for key in ("prompt", "image"):
            if key not in output:
                report.error(f"{label}.output: missing '{key}'")
    return ids, statuses


COMPONENT_CATEGORIES = {
    "background",
    "button",
    "frame",
    "panel",
    "card",
    "icon",
    "badge",
    "progress",
    "popup",
    "decoration",
    "currency",
    "character",
    "npc",
    "texture",
    "control",
    "container",
}
SLICE_TYPES = {"9-slice", "full", "1:1", "tile"}


def validate_slice(
    value: Any,
    dimensions: Any,
    label: str,
    report: Report,
) -> None:
    if not isinstance(value, dict):
        report.error(f"{label}: slice must be a mapping")
        return
    if value.get("type") not in SLICE_TYPES:
        if value.get("type") == 61:
            report.error(f'{label}: invalid slice type 61 (quote "1:1" in YAML)')
        else:
            report.error(f"{label}: invalid slice type {value.get('type')!r}")
    margins = value.get("margins")
    if (
        not isinstance(margins, list)
        or len(margins) != 4
        or not all(isinstance(item, int) and item >= 0 for item in margins)
    ):
        report.error(f"{label}: slice margins must be four non-negative integers")
        return
    if (
        value.get("type") == "9-slice"
        and isinstance(dimensions, list)
        and len(dimensions) == 2
        and all(isinstance(item, int) and item > 0 for item in dimensions)
    ):
        left, right, top, bottom = margins
        if left + right >= dimensions[0] or top + bottom >= dimensions[1]:
            report.error(f"{label}: 9-slice margins leave no stretchable center")


def validate_components(
    component_contract: dict[str, Any],
    screen_ids: set[str],
    report: Report,
) -> set[str]:
    source_screen_id = component_contract.get("source_screen_id")
    if source_screen_id not in screen_ids:
        report.error(
            "component-contract.yaml: source_screen_id must reference a known screen"
        )
    components = require_list(
        component_contract, "components", "component-contract.yaml", report
    )
    ids: set[str] = set()
    for index, component in enumerate(components):
        label = f"component-contract.yaml: components[{index}]"
        if not isinstance(component, dict):
            report.error(f"{label}: must be a mapping")
            continue
        component_id = component.get("id")
        if not validate_id(component_id, f"{label}.id", report):
            continue
        if component_id in ids:
            report.error(f"{label}: duplicate component ID {component_id!r}")
        ids.add(component_id)
        if component.get("category") not in COMPONENT_CATEGORIES:
            report.error(f"{label}: invalid category {component.get('category')!r}")
        if not isinstance(component.get("transparent_background"), bool):
            report.error(f"{label}: transparent_background must be boolean")
        validate_dimensions(component.get("target_size"), f"{label}.target_size", report)
        require_list(component, "states", label, report)
        if "slice" in component:
            validate_slice(
                component.get("slice"),
                component.get("target_size"),
                f"{label}.slice",
                report,
            )
        if "atlas_group" in component:
            validate_id(component.get("atlas_group"), f"{label}.atlas_group", report)
        if "export_targets" in component:
            targets = require_list(component, "export_targets", label, report)
            for target in targets:
                if target not in {"godot", "unity", "cocos", "generic"}:
                    report.error(f"{label}: invalid export target {target!r}")
    return ids


def validate_assets(
    project: Path,
    manifest: dict[str, Any],
    screen_ids: set[str],
    component_ids: set[str],
    report: Report,
    delivery: bool = False,
 ) -> None:
    assets = require_list(manifest, "assets", "asset-manifest.yaml", report)
    asset_ids = {entry.get("id") for entry in assets if isinstance(entry, dict) and isinstance(entry.get("id"), str)}
    asset_by_id = {entry["id"]: entry for entry in assets if isinstance(entry, dict) and isinstance(entry.get("id"), str)}
    ids: set[str] = set()
    for index, asset in enumerate(assets):
        label = f"asset-manifest.yaml: assets[{index}]"
        if not isinstance(asset, dict):
            report.error(f"{label}: must be a mapping")
            continue
        asset_id = asset.get("id")
        if not validate_id(asset_id, f"{label}.id", report):
            continue
        if asset_id in ids:
            report.error(f"{label}: duplicate asset ID {asset_id!r}")
        ids.add(asset_id)
        kind = asset.get("kind")
        valid_kinds = {"page", "component", "sprite-sheet", "package", "layer-hires", "layer-1to1", "verification"}
        if kind not in valid_kinds:
            report.error(
                f"{label}: kind must be one of {', '.join(sorted(valid_kinds))}"
            )
        screen_id = asset.get("screen_id")
        if screen_id not in screen_ids and not (screen_id == "shared" and kind != "page"):
            report.error(f"{label}: unknown screen_id {screen_id!r}")
        component_id = asset.get("component_id")
        if kind == "component" and component_id not in component_ids:
            report.error(f"{label}: unknown component_id {component_id!r}")
        elif kind in {"layer-hires", "layer-1to1"} and component_id is not None and component_id not in component_ids:
            report.error(f"{label}: unknown component_id {component_id!r}")
        status = asset.get("status")
        if status not in {"pending-generation", "generated", "approved", "stale"}:
            report.error(f"{label}: invalid status {status!r}")
        inferred_type = (
            "generated" if asset.get("prompt_path") else
            "programmatic" if asset.get("generation_method") else
            "derived" if asset.get("source_asset") else
            "user-supplied" if asset.get("provenance") else
            "generated"
        )
        source_type = asset.get("source_type", inferred_type)
        source_types = {"user-supplied", "generated", "derived", "programmatic"}
        if not isinstance(source_type, str) or source_type not in source_types:
            report.error(f"{label}: invalid source_type {source_type!r}")
        elif source_type == "user-supplied" and not (isinstance(asset.get("provenance"), str) and asset["provenance"].strip()):
            report.error(f"{label}: user-supplied assets require provenance")
        elif source_type == "derived" and (not isinstance(asset.get("source_asset"), str) or asset["source_asset"] not in asset_ids or asset["source_asset"] == asset_id):
            report.error(f"{label}: derived assets require a known source_asset")
        elif source_type == "programmatic" and not (isinstance(asset.get("generation_method"), str) and asset["generation_method"].strip()):
            report.error(f"{label}: programmatic assets require generation_method")
        if kind not in {"package", "verification"}:
            validate_dimensions(asset.get("dimensions"), f"{label}.dimensions", report)
            if not isinstance(asset.get("transparent_background"), bool):
                report.error(f"{label}: transparent_background must be boolean")

        prompt_value = asset.get("prompt_path")
        try:
            prompt = project_file(project, prompt_value) if prompt_value else None
        except ValueError as error:
            report.error(f"{label}: invalid prompt_path: {error}")
            prompt = None
        if kind not in {"package", "verification"} and source_type == "generated" and (not prompt or not prompt.is_file()):
            report.error(f"{label}: prompt_path does not exist: {prompt_value!r}")

        path_value = asset.get("path")
        try:
            output = project_file(project, path_value) if path_value else None
        except ValueError as error:
            report.error(f"{label}: invalid path: {error}")
            output = None
        if status in {"generated", "approved"} and (not output or not output.is_file()):
            report.error(f"{label}: generated asset path does not exist: {path_value!r}")
        if delivery and "source_type" not in asset:
            report.error(f"{label}: delivery requires explicit source_type provenance")
        if ("source_type" in asset or delivery) and isinstance(source_type, str) and source_type in source_types:
            if status != "pending-generation":
                expected_sha = asset.get("sha256")
                if not isinstance(expected_sha, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_sha):
                    report.error(f"{label}: explicit source_type requires a SHA-256 sha256")
                elif output and output.is_file() and hashlib.sha256(output.read_bytes()).hexdigest() != expected_sha:
                    report.error(f"{label}: sha256 does not match asset file")
            if source_type == "generated":
                references = asset.get("reference_inputs")
                if not isinstance(references, list):
                    report.error(f"{label}: generated assets require a reference_inputs list")
                else:
                    for reference_index, reference in enumerate(references):
                        ref_label = f"{label}.reference_inputs[{reference_index}]"
                        if not isinstance(reference, dict):
                            report.error(f"{ref_label}: must contain path and sha256")
                            continue
                        try:
                            reference_file = project_file(project, reference.get("path"))
                        except ValueError as error:
                            report.error(f"{ref_label}: invalid path: {error}")
                            continue
                        reference_sha = reference.get("sha256")
                        if not reference_file.is_file():
                            report.error(f"{ref_label}: file does not exist")
                        elif not isinstance(reference_sha, str) or not re.fullmatch(r"[0-9a-f]{64}", reference_sha):
                            report.error(f"{ref_label}: sha256 must be a SHA-256")
                        elif hashlib.sha256(reference_file.read_bytes()).hexdigest() != reference_sha:
                            report.error(f"{ref_label}: file changed since it was recorded")
            elif source_type == "derived" and isinstance(asset.get("source_asset"), str):
                source = asset_by_id.get(asset["source_asset"])
                try:
                    source_file = project_file(project, source.get("path")) if source else None
                except ValueError as error:
                    report.error(f"{label}: invalid source_asset path: {error}")
                    source_file = None
                source_sha = asset.get("source_sha256")
                if not isinstance(source_sha, str) or not re.fullmatch(r"[0-9a-f]{64}", source_sha):
                    report.error(f"{label}: derived assets require source_sha256")
                elif not source_file or not source_file.is_file() or hashlib.sha256(source_file.read_bytes()).hexdigest() != source_sha:
                    report.error(f"{label}: source_sha256 does not match source_asset")
        if (
            kind not in {"package", "verification"}
            and output
            and output.is_file()
            and status in {"generated", "approved"}
        ):
            try:
                inspection = inspect_image(output)
            except (OSError, ValueError, ET.ParseError) as error:
                report.error(f"{label}: cannot inspect {path_value!r}: {error}")
            else:
                if inspection is None:
                    report.warn(
                        f"{label}: actual dimensions and alpha are not checked "
                        f"for {output.suffix or 'extensionless files'}"
                    )
                else:
                    actual_dimensions, has_alpha = inspection
                    if actual_dimensions != asset.get("dimensions"):
                        report.error(
                            f"{label}: manifest dimensions {asset.get('dimensions')!r} "
                            f"do not match actual {actual_dimensions!r}"
                        )
                    if asset.get("transparent_background") is True and not has_alpha:
                        report.error(
                            f"{label}: transparent_background=true but the file "
                            "has no alpha channel"
                        )
        if asset.get("approved") is True and status != "approved":
            report.error(f"{label}: approved=true requires status=approved")


def validate_approvals(
    approvals: dict[str, Any],
    manifest: dict[str, Any],
    screen_ids: set[str],
    report: Report,
) -> None:
    """Check recorded user approvals and that produced assets have the gates they depend on.

    A record with ``source: test`` is a stand-in decision made during a trial run: it lets
    work continue, but nothing may be marked approved on the strength of it.
    """
    recorded: set[tuple[str, str]] = set()
    by_user: set[tuple[str, str]] = set()
    asset_screens = {
        asset.get("id"): asset.get("screen_id")
        for asset in manifest.get("assets") or [] if isinstance(asset, dict)
    }
    entries = require_list(approvals, "approvals", "approvals.yaml", report)
    for index, entry in enumerate(entries):
        label = f"approvals.yaml: approvals[{index}]"
        if not isinstance(entry, dict):
            report.error(f"{label}: must be a mapping")
            continue
        gate, target = entry.get("gate"), entry.get("target")
        if gate not in APPROVAL_GATES:
            report.error(f"{label}: gate must be one of {', '.join(sorted(APPROVAL_GATES))}")
            continue
        if not isinstance(target, str) or not target.strip():
            report.error(f"{label}: target is required")
            continue
        if gate in PAGE_GATES and target not in screen_ids:
            report.error(f"{label}: unknown screen {target!r}")
        # The record is the only place a choice is written down, so it names the image it is about.
        chosen = entry.get("asset")
        if gate in PAGE_GATES and not chosen:
            report.error(f"{label}: asset must name the manifest ID of the chosen or accepted page")
        elif chosen is not None and chosen not in asset_screens:
            report.error(f"{label}: asset {chosen!r} is not in asset-manifest.yaml")
        elif gate in PAGE_GATES and asset_screens[chosen] != target:
            report.error(f"{label}: asset {chosen!r} belongs to screen {asset_screens[chosen]!r}")
        quote = entry.get("quote")
        if not isinstance(quote, str) or not quote.strip():
            report.error(f"{label}: quote must record the user's own words")
        if not entry.get("recorded_at"):
            report.error(f"{label}: recorded_at is required")
        source = entry.get("source", "user")
        if source not in APPROVAL_SOURCES:
            report.error(f"{label}: source must be one of {', '.join(sorted(APPROVAL_SOURCES))}")
            continue
        if any(key in entry for key in ('layout_path', 'layout_sha256', 'images_sha256')):
            if gate != 'delivery':
                report.error(f"{label}: layout binding is only valid for delivery approval")
            layout_path = entry.get('layout_path')
            if (not isinstance(layout_path, str) or not layout_path.strip()
                    or Path(layout_path).is_absolute() or layout_path.startswith(('/', '\\'))
                    or '..' in Path(layout_path).parts
                    or Path(layout_path).suffix != '.json'):
                report.error(f"{label}: layout_path must name a project-relative JSON file")
            for key in ('layout_sha256', 'images_sha256'):
                if not isinstance(entry.get(key), str) or not re.fullmatch(r'[0-9a-f]{64}', entry[key]):
                    report.error(f"{label}: {key} must be a SHA-256 digest of the reviewed version")
        recorded.add((gate, target))
        if source == "user":
            by_user.add((gate, target))

    gates = {gate for gate, _ in recorded}
    user_gates = {gate for gate, _ in by_user}
    missing: set[str] = set()
    for asset in manifest.get("assets") or []:
        if not isinstance(asset, dict):
            continue
        kind, status, screen = asset.get("kind"), asset.get("status"), asset.get("screen_id")
        produced = status in {"generated", "approved"}
        if kind == "page" and produced and "constraints" not in gates:
            missing.add("pages were generated without a recorded constraints approval")
        if kind == "page" and status == "approved":
            for gate in PAGE_GATES:
                if (gate, screen) not in by_user:
                    missing.add(f"screen {screen!r} has an approved page but no {gate} approval")
        if kind in {"component", "sprite-sheet", "layer-hires", "layer-1to1"} and produced:
            if screen == "shared":
                if not any(gate == "page-final" for gate, _ in recorded):
                    missing.add("shared assets were produced without any page-final approval")
            elif ("page-final", screen) not in recorded:
                missing.add(f"screen {screen!r} has components but no page-final approval")
        if kind == "package" and status == "approved" and "delivery" not in user_gates:
            missing.add("a package is approved without a recorded delivery approval")
    for message in sorted(missing):
        report.error(f"approvals.yaml: {message}")


def validate_asset_library(project: Path, report: Report, source: str = "asset-library.json") -> None:
    """The library is derived from split manifests or shared layers; flag one that no longer matches its files."""
    lib_path = project / source
    try:
        assets = json.loads(lib_path.read_text(encoding="utf-8"))["assets"]
    except (OSError, ValueError, KeyError, TypeError):
        assets = None
    if not isinstance(assets, list):
        report.error(f"{source}: must be JSON with an 'assets' list")
        return
    project_root = project.resolve()
    lib_dir = lib_path.resolve().parent
    seen: set[tuple[str, Any]] = set()
    for index, asset in enumerate(assets):
        label = f"{source}: assets[{index}]"
        if not isinstance(asset, dict):
            report.error(f"{label}: must be a mapping")
            continue
        component_id = asset.get("component_id")
        if not validate_id(component_id, f"{label}.component_id", report, snake_case=True):
            continue
        if (component_id, asset.get("state")) in seen:
            report.error(f"{label}: duplicate component and state")
        seen.add((component_id, asset.get("state")))
        raw_path = str(asset.get("path"))
        path = (lib_dir / raw_path).resolve()
        if not path.is_file() and lib_dir != project_root:
            alt = (project_root / raw_path).resolve()
            if alt.is_file():
                path = alt
        if not path.is_relative_to(project_root) or not path.is_file():
            report.error(f"{label}: PNG path does not exist: {asset.get('path')!r}")
            continue
        inspection = inspect_image(path)
        if (
            inspection is None
            or inspection[0] != asset.get("dimensions")
            or hashlib.sha256(path.read_bytes()).hexdigest() != asset.get("sha256")
        ):
            report.error(f"{label}: file changed since the library was built; rebuild it with asset_library.py")


def is_direct_layer_split_project(project: Path) -> bool:
    """Return True when the project uses Direct Layer Splitting (root or multi-page v3 layout / layers_1to1 / shared layers) without sprite-regions."""
    if (project / "sprite-regions.json").is_file() or (project / "review-pages.json").is_file():
        return False
    regions_dir = project / "regions"
    if regions_dir.is_dir() and any(regions_dir.glob("*.regions.json")):
        return False
    layout_candidates = [project / "layout.json"]
    pages_dir = project / "pages"
    if pages_dir.is_dir():
        layout_candidates.extend(sorted(pages_dir.glob("*/layout.json")))
    for layout_path in layout_candidates:
        if layout_path.is_file():
            try:
                data = json.loads(layout_path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and data.get("schema_version") == 3:
                    return True
            except (OSError, ValueError):
                pass
    layers_1to1 = project / "layers_1to1"
    if layers_1to1.is_dir() and any(layers_1to1.glob("*.png")):
        return True
    if pages_dir.is_dir():
        for page_1to1 in pages_dir.glob("*/layers_1to1"):
            if page_1to1.is_dir() and any(page_1to1.glob("*.png")):
                return True
    shared_layers = project / "assets" / "shared" / "layers"
    if shared_layers.is_dir() and any(shared_layers.glob("*.png")):
        return True
    return False


def is_placeholder_sprite_contract(sprite: dict[str, Any]) -> bool:
    """Detect an untouched scaffold sprite-contract.yaml placeholder."""
    source = sprite.get("source")
    items = sprite.get("items")
    return (
        sprite.get("status") == "draft"
        and isinstance(items, list)
        and len(items) == 0
        and isinstance(source, dict)
        and source.get("sheet_asset_id") is None
        and not source.get("sheet_path")
    )


def validate_sprite_contract(
    project: Path,
    sprite: dict[str, Any],
    screen_ids: set[str],
    component_ids: set[str],
    report: Report,
) -> None:
    if is_direct_layer_split_project(project) and is_placeholder_sprite_contract(sprite):
        return
    source_name = "sprite-contract.yaml"
    if sprite.get("status") not in {"draft", "generated", "approved", "stale"}:
        report.error(f"{source_name}: invalid status {sprite.get('status')!r}")
    validate_id(sprite.get("pack_id"), f"{source_name}: pack_id", report)
    if sprite.get("text_policy") != "remove-all":
        report.error(f"{source_name}: text_policy must be remove-all")
    source = require_mapping(sprite, "source", source_name, report)
    detection = require_mapping(sprite, "detection", source_name, report)
    output = require_mapping(sprite, "output", source_name, report)
    items = require_list(sprite, "items", source_name, report)
    review = require_mapping(sprite, "review", source_name, report)
    semantic_mapping = sprite.get("semantic_mapping", {})
    semantic_required = (
        isinstance(semantic_mapping, dict)
        and semantic_mapping.get("required") is True
    )

    screen_id = source.get("screen_id")
    if screen_id not in screen_ids:
        report.error(f"{source_name}: unknown source screen_id {screen_id!r}")
    if detection.get("mode") not in {"auto", "alpha", "background"}:
        report.error(f"{source_name}: invalid detection mode")
    for key in (
        "alpha_threshold",
        "background_tolerance",
        "connect_gap",
        "min_area",
        "padding",
    ):
        if not isinstance(detection.get(key), int) or detection[key] < 0:
            report.error(f"{source_name}: detection.{key} must be non-negative")

    item_ids: set[str] = set()
    for index, item in enumerate(items):
        label = f"{source_name}: items[{index}]"
        if not isinstance(item, dict):
            report.error(f"{label}: must be a mapping")
            continue
        item_id = item.get("id")
        if not validate_id(item_id, f"{label}.id", report):
            continue
        if item_id in item_ids:
            report.error(f"{label}: duplicate item ID {item_id!r}")
        item_ids.add(item_id)
        bbox = item.get("bbox")
        if (
            not isinstance(bbox, list)
            or len(bbox) != 4
            or not all(isinstance(value, int) and value >= 0 for value in bbox)
            or bbox[2] <= 0
            or bbox[3] <= 0
        ):
            report.error(f"{label}: bbox must be [x, y, width, height]")
        validate_dimensions(item.get("dimensions"), f"{label}.dimensions", report)
        if semantic_required:
            if item.get("component_id") not in component_ids:
                report.error(f"{label}: component_id must reference a known component")
            validate_id(item.get("semantic_name"), f"{label}.semantic_name", report)
            if item.get("category") not in COMPONENT_CATEGORIES:
                report.error(f"{label}: invalid category {item.get('category')!r}")
            if not isinstance(item.get("state"), str) or not item.get("state"):
                report.error(f"{label}: state is required")
            validate_slice(
                item.get("slice"),
                item.get("dimensions"),
                f"{label}.slice",
                report,
            )
        path_value = item.get("path")
        path = project / str(path_value) if path_value else None
        if sprite.get("status") in {"generated", "approved"}:
            if not path or not path.is_file():
                report.error(f"{label}: PNG path does not exist: {path_value!r}")
            else:
                inspection = inspect_image(path)
                if inspection is None or path.suffix.lower() != ".png":
                    report.error(f"{label}: sprite item must be a PNG")
                else:
                    dimensions, has_alpha = inspection
                    if dimensions != item.get("dimensions"):
                        report.error(
                            f"{label}: dimensions {item.get('dimensions')!r} "
                            f"do not match actual {dimensions!r}"
                        )
                    if not has_alpha:
                        report.error(f"{label}: sprite PNG has no alpha channel")

    status = sprite.get("status")
    if status in {"generated", "approved"}:
        if not items:
            report.error(f"{source_name}: generated packs require items")
        sheet_value = source.get("sheet_path")
        sheet = project / str(sheet_value) if sheet_value else None
        if not sheet or not sheet.is_file():
            report.error(
                f"{source_name}: source sheet does not exist: {sheet_value!r}"
            )
        manifest_value = output.get("manifest_path")
        sprite_manifest = (
            project / str(manifest_value) if manifest_value else None
        )
        if not sprite_manifest or not sprite_manifest.is_file():
            report.error(
                f"{source_name}: split manifest does not exist: {manifest_value!r}"
            )
        package_value = output.get("package_path")
        package = project / str(package_value) if package_value else None
        if not package or not package.is_file():
            report.error(
                f"{source_name}: package_path does not exist: {package_value!r}"
            )
        elif not zipfile.is_zipfile(package):
            report.error(f"{source_name}: package is not a valid ZIP")
        else:
            with zipfile.ZipFile(package) as archive:
                names_list = archive.namelist()
                names = set(names_list)
                if len(names) != len(names_list):
                    report.error(f"{source_name}: ZIP contains duplicate member names")
                try:
                    packaged = yaml.safe_load(archive.read("sprite-manifest.yaml"))
                except (KeyError, yaml.YAMLError) as error:
                    report.error(f"{source_name}: ZIP has no readable sprite manifest: {error}")
                    packaged = None
                if not isinstance(packaged, dict):
                    report.error(f"{source_name}: ZIP sprite manifest must be a mapping")
                else:
                    packaged_items = packaged.get("items")
                    if not isinstance(packaged_items, list):
                        report.error(f"{source_name}: ZIP sprite manifest has no items list")
                    else:
                        declared = {item.get("id"): item for item in items if isinstance(item, dict)}
                        seen: set[str] = set()
                        seen_paths: set[str] = set()
                        for item in packaged_items:
                            if not isinstance(item, dict) or not isinstance(item.get("id"), str):
                                report.error(f"{source_name}: ZIP manifest item requires an ID")
                                continue
                            item_id, value = item["id"], item.get("path")
                            path = PurePosixPath(value) if isinstance(value, str) else PurePosixPath(".")
                            windows_path = PureWindowsPath(value) if isinstance(value, str) else PureWindowsPath(".")
                            if (
                                not isinstance(value, str) or not value or "\\" in value
                                or path.is_absolute() or windows_path.drive or ".." in path.parts
                                or path.as_posix() != value or any(":" in part for part in path.parts)
                                or path.suffix.lower() != ".png"
                            ):
                                report.error(f"{source_name}: unsafe or invalid ZIP item path {value!r}")
                                continue
                            archive_path = value
                            if archive_path not in names and len(path.parts) == 1 and f"items/{value}" in names:
                                archive_path = f"items/{value}"
                            if archive_path not in names:
                                report.error(f"{source_name}: ZIP is missing manifest item {value!r}")
                                continue
                            if archive_path in seen_paths:
                                report.error(f"{source_name}: multiple items use ZIP member {archive_path!r}")
                            seen_paths.add(archive_path)
                            if item_id in seen:
                                report.error(f"{source_name}: duplicate packaged item {item_id!r}")
                            seen.add(item_id)
                            expected = declared.get(item_id)
                            if expected is None or item.get("dimensions") != expected.get("dimensions"):
                                report.error(f"{source_name}: ZIP item {item_id!r} does not match the contract")
                                continue
                            try:
                                expected_path = project_file(project, expected.get("path"))
                                expected_bytes = expected_path.read_bytes()
                                packaged_bytes = archive.read(archive_path)
                            except (OSError, ValueError, KeyError) as error:
                                report.error(f"{source_name}: cannot verify ZIP item {item_id!r}: {error}")
                                continue
                            packaged_sha = hashlib.sha256(packaged_bytes).hexdigest()
                            expected_sha = hashlib.sha256(expected_bytes).hexdigest()
                            if packaged_sha != expected_sha:
                                report.error(f"{source_name}: ZIP item {item_id!r} differs from its exported PNG")
                            if item.get("sha256") is not None and item["sha256"] != packaged_sha:
                                report.error(f"{source_name}: ZIP item {item_id!r} has an incorrect SHA-256")
                        if seen != set(declared):
                            report.error(f"{source_name}: ZIP item IDs do not match the contract")
    if status == "approved" and review.get("complete") is not True:
        report.error(f"{source_name}: approved packs require review.complete=true")
    if status == "approved" and review.get("text_free") is not True:
        report.error(f"{source_name}: approved packs require review.text_free=true")


def validate_atlas_contract(
    project: Path,
    atlas: dict[str, Any],
    component_ids: set[str],
    report: Report,
) -> str | None:
    source_name = "atlas-contract.yaml"
    status = atlas.get("status")
    if status not in {"draft", "packed", "approved", "stale"}:
        report.error(f"{source_name}: invalid status {status!r}")
    atlas_id = atlas.get("atlas_id")
    if not validate_id(atlas_id, f"{source_name}: atlas_id", report):
        atlas_id = None
    settings = require_mapping(atlas, "settings", source_name, report)
    output = require_mapping(atlas, "output", source_name, report)
    items = require_list(atlas, "items", source_name, report)
    review = require_mapping(atlas, "review", source_name, report)
    validate_dimensions(settings.get("max_size"), f"{source_name}: max_size", report)
    if not isinstance(settings.get("padding"), int) or settings["padding"] < 0:
        report.error(f"{source_name}: settings.padding must be non-negative")
    if settings.get("allow_rotation") is not False:
        report.error(f"{source_name}: allow_rotation must be false")

    semantic_names: set[str] = set()
    for index, item in enumerate(items):
        label = f"{source_name}: items[{index}]"
        if not isinstance(item, dict):
            report.error(f"{label}: must be a mapping")
            continue
        semantic_name = item.get("semantic_name")
        if validate_id(semantic_name, f"{label}.semantic_name", report):
            if semantic_name in semantic_names:
                report.error(f"{label}: duplicate semantic_name {semantic_name!r}")
            semantic_names.add(semantic_name)
        if item.get("component_id") not in component_ids:
            report.error(f"{label}: component_id must reference a known component")
        region = item.get("region")
        if (
            not isinstance(region, list)
            or len(region) != 4
            or not all(isinstance(value, int) and value >= 0 for value in region)
            or region[2] <= 0
            or region[3] <= 0
        ):
            report.error(f"{label}: region must be [x, y, width, height]")
        if "slice" in item:
            dimensions = region[2:] if isinstance(region, list) and len(region) == 4 else None
            validate_slice(item.get("slice"), dimensions, f"{label}.slice", report)

    if status in {"packed", "approved"}:
        image_value = output.get("image_path")
        data_value = output.get("data_path")
        image = project / str(image_value) if image_value else None
        data = project / str(data_value) if data_value else None
        if not image or not image.is_file():
            report.error(f"{source_name}: atlas image does not exist: {image_value!r}")
        if not data or not data.is_file():
            report.error(f"{source_name}: atlas data does not exist: {data_value!r}")
        else:
            try:
                parsed = json.loads(data.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as error:
                report.error(f"{source_name}: invalid atlas JSON: {error}")
            else:
                if not isinstance(parsed, dict) or not isinstance(parsed.get("sprites"), dict):
                    report.error(f"{source_name}: atlas JSON requires a sprites mapping")
        if not items:
            report.error(f"{source_name}: packed atlases require items")
    if status == "approved" and review.get("complete") is not True:
        report.error(f"{source_name}: approved atlases require review.complete=true")
    return atlas_id if isinstance(atlas_id, str) else None


def validate_export_contract(
    project: Path,
    export: dict[str, Any],
    atlas_id: str | None,
    report: Report,
) -> None:
    source_name = "export-contract.yaml"
    status = export.get("status")
    if status not in {"draft", "generated", "approved", "stale"}:
        report.error(f"{source_name}: invalid status {status!r}")
    independent = 'source_atlas_id' in export and export['source_atlas_id'] is None
    if atlas_id and not independent and export.get("source_atlas_id") != atlas_id:
        report.error(f"{source_name}: source_atlas_id must match atlas-contract")
    targets = require_list(export, "targets", source_name, report)
    if independent and any(
        not isinstance(target, dict) or target.get("engine") not in {"godot", "unity", "cocos", "generic"}
        for target in targets
    ):
        report.error(f"{source_name}: independent PNG export requires valid engine targets")
    review = require_mapping(export, "review", source_name, report)
    layout = None
    if status in {"generated", "approved"} and ("layout_path" in export or (project / "layout.json").exists()):
        try:
            layout = confirmed_layout(project, export.get("layout_path", "layout.json"))
        except (OSError, ValueError) as error:
            report.error(f"{source_name}: {error}")
    for index, target in enumerate(targets):
        label = f"{source_name}: targets[{index}]"
        if not isinstance(target, dict):
            report.error(f"{label}: must be a mapping")
            continue
        if target.get("engine") not in {"godot", "unity", "cocos", "generic"}:
            report.error(f"{label}: invalid engine {target.get('engine')!r}")
        if target.get("format") != "json-manifest":
            report.error(f"{label}: format must be json-manifest")
        if not isinstance(target.get("native_project_files"), bool):
            report.error(f"{label}: native_project_files must be boolean")
        if target.get("native_project_files") is True:
            report.warn(
                f"{label}: native engine files are not generated by the built-in exporter"
            )
        if status in {"generated", "approved"}:
            path_value = target.get("manifest_path")
            path = project / str(path_value) if path_value else None
            if not path or not path.is_file():
                report.error(f"{label}: manifest does not exist: {path_value!r}")
            else:
                try:
                    parsed = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError) as error:
                    report.error(f"{label}: invalid JSON manifest: {error}")
                else:
                    if not isinstance(parsed, dict):
                        report.error(f"{label}: JSON manifest must be an object")
                    else:
                        if parsed.get("engine") != target.get("engine"):
                            report.error(f"{label}: JSON engine does not match contract")
                        if layout is not None and parsed.get("layout") != layout:
                            report.error(f"{label}: JSON layout does not match confirmed layout; regenerate exports")
    if status == "approved" and review.get("complete") is not True:
        report.error(f"{source_name}: approved exports require review.complete=true")


def user_approvals(entries: list[Any]) -> list[dict[str, Any]]:
    return [entry for entry in entries if isinstance(entry, dict)
            and entry.get("source", "user") == "user"
            and isinstance(entry.get("quote"), str) and entry["quote"].strip()
            and entry.get("recorded_at")]


def validate_delivery(
    project: Path, manifest: dict[str, Any], approvals: dict[str, Any],
    export: dict[str, Any], report: Report,
 ) -> None:
    entries = approvals.get("approvals") if isinstance(approvals, dict) else None
    if not isinstance(entries, list):
        report.error("delivery: approvals.yaml requires an approvals list")
        return
    assets = [asset for asset in manifest.get("assets", []) if isinstance(asset, dict)]
    by_id = {asset["id"]: asset for asset in assets if isinstance(asset.get("id"), str)}
    user_entries = user_approvals(entries)

    def asset_hash(asset: dict[str, Any]) -> str | None:
        try:
            path = project_file(project, asset.get("path"))
            return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
        except (OSError, ValueError):
            return None

    def approval_matches_asset(entry: dict[str, Any]) -> bool:
        asset = by_id.get(entry.get("asset"))
        digest = asset_hash(asset) if asset else None
        return digest is not None and entry.get("asset_sha256") == digest

    for page in (asset for asset in assets if asset.get("kind") == "page" and asset.get("status") == "approved"):
        page_id, screen = page.get("id"), page.get("screen_id")
        page_hash = asset_hash(page)
        lineage: set[str] = set()
        current = page
        while isinstance(current, dict) and isinstance(current.get("id"), str) and current["id"] not in lineage:
            lineage.add(current["id"])
            source_asset = current.get("source_asset")
            current = by_id.get(source_asset) if isinstance(source_asset, str) else None
        for gate in PAGE_GATES:
            matches = [entry for entry in user_entries
                       if entry.get("gate") == gate and entry.get("target") == screen
                       and isinstance(entry.get("asset"), str) and entry["asset"] in lineage]
            if not any(approval_matches_asset(entry) for entry in matches):
                report.error(f"delivery: approved page {page_id!r} lacks a current user {gate} approval")
        if not page_hash or not any(entry.get("gate") == "page-final" and entry.get("target") == screen
                                     and entry.get("asset") == page_id and entry.get("asset_sha256") == page_hash
                                     for entry in user_entries):
            report.error(f"delivery: page-final approval does not match current page {page_id!r}")
    approved_screens = {asset.get("screen_id") for asset in assets
                        if asset.get("kind") == "page" and asset.get("status") == "approved"}
    for asset in assets:
        if asset.get("kind") in {"component", "sprite-sheet", "layer-hires", "layer-1to1"} and asset.get("status") == "approved":
            asset_screen = asset.get("screen_id")
            if asset_screen == "shared":
                if not approved_screens:
                    report.error(f"delivery: approved shared asset {asset.get('id')!r} has no approved pages in project")
            elif asset_screen not in approved_screens:
                report.error(f"delivery: approved asset {asset.get('id')!r} has no approved page for {asset_screen!r}")
    packages = [asset for asset in assets if asset.get("kind") == "package" and asset.get("status") == "approved"]
    if not packages:
        report.error("delivery: requires at least one approved package")
    expected_layout = export.get("layout_path", "layout.json")
    if not isinstance(expected_layout, str):
        report.error("delivery: export-contract layout_path must be project-relative")
        expected_layout = ""
    for package in packages:
        package_hash = asset_hash(package)
        matched = False
        if package_hash is None:
            report.error(f"delivery: approved package {package.get('id')!r} has no readable file")
            continue
        for entry in user_entries:
            if (entry.get("gate") != "delivery" or entry.get("target") != package.get("id")
                    or entry.get("asset") != package.get("id") or entry.get("asset_sha256") != package_hash
                    or entry.get("layout_path") != expected_layout):
                continue
            try:
                layout_path = project_file(project, expected_layout)
                layout_data = json.loads(layout_path.read_text(encoding="utf-8"))
                if not isinstance(layout_data, dict):
                    continue
                layout_hash, images_hash = layout_snapshot(project, layout_data, layout_dir=layout_path.parent)
            except (OSError, TypeError, ValueError):
                continue
            if (entry.get("layout_sha256") == layout_hash and entry.get("images_sha256") == images_hash
                    and layout_confirmed(project, layout_data, expected_layout)):
                matched = True
                break
        if not matched:
            report.error(f"delivery: package {package.get('id')!r} lacks approval for its exact package and layout version")
    for lib_rel in ("asset-library.json", "contracts/asset-library.json"):
        library_path = project / lib_rel
        if library_path.is_file():
            try:
                library = json.loads(library_path.read_text(encoding="utf-8"))
                from asset_library import check_shared_reviews
                if not isinstance(library, dict) or not isinstance(library.get("assets"), list):
                    raise ValueError(f"{lib_rel} requires an assets list")
                check_shared_reviews(project, library["assets"])
            except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError) as error:
                report.error(f"delivery: shared library review check failed: {error}")




def validate(project: Path, strict: bool, delivery: bool = False) -> Report:
    report = Report()
    if not project.is_dir():
        report.error(f"project directory does not exist: {project}")
        return report
    project_id = project.name
    validate_id(project_id, "project directory", report)
    validate_markdown(project, report)

    contracts: dict[str, dict[str, Any]] = {}
    for name in CONTRACT_FILES:
        path = project / "contracts" / name
        if not path.is_file():
            report.error(f"missing required contract: {path}")
            contracts[name] = {}
        else:
            contracts[name] = load_yaml(path, report)
    for name in OPTIONAL_CONTRACT_FILES:
        path = project / "contracts" / name
        if path.is_file():
            contracts[name] = load_yaml(path, report)

    validate_planning_docs(project, report)
    validate_contract_headers(contracts, project_id, report)
    validate_style(contracts["style-contract.yaml"], report)
    screen_ids, _ = validate_screens(contracts["screen-contract.yaml"], report)
    component_ids = validate_components(
        contracts["component-contract.yaml"], screen_ids, report
    )
    validate_assets(
        project,
        contracts["asset-manifest.yaml"],
        screen_ids,
        component_ids,
        report,
        delivery,
    )
    if "approvals.yaml" in contracts:
        validate_approvals(
            contracts["approvals.yaml"],
            contracts["asset-manifest.yaml"],
            screen_ids,
            report,
        )
    for lib_rel in ("asset-library.json", "contracts/asset-library.json"):
        if (project / lib_rel).is_file():
            validate_asset_library(project, report, lib_rel)
    if "sprite-contract.yaml" in contracts:
        validate_sprite_contract(
            project,
            contracts["sprite-contract.yaml"],
            screen_ids,
            component_ids,
            report,
        )
    atlas_id = None
    if "atlas-contract.yaml" in contracts:
        atlas_id = validate_atlas_contract(
            project,
            contracts["atlas-contract.yaml"],
            component_ids,
            report,
        )
    if "export-contract.yaml" in contracts:
        validate_export_contract(
            project,
            contracts["export-contract.yaml"],
            atlas_id,
            report,
        )
    # Validate existing layout JSONs even when export-contract.yaml is still draft.
    layout_candidates: list[Path] = []
    if (project / "layout.json").is_file():
        layout_candidates.append(project / "layout.json")
    if (project / "pages").is_dir():
        layout_candidates.extend(sorted((project / "pages").glob("*/layout.json")))
    seen_layouts: set[Path] = set()
    for candidate in layout_candidates:
        resolved = candidate.resolve()
        if resolved in seen_layouts:
            continue
        seen_layouts.add(resolved)
        try:
            ldata = json.loads(candidate.read_text(encoding="utf-8"))
            validate_layout(project, ldata, layout_dir=candidate.parent)
        except (OSError, ValueError) as error:
            rel_label = candidate.relative_to(project).as_posix()
            report.error(f"{rel_label}: {error}")
    if delivery:
        validate_delivery(
            project, contracts["asset-manifest.yaml"], contracts.get("approvals.yaml", {}),
            contracts.get("export-contract.yaml", {}), report,
        )
    if strict and report.warnings:
        report.errors.extend(f"strict: {warning}" for warning in report.warnings)
    return report


def main() -> int:
    args = parse_args()
    report = validate(args.project_dir.resolve(), args.strict, args.delivery)
    for warning in report.warnings:
        print(f"WARNING: {warning}")
    for error in report.errors:
        print(f"ERROR: {error}")
    if report.errors:
        print(f"FAILED: {len(report.errors)} error(s), {len(report.warnings)} warning(s)")
        return 1
    print(f"OK: {args.project_dir} ({len(report.warnings)} warning(s))")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
