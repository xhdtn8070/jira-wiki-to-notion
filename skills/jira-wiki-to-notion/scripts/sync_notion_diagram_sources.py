#!/usr/bin/env python3
"""Upload editable diagram source files into a Notion page via headed Playwright."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from diagram_utils import DEFAULT_DIAGRAM_SECTION_TITLE, IMAGE_ONLY_STATUSES, UPLOADED_STATUS, asset_key, build_status_line


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def default_pwcli() -> str:
    codex_home = os.environ.get("CODEX_HOME") or str(Path.home() / ".codex")
    return str(Path(codex_home) / "skills" / "playwright" / "scripts" / "playwright_cli.sh")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--page-url", required=True)
    parser.add_argument("--source-normalized-json", required=True)
    parser.add_argument("--diagram-download-report")
    parser.add_argument("--diagram-delivery-mode", choices=("upload_to_notion", "archive_only"), default="upload_to_notion")
    parser.add_argument("--section-title", default=DEFAULT_DIAGRAM_SECTION_TITLE)
    parser.add_argument("--session", default="jira-diagram-sources")
    parser.add_argument("--pwcli", default=default_pwcli())
    parser.add_argument("--state-file")
    parser.add_argument("--headed", action="store_true", default=True)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--output", help="Optional JSON output path.")
    return parser.parse_args()


def build_assets(normalized_source: dict[str, Any], download_report: dict[str, Any] | None) -> list[dict[str, Any]]:
    downloads_by_key: dict[str, list[dict[str, Any]]] = {}
    for item in (download_report or {}).get("downloads", []):
        downloads_by_key.setdefault(asset_key(item.get("filename") or ""), []).append(item)

    assets: list[dict[str, Any]] = []
    for asset in normalized_source.get("diagram_assets", []):
        raw_files = [str(item) for item in asset.get("raw_files", []) if str(item).strip()]
        local_raw_paths: list[str] = []
        for filename in raw_files:
            for record in downloads_by_key.get(asset_key(filename), []):
                local_raw_paths.append(str(record.get("stored_path") or ""))
        local_raw_paths = [item for item in local_raw_paths if item]
        assets.append(
            {
                "primary_label": str(asset.get("primary_label") or ""),
                "raw_available": bool(asset.get("raw_available")),
                "rendered_available": bool(asset.get("rendered_available")),
                "raw_files": raw_files,
                "local_raw_paths": local_raw_paths,
            }
        )
    return assets


def pwcli(session: str, pwcli_path: str, *args: str) -> str:
    completed = subprocess.run(
        [pwcli_path, "--session", session, *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return completed.stdout


def run_code(session: str, pwcli_path: str, code: str) -> str:
    return pwcli(session, pwcli_path, "run-code", code)


def js(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def ensure_page_ready(session: str, pwcli_path: str, page_url: str, state_file: str | None, headed: bool) -> None:
    open_args = ["open", page_url]
    if headed:
        open_args.append("--headed")
    pwcli(session, pwcli_path, *open_args)
    if state_file:
        pwcli(session, pwcli_path, "state-load", state_file)
        pwcli(session, pwcli_path, "goto", page_url)
    run_code(
        session,
        pwcli_path,
        """
await page.waitForLoadState('domcontentloaded');
await page.waitForLoadState('networkidle').catch(() => {});
const editors = page.locator('[contenteditable="true"]');
await editors.first().waitFor({ timeout: 30000 });
""".strip(),
    )


def ensure_toggle_section(session: str, pwcli_path: str, section_title: str) -> str:
    return run_code(
        session,
        pwcli_path,
        f"""
const sectionTitle = {js(section_title)};
const existing = page.getByText(sectionTitle, {{ exact: true }}).first();
if (await existing.count()) {{
  await existing.scrollIntoViewIfNeeded();
  await existing.click();
  return 'existing';
}}
const editors = page.locator('[contenteditable="true"]');
const count = await editors.count();
if (!count) throw new Error('Notion editor is not ready. Please sign in to Notion in the opened browser.');
await editors.nth(count - 1).scrollIntoViewIfNeeded();
await editors.nth(count - 1).click();
await page.keyboard.press('Escape').catch(() => {{}});
await page.keyboard.press('End').catch(() => {{}});
await page.keyboard.press('Enter');
await page.keyboard.type('/toggle');
await page.waitForTimeout(600);
await page.keyboard.press('Enter');
await page.keyboard.type(sectionTitle);
await page.keyboard.press('Enter');
await page.waitForTimeout(600);
return 'created';
""".strip(),
    )


def focus_section_body(session: str, pwcli_path: str, section_title: str) -> None:
    run_code(
        session,
        pwcli_path,
        f"""
const sectionTitle = {js(section_title)};
const section = page.getByText(sectionTitle, {{ exact: true }}).first();
await section.scrollIntoViewIfNeeded();
const box = await section.boundingBox();
if (!box) throw new Error(`Unable to find diagram section: ${{sectionTitle}}`);
await page.mouse.click(box.x + 24, box.y + box.height + 18);
await page.waitForTimeout(300);
""".strip(),
    )


def marker_exists(session: str, pwcli_path: str, marker_text: str) -> bool:
    output = run_code(
        session,
        pwcli_path,
        f"""
const markerText = {js(marker_text)};
return (await page.getByText(markerText, {{ exact: true }}).count()) > 0;
""".strip(),
    )
    return "true" in output.lower()


def visible_file_exists(session: str, pwcli_path: str, filename: str) -> bool:
    output = run_code(
        session,
        pwcli_path,
        f"""
const filename = {js(filename)};
return (await page.getByText(filename, {{ exact: true }}).count()) > 0;
""".strip(),
    )
    return "true" in output.lower()


def append_marker(session: str, pwcli_path: str, section_title: str, marker_text: str) -> None:
    focus_section_body(session, pwcli_path, section_title)
    run_code(
        session,
        pwcli_path,
        f"""
await page.keyboard.type({js(marker_text)});
await page.keyboard.press('Enter');
await page.waitForTimeout(250);
""".strip(),
    )


def upload_file(session: str, pwcli_path: str, section_title: str, file_path: str) -> None:
    focus_section_body(session, pwcli_path, section_title)
    run_code(
        session,
        pwcli_path,
        """
await page.keyboard.type('/file');
await page.waitForTimeout(500);
await page.keyboard.press('Enter');
await page.waitForTimeout(800);
""".strip(),
    )
    run_code(
        session,
        pwcli_path,
        f"""
const filePath = {js(file_path)};
const fileInput = page.locator('input[type="file"]').last();
await fileInput.waitFor({{ timeout: 10000 }});
await fileInput.setInputFiles(filePath);
await page.waitForTimeout(1500);
""".strip(),
    )


def main() -> None:
    args = parse_args()
    normalized_source = load_json(Path(args.source_normalized_json))
    download_report = load_json(Path(args.diagram_download_report)) if args.diagram_download_report else None
    assets = build_assets(normalized_source, download_report)

    results: list[dict[str, Any]] = []
    for asset in assets:
        if asset["raw_available"] and asset["local_raw_paths"]:
            results.append(
                {
                    "primary_label": asset["primary_label"],
                    "status": "pending_upload" if args.diagram_delivery_mode == "upload_to_notion" else "archived_only",
                    "uploaded_files": [],
                    "image_only_marked": False,
                    "local_raw_paths": asset["local_raw_paths"],
                }
            )
        elif asset["raw_available"]:
            results.append(
                {
                    "primary_label": asset["primary_label"],
                    "status": "archived_only",
                    "uploaded_files": [],
                    "image_only_marked": False,
                    "local_raw_paths": [],
                }
            )
        else:
            results.append(
                {
                    "primary_label": asset["primary_label"],
                    "status": "image_only",
                    "uploaded_files": [],
                    "image_only_marked": True,
                    "local_raw_paths": [],
                }
            )

    if not args.dry_run and args.diagram_delivery_mode == "upload_to_notion":
        ensure_page_ready(args.session, args.pwcli, args.page_url, args.state_file, args.headed)
        ensure_toggle_section(args.session, args.pwcli, args.section_title)
        for asset, result in zip(assets, results, strict=False):
            if result["status"] == "image_only":
                marker_text = build_status_line(asset["primary_label"], "image-only")
                if not marker_exists(args.session, args.pwcli, marker_text):
                    append_marker(args.session, args.pwcli, args.section_title, marker_text)
                continue

            if result["status"] != "pending_upload":
                continue

            marker_text = build_status_line(asset["primary_label"], UPLOADED_STATUS)
            if not marker_exists(args.session, args.pwcli, marker_text):
                append_marker(args.session, args.pwcli, args.section_title, marker_text)

            uploaded_files: list[str] = []
            for file_path in asset["local_raw_paths"]:
                filename = Path(file_path).name
                if visible_file_exists(args.session, args.pwcli, filename):
                    uploaded_files.append(filename)
                    continue
                upload_file(args.session, args.pwcli, args.section_title, file_path)
                uploaded_files.append(filename)
            result["status"] = "uploaded_to_notion" if uploaded_files else "archived_only"
            result["uploaded_files"] = uploaded_files

    payload = {
        "page_url": args.page_url,
        "section_title": args.section_title,
        "diagram_delivery_mode": args.diagram_delivery_mode,
        "dry_run": args.dry_run,
        "assets": results,
    }

    if args.output:
        write_json(Path(args.output), payload)
    else:
        json.dump(payload, sys.stdout, ensure_ascii=False, indent=2)
        sys.stdout.write("\n")


if __name__ == "__main__":
    main()
