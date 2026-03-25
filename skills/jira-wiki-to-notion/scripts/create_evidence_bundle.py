#!/usr/bin/env python3
"""Create a shareable evidence bundle for a Jira wiki -> Notion remediation run."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from diagram_utils import asset_key
from link_utils import canonicalize_url, extract_document_links
from normalize_confluence_page import derive_diagram_assets


DEFAULT_BASE_URL = ""
HTML_ARTIFACT_PATTERNS = (
    "<![cdata[",
    "<style",
    "font-family:",
    "<thead",
    "<tbody",
    "&lt;style",
    "background-color:",
)
SAFE_PROVENANCE_RE = re.compile(
    r"(?:원본 위키|Source wiki):\s+\[(?:원본 보기|Open source)\]\(https?://[^)]+\)"
)
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
PAGE_BLOCK_RE = re.compile(r"<page url=")
MENTION_PAGE_RE = re.compile(r"<mention-page url=")
IMAGE_RE = re.compile(r"!\[[^\]]*\]\(([^)]+)\)")
TABLE_RE = re.compile(r"<table(?:\s|>)")
NOTION_ID_RE = re.compile(r"([0-9a-f]{32})", re.IGNORECASE)
TAXONOMY_ORDER = [
    "page_creation",
    "provenance_added",
    "html_artifact_cleanup",
    "heading_restructure",
    "table_rebuild",
    "link_restoration",
    "child_page_preservation",
    "image_preservation",
    "image_fallback",
    "diagram_archival",
    "duplicate_block_cleanup",
    "manual_followup",
]


def default_codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex"))


def dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    unique: list[str] = []
    for item in items:
        if not item or item in seen:
            continue
        seen.add(item)
        unique.append(item)
    return unique


def notion_page_id(url: str) -> str:
    match = NOTION_ID_RE.search(url.replace("-", ""))
    if not match:
        return "unknown-page"
    return match.group(1).lower()


def normalize_heading(value: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[\\*_`]+", "", value)).strip().lower()


def load_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def run_python_script(script_path: Path, args: list[str]) -> None:
    subprocess.run([sys.executable, str(script_path), *args], check=True)


def maybe_load_json(path: Path | None) -> dict[str, Any] | None:
    if not path or not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def ensure_source_page(args: argparse.Namespace, bundle_dir: Path, scripts_dir: Path) -> Path:
    source_dest = bundle_dir / "source-page.json"
    if args.source_page_json:
        shutil.copy2(args.source_page_json, source_dest)
        return source_dest

    if args.source_mode != "live_jira":
        raise SystemExit("--source-page-json is required when source_mode=archived_source")
    if not args.confluence_page_id and not args.source_page_url:
        raise SystemExit("--source-page-url or --confluence-page-id is required when source_mode=live_jira")
    if args.confluence_page_id and not args.source_page_url and not args.base_url:
        raise SystemExit("--base-url is required when source_mode=live_jira uses --confluence-page-id")

    fetch_args = ["--output", str(source_dest)]
    if args.insecure:
        fetch_args.append("--insecure")
    if args.source_page_url:
        fetch_args.extend(["page", "--page-url", args.source_page_url])
    else:
        fetch_args.extend(["--base-url", args.base_url, "page", "--page-id", args.confluence_page_id])
    run_python_script(scripts_dir / "fetch_confluence_tree.py", fetch_args)
    return source_dest


def ensure_normalized(args: argparse.Namespace, bundle_dir: Path, scripts_dir: Path, source_page_json: Path) -> Path:
    normalized_dest = bundle_dir / "source-normalized.json"
    if args.source_normalized_json:
        shutil.copy2(args.source_normalized_json, normalized_dest)
        return normalized_dest

    run_python_script(
        scripts_dir / "normalize_confluence_page.py",
        ["--input", str(source_page_json), "--output", str(normalized_dest)],
    )
    return normalized_dest


def ensure_diagram_download_report(
    args: argparse.Namespace,
    bundle_dir: Path,
    scripts_dir: Path,
    source_page_json: Path,
) -> tuple[Path | None, Path | None]:
    if args.diagram_delivery_mode not in {"upload_to_notion", "archive_only"}:
        return None, None

    raw_dir = bundle_dir / "diagrams" / "raw"
    report_path = bundle_dir / "diagram-download-report.json"

    if args.diagram_download_report:
        report_source = Path(args.diagram_download_report).expanduser()
        shutil.copy2(report_source, report_path)
        if args.diagram_raw_dir:
            source_raw_dir = Path(args.diagram_raw_dir).expanduser()
            raw_dir.mkdir(parents=True, exist_ok=True)
            for item in source_raw_dir.iterdir():
                if item.is_file():
                    shutil.copy2(item, raw_dir / item.name)
        return report_path, raw_dir if raw_dir.exists() else None

    if args.source_mode != "live_jira":
        return None, None

    raw_dir.mkdir(parents=True, exist_ok=True)
    download_args = [
        "--source-page-json",
        str(source_page_json),
        "--output-dir",
        str(raw_dir),
        "--report",
        str(report_path),
    ]
    if args.insecure:
        download_args.append("--insecure")
    run_python_script(scripts_dir / "download_diagram_sources.py", download_args)
    return report_path, raw_dir


def copy_diagram_sync_report(report_path: str | None, bundle_dir: Path) -> Path | None:
    if not report_path:
        return None
    source = Path(report_path).expanduser()
    dest = bundle_dir / "diagram-sync-report.json"
    shutil.copy2(source, dest)
    return dest


def merge_diagram_assets(
    diagram_assets: list[dict[str, Any]],
    download_report: dict[str, Any] | None,
    sync_report: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    downloads_by_key: dict[str, list[dict[str, Any]]] = {}
    for item in (download_report or {}).get("downloads", []):
        downloads_by_key.setdefault(asset_key(item.get("filename") or ""), []).append(item)

    sync_by_key: dict[str, dict[str, Any]] = {}
    for item in (sync_report or {}).get("assets", []):
        sync_by_key[asset_key(item.get("primary_label") or "")] = item

    merged: list[dict[str, Any]] = []
    for asset in diagram_assets:
        enriched = dict(asset)
        raw_local_paths: list[str] = []
        for filename in asset.get("raw_files", []):
            for record in downloads_by_key.get(asset_key(filename), []):
                stored_path = str(record.get("stored_path") or "").strip()
                if stored_path:
                    raw_local_paths.append(stored_path)
        raw_local_paths = dedupe(raw_local_paths)

        sync = sync_by_key.get(asset_key(asset.get("primary_label") or ""))
        upload_status = "image_only"
        uploaded_files: list[str] = []
        image_only_marked = False
        if asset.get("raw_available"):
            upload_status = "archived_only"
            if sync:
                upload_status = str(sync.get("status") or upload_status)
                uploaded_files = [str(item) for item in sync.get("uploaded_files", []) if str(item).strip()]
        else:
            image_only_marked = bool(sync and sync.get("image_only_marked"))
            if sync:
                upload_status = str(sync.get("status") or upload_status)

        enriched["local_raw_paths"] = raw_local_paths
        enriched["notion_upload_status"] = upload_status
        enriched["notion_uploaded_files"] = uploaded_files
        enriched["image_only_marked"] = image_only_marked
        merged.append(enriched)
    return merged


def analyze_document(text: str) -> dict[str, Any]:
    headings = [match.group(2).strip() for line in text.splitlines() if (match := HEADING_RE.match(line.strip()))]
    links = extract_document_links(text)
    return {
        "headings": headings,
        "normalized_headings": {normalize_heading(value) for value in headings},
        "links": links,
        "canonical_links": {canonicalize_url(value) for value in links},
        "page_blocks": len(PAGE_BLOCK_RE.findall(text)),
        "mention_pages": len(MENTION_PAGE_RE.findall(text)),
        "images": len(IMAGE_RE.findall(text)),
        "tables": len(TABLE_RE.findall(text)),
        "safe_provenance": bool(SAFE_PROVENANCE_RE.search(text)),
        "confluence_mentions": text.count("Confluence pageId:"),
        "html_artifacts": sum(text.lower().count(pattern) for pattern in HTML_ARTIFACT_PATTERNS),
    }


def source_links_not_in(before_links: set[str], normalized_source: dict[str, Any]) -> set[str]:
    missing: set[str] = set()
    canonical_links = {canonicalize_url(value) for value in before_links}
    for link in normalized_source.get("links", []):
        href = link.get("href")
        if href and link.get("kind") == "anchor" and canonicalize_url(href) not in canonical_links:
            missing.add(href)
    return missing


def infer_change_categories(
    operation_mode: str,
    before: dict[str, Any],
    after: dict[str, Any],
    normalized_source: dict[str, Any],
    diagram_assets: list[dict[str, Any]],
    manual_categories: list[str],
) -> list[str]:
    categories: set[str] = set(manual_categories)

    if operation_mode == "create_from_source":
        categories.add("page_creation")
    if after["safe_provenance"] and not before["safe_provenance"]:
        categories.add("provenance_added")
    if before["html_artifacts"] > after["html_artifacts"]:
        categories.add("html_artifact_cleanup")
    if before["headings"] != after["headings"]:
        categories.add("heading_restructure")
    if normalized_source.get("tables"):
        categories.add("table_rebuild")

    before_missing = source_links_not_in(before["links"], normalized_source)
    after_missing = source_links_not_in(after["links"], normalized_source)
    if before_missing and len(after_missing) < len(before_missing):
        categories.add("link_restoration")

    if before["page_blocks"] or after["page_blocks"] or normalized_source.get("children"):
        categories.add("child_page_preservation")
    if after["images"] or normalized_source.get("image_candidates"):
        categories.add("image_preservation")
    if any(asset.get("raw_available") or asset.get("rendered_available") for asset in diagram_assets):
        categories.add("diagram_archival")
    if before["confluence_mentions"] > 1 or after["confluence_mentions"] == 1 and before["confluence_mentions"] > after["confluence_mentions"]:
        categories.add("duplicate_block_cleanup")

    ordered = [name for name in TAXONOMY_ORDER if name in categories]
    extras = sorted(name for name in categories if name not in TAXONOMY_ORDER)
    return ordered + extras


def infer_changed_sections(before: dict[str, Any], after: dict[str, Any], normalized_source: dict[str, Any]) -> list[str]:
    changed: list[str] = []
    if after["safe_provenance"] and not before["safe_provenance"]:
        changed.append("Document prologue: source provenance block added")
    if before["html_artifacts"] > after["html_artifacts"]:
        changed.append("Imported HTML-like artifacts removed from the existing page body")
    if normalized_source.get("tables"):
        changed.append("Table regions reviewed against source tables")

    before_headings = before["normalized_headings"]
    after_headings = after["normalized_headings"]
    for section in normalized_source.get("sections", []):
        heading = str(section.get("heading") or "").strip()
        normalized_heading = normalize_heading(heading)
        if heading and normalized_heading in after_headings and normalized_heading not in before_headings:
            changed.append(f"Added source section heading: {heading}")

    if not changed and before != after:
        changed.append("Document formatting or structure changed without adding new source headings")
    return dedupe(changed)


def infer_preserved_elements(before: dict[str, Any], after: dict[str, Any], normalized_source: dict[str, Any]) -> list[str]:
    preserved: list[str] = []
    if after["page_blocks"] >= before["page_blocks"] and after["page_blocks"] > 0:
        preserved.append("Child page blocks remained in place")
    if after["mention_pages"] >= before["mention_pages"] and after["mention_pages"] > 0:
        preserved.append("Page mentions remained in place")
    if (before["tables"] or normalized_source.get("tables")) and after["tables"] > 0:
        preserved.append("Table blocks are still present after remediation")
    if (before["images"] or normalized_source.get("image_candidates")) and after["images"] > 0:
        preserved.append("Visual blocks are still present after remediation")
    if after["links"] and len(after["links"]) >= len(before["links"]):
        preserved.append("Meaningful external links were preserved")
    return dedupe(preserved)


def infer_manual_followups(
    after: dict[str, Any],
    normalized_source: dict[str, Any],
    diagram_assets: list[dict[str, Any]],
    evidence_mode: str,
    diagram_delivery_mode: str,
    before_screenshot: Path | None,
    after_screenshot: Path | None,
    manual_items: list[str],
) -> list[str]:
    followups = list(manual_items)

    if evidence_mode == "best_effort":
        if before_screenshot is None:
            followups.append("Before screenshot was not captured in best-effort mode.")
        if after_screenshot is None:
            followups.append("After screenshot was not captured in best-effort mode.")

    if normalized_source.get("image_candidates") and after["images"] == 0:
        followups.append("Source page contains image candidates, but the saved after-state shows no image blocks.")

    for asset in diagram_assets:
        if asset.get("asset_type") == "drawio" and not asset.get("raw_available"):
            followups.append(f"Draw.io raw source unavailable for {asset['primary_label']}; archived as image-only.")
        if asset.get("rendered_available") and not asset.get("raw_available") and asset.get("asset_type") != "drawio":
            followups.append(f"Diagram-like visual {asset['primary_label']} is stored as image-only.")
        if asset.get("raw_available") and diagram_delivery_mode == "upload_to_notion":
            if asset.get("notion_upload_status") != "uploaded_to_notion":
                followups.append(
                    f"Draw.io raw source for {asset['primary_label']} was archived locally but not uploaded to Notion."
                )
        if not asset.get("raw_available") and not asset.get("image_only_marked"):
            followups.append(f"Diagram {asset['primary_label']} needs an image-only marker in the Notion diagram section.")

    return dedupe(followups)


def build_change_report(
    bundle_id: str,
    manifest: dict[str, Any],
    changed_sections: list[str],
    preserved_elements: list[str],
    manual_followups: list[str],
) -> str:
    lines = [
        f"# Change Report: {manifest['notion_page_title']}",
        "",
        f"- Bundle ID: `{bundle_id}`",
        f"- Notion page: {manifest['notion_page_url']}",
        f"- Operation mode: `{manifest['operation_mode']}`",
        f"- Source mode: `{manifest['source_mode']}`",
        f"- Confluence page ID: `{manifest['confluence_page_id']}`",
    ]
    if manifest.get("source_page_url"):
        lines.append(f"- Source page URL: {manifest['source_page_url']}")
    lines.extend(["", "## Change Categories"])
    if manifest["change_categories"]:
        lines.extend(f"- `{item}`" for item in manifest["change_categories"])
    else:
        lines.append("- No change categories were inferred.")

    lines.extend(["", "## Modified Areas"])
    if changed_sections:
        lines.extend(f"- {item}" for item in changed_sections)
    else:
        lines.append("- No modified sections were inferred.")

    lines.extend(["", "## Preserved Elements"])
    if preserved_elements:
        lines.extend(f"- {item}" for item in preserved_elements)
    else:
        lines.append("- No preserved-element guarantees were inferred.")

    lines.extend(["", "## Diagram Handling"])
    if manifest["diagram_assets"]:
        for asset in manifest["diagram_assets"]:
            lines.append(
                f"- `{asset['primary_label']}`: handling=`{asset['handling']}`, raw_available=`{str(asset['raw_available']).lower()}`, future_edit_risk=`{asset['future_edit_risk']}`, notion_upload_status=`{asset.get('notion_upload_status', 'unknown')}`"
            )
    else:
        lines.append("- No diagram assets were detected.")

    lines.extend(["", "## Manual Follow-Ups"])
    if manual_followups:
        lines.extend(f"- {item}" for item in manual_followups)
    else:
        lines.append("- No manual follow-ups were inferred.")

    lines.extend(["", "## Artifact Inventory"])
    for key, path in manifest["artifacts"].items():
        lines.append(f"- `{key}` -> `{path}`")

    return "\n".join(lines) + "\n"


def bundle_root(path_value: str | None) -> Path:
    if path_value:
        return Path(path_value).expanduser()
    return default_codex_home() / "skill-runs" / "jira-wiki-to-notion"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--operation-mode", choices=("repair_existing", "create_from_source"), default="repair_existing")
    parser.add_argument("--source-mode", choices=("live_jira", "archived_source"), default="live_jira")
    parser.add_argument("--base-url", default=os.getenv("JIRA_BASE_URL", DEFAULT_BASE_URL) or None)
    parser.add_argument("--confluence-page-id")
    parser.add_argument("--source-page-url")
    parser.add_argument("--source-page-json")
    parser.add_argument("--source-normalized-json")
    parser.add_argument("--notion-page-url", required=True)
    parser.add_argument("--notion-page-title", required=True)
    parser.add_argument("--notion-before", required=True)
    parser.add_argument("--notion-after", required=True)
    parser.add_argument("--before-screenshot")
    parser.add_argument("--after-screenshot")
    parser.add_argument("--bundle-root")
    parser.add_argument("--timestamp")
    parser.add_argument("--evidence-mode", choices=("required", "best_effort"), default="required")
    parser.add_argument("--diagram-mode", default="preserve_image_and_archive_raw")
    parser.add_argument("--diagram-delivery-mode", choices=("upload_to_notion", "archive_only"), default="upload_to_notion")
    parser.add_argument("--diagram-download-report")
    parser.add_argument("--diagram-sync-report")
    parser.add_argument("--diagram-raw-dir")
    parser.add_argument("--sharing-audience", default="general")
    parser.add_argument("--change-category", action="append", default=[])
    parser.add_argument("--manual-followup", action="append", default=[])
    parser.add_argument("--insecure", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    scripts_dir = Path(__file__).resolve().parent
    created_at = datetime.now(timezone.utc)
    bundle_timestamp = args.timestamp or created_at.strftime("%Y%m%dT%H%M%SZ")
    page_id = notion_page_id(args.notion_page_url)
    bundle_dir = bundle_root(args.bundle_root) / page_id / bundle_timestamp
    bundle_dir.mkdir(parents=True, exist_ok=True)
    (bundle_dir / "screenshots").mkdir(parents=True, exist_ok=True)

    source_page_json = ensure_source_page(args, bundle_dir, scripts_dir)
    source_normalized_json = ensure_normalized(args, bundle_dir, scripts_dir, source_page_json)
    diagram_download_report_path, raw_diagram_dir = ensure_diagram_download_report(args, bundle_dir, scripts_dir, source_page_json)
    diagram_sync_report_path = copy_diagram_sync_report(args.diagram_sync_report, bundle_dir)

    before_doc_dest = bundle_dir / "notion-before.md"
    after_doc_dest = bundle_dir / "notion-after.md"
    shutil.copy2(args.notion_before, before_doc_dest)
    shutil.copy2(args.notion_after, after_doc_dest)

    if args.evidence_mode == "required":
        if not args.before_screenshot or not args.after_screenshot:
            raise SystemExit("before and after screenshots are required when evidence_mode=required")

    before_screenshot_dest = None
    after_screenshot_dest = None
    if args.before_screenshot:
        before_screenshot_dest = bundle_dir / "screenshots" / "before.png"
        shutil.copy2(args.before_screenshot, before_screenshot_dest)
    if args.after_screenshot:
        after_screenshot_dest = bundle_dir / "screenshots" / "after.png"
        shutil.copy2(args.after_screenshot, after_screenshot_dest)

    before_text = load_text(before_doc_dest)
    after_text = load_text(after_doc_dest)
    normalized_source = load_json(source_normalized_json)
    base_diagram_assets = normalized_source.get("diagram_assets") or derive_diagram_assets(
        normalized_source.get("attachments", []),
        normalized_source.get("image_candidates", []),
    )
    diagram_download_report = maybe_load_json(diagram_download_report_path)
    diagram_sync_report = maybe_load_json(diagram_sync_report_path)
    diagram_assets = merge_diagram_assets(base_diagram_assets, diagram_download_report, diagram_sync_report)

    before_info = analyze_document(before_text)
    after_info = analyze_document(after_text)
    change_categories = infer_change_categories(
        args.operation_mode,
        before_info,
        after_info,
        normalized_source,
        diagram_assets,
        args.change_category,
    )
    changed_sections = infer_changed_sections(before_info, after_info, normalized_source)
    preserved_elements = infer_preserved_elements(before_info, after_info, normalized_source)
    manual_followups = infer_manual_followups(
        after_info,
        normalized_source,
        diagram_assets,
        args.evidence_mode,
        args.diagram_delivery_mode,
        before_screenshot_dest,
        after_screenshot_dest,
        args.manual_followup,
    )

    artifacts = {
        "source_page_json": "source-page.json",
        "source_normalized_json": "source-normalized.json",
        "notion_before": "notion-before.md",
        "notion_after": "notion-after.md",
        "change_report": "change-report.md",
        "manifest": "manifest.json",
        "before_screenshot": "screenshots/before.png" if before_screenshot_dest else None,
        "after_screenshot": "screenshots/after.png" if after_screenshot_dest else None,
        "diagram_download_report": "diagram-download-report.json" if diagram_download_report_path else None,
        "diagram_sync_report": "diagram-sync-report.json" if diagram_sync_report_path else None,
        "diagram_raw_dir": "diagrams/raw" if raw_diagram_dir and raw_diagram_dir.exists() else None,
    }
    artifacts = {key: value for key, value in artifacts.items() if value is not None}

    manifest = {
        "bundle_id": bundle_timestamp,
        "archive_bundle_id": bundle_timestamp,
        "created_at": created_at.isoformat(),
        "notion_page_url": args.notion_page_url,
        "notion_page_title": args.notion_page_title,
        "operation_mode": args.operation_mode,
        "source_mode": args.source_mode,
        "source_page_url": args.source_page_url,
        "diagram_mode": args.diagram_mode,
        "diagram_delivery_mode": args.diagram_delivery_mode,
        "sharing_audience": args.sharing_audience,
        "confluence_page_id": normalized_source.get("source_page_id") or args.confluence_page_id or "unknown",
        "change_categories": change_categories,
        "artifacts": artifacts,
        "diagram_assets": diagram_assets,
        "manual_followups": manual_followups,
    }

    change_report_path = bundle_dir / "change-report.md"
    change_report_path.write_text(
        build_change_report(bundle_timestamp, manifest, changed_sections, preserved_elements, manual_followups),
        encoding="utf-8",
    )
    write_json(bundle_dir / "manifest.json", manifest)

    sys.stdout.write(str(bundle_dir) + "\n")


if __name__ == "__main__":
    main()
