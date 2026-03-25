#!/usr/bin/env python3
"""Render a shareable case-study README from an evidence bundle."""

from __future__ import annotations

import argparse
import json
import re
import shutil
from pathlib import Path
from typing import Any


def slugify(value: str) -> str:
    lowered = value.lower()
    lowered = re.sub(r"[^a-z0-9]+", "-", lowered)
    return lowered.strip("-") or "case-study"


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle-dir", required=True)
    parser.add_argument("--case-title", required=True)
    parser.add_argument("--background", required=True)
    parser.add_argument("--case-type", default="general")
    parser.add_argument("--source-summary", default="Summarize the source page structure and why it mattered.")
    parser.add_argument("--diagram-note", default="Document how images, draw.io assets, or diagram attachments were handled.")
    parser.add_argument("--before-status", default="Pending supplied legacy before capture.")
    parser.add_argument("--after-status", default="Use the after screenshot from the evidence bundle.")
    parser.add_argument("--output-dir")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    bundle_dir = Path(args.bundle_dir).expanduser().resolve()
    manifest = load_json(bundle_dir / "manifest.json")
    output_dir = Path(args.output_dir).expanduser().resolve() if args.output_dir else Path(__file__).resolve().parents[1] / "case-studies" / slugify(args.case_title)
    assets_dir = output_dir / "assets"
    output_dir.mkdir(parents=True, exist_ok=True)
    assets_dir.mkdir(parents=True, exist_ok=True)

    before_asset = bundle_dir / "screenshots" / "before.png"
    after_asset = bundle_dir / "screenshots" / "after.png"
    if before_asset.exists():
        shutil.copy2(before_asset, assets_dir / "before.png")
    if after_asset.exists():
        shutil.copy2(after_asset, assets_dir / "after.png")

    diagram_lines = []
    for asset in manifest.get("diagram_assets", []):
        diagram_lines.append(
            f"- `{asset['primary_label']}`: handling=`{asset['handling']}`, raw_available=`{str(asset['raw_available']).lower()}`"
        )
    if not diagram_lines:
        diagram_lines.append("- No diagram asset was recorded in the bundle.")

    change_lines = [f"- `{item}`" for item in manifest.get("change_categories", [])] or ["- Pending category review."]
    followup_lines = [f"- {item}" for item in manifest.get("manual_followups", [])] or ["- No manual follow-ups were recorded."]

    readme = "\n".join(
        [
            f"# {args.case_title}",
            "",
            f"- Case type: `{args.case_type}`",
            f"- Operation mode: `{manifest.get('operation_mode', 'repair_existing')}`",
            f"- Notion page: {manifest['notion_page_url']}",
            f"- Confluence page ID: `{manifest['confluence_page_id']}`",
            f"- Bundle ID: `{manifest['bundle_id']}`",
            "",
            "## Background",
            args.background,
            "",
            "## Source Summary",
            args.source_summary,
            "",
            "## Before",
            args.before_status,
            "- Screenshot path: `assets/before.png`",
            "",
            "## After",
            args.after_status,
            "- Screenshot path: `assets/after.png`",
            "",
            "## What Changed",
            *change_lines,
            "",
            "## Diagram Handling",
            args.diagram_note,
            *diagram_lines,
            "",
            "## Manual Follow-Ups",
            *followup_lines,
            "",
            "## Evidence Bundle",
            f"- Manifest: `{(bundle_dir / 'manifest.json').name}` from `{bundle_dir}`",
            f"- Change report: `{(bundle_dir / 'change-report.md').name}`",
        ]
    )
    (output_dir / "README.md").write_text(readme + "\n", encoding="utf-8")
    print(output_dir)


if __name__ == "__main__":
    main()
