#!/usr/bin/env python3
"""Validate one or more Notion pages against Jira/Confluence source and current skill rules."""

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
from urllib.parse import urlsplit

from build_remediation_brief import build_brief
from diagram_utils import DEFAULT_DIAGRAM_SECTION_TITLE, asset_key, extract_diagram_section
from fetch_confluence_tree import extract_page_id
from link_utils import canonicalize_url, extract_document_links, has_corrupted_shortcode_segment


DEFAULT_BASE_URL = ""
VALIDATION_BASIS = "source_plus_current_rules"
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
PROVENANCE_LABEL_RE = re.compile(r"(원본 위키|source wiki|jira wiki 원문|open source)", re.IGNORECASE)
CONFLUENCE_PAGE_ID_RE = re.compile(r"confluence\s+pageid\s*[:=]\s*`?(\d+)`?", re.IGNORECASE)
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
PAGE_BLOCK_RE = re.compile(r"<page url=")
MENTION_PAGE_RE = re.compile(r"<mention-page url=")
IMAGE_RE = re.compile(r"!\[[^\]]*\]\(([^)]+)\)")
FILE_RE = re.compile(r'<file\s+src="([^"]+)"[^>]*>(.*?)</file>', re.IGNORECASE | re.DOTALL)
DATABASE_RE = re.compile(r"<database url=")
TABLE_COLOR_RE = re.compile(r"<(?:td|tr|col)\s+[^>]*color=\"([^\"]+)\"", re.IGNORECASE)
NOTION_ID_RE = re.compile(r"([0-9a-f]{32})", re.IGNORECASE)
TABS_RE = re.compile(r"<tabs>", re.IGNORECASE)
DETAILS_RE = re.compile(r"<details\b|toggle=\"true\"", re.IGNORECASE)
LEGACY_EXPAND_RE = re.compile(r"여기를 클릭하여 펼치기|click to expand", re.IGNORECASE)
TAB_PLACEHOLDER_RE = re.compile(r"빈\s*탭(?:입니다)?|empty\s+tab", re.IGNORECASE)
TAG_ONLY_RE = re.compile(r"^</?[a-z0-9_-]+(?:\s+[^>]*)?>$", re.IGNORECASE)
RAW_SOURCE_COLOR_MARKER_RE = re.compile(r"data-highlight-colour\s*=|highlight-#[0-9a-f]{6}", re.IGNORECASE)
RAW_SOURCE_UI_TAB_RE = re.compile(r'ac:name=["\']ui-tab["\']', re.IGNORECASE)
MANUAL_FOLLOWUP_PATTERNS = (
    re.compile(r"manual confirmation", re.IGNORECASE),
    re.compile(r"manual follow-?up", re.IGNORECASE),
    re.compile(r"manual review", re.IGNORECASE),
    re.compile(r"수동 확인 필요"),
    re.compile(r"수동 검토"),
)
ALLOWED_MANIFEST_FIELDS = {
    "source_jira_url",
    "target_notion_url",
    "label",
    "expected_operation_mode",
    "notes",
}


def default_codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex"))


def validation_root(path_value: str | None) -> Path:
    if path_value:
        return Path(path_value).expanduser()
    return default_codex_home() / "skill-runs" / "jira-wiki-to-notion" / "validation"


def now_timestamp(value: str | None) -> tuple[str, datetime]:
    created_at = datetime.now(timezone.utc)
    return value or created_at.strftime("%Y%m%dT%H%M%SZ"), created_at


def notion_page_id(url: str) -> str:
    match = NOTION_ID_RE.search(url.replace("-", ""))
    if not match:
        return "unknown-page"
    return match.group(1).lower()


def normalize_heading(value: str) -> str:
    cleaned = re.sub(r"<[^>]+>", " ", value)
    cleaned = re.sub(r"[\\*_`]+", "", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip().lower()


def load_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_text(path: Path, value: str) -> None:
    path.write_text(value.rstrip() + "\n", encoding="utf-8")


def dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    unique: list[str] = []
    for item in items:
        if not item or item in seen:
            continue
        seen.add(item)
        unique.append(item)
    return unique


def image_candidates_accounted_for(normalized_source: dict[str, Any], notion_info: dict[str, Any]) -> bool:
    image_candidates = normalized_source.get("image_candidates") or []
    if not image_candidates:
        return True

    diagram_section = notion_info.get("diagram_section") or {}
    if not diagram_section.get("present"):
        return False

    accounted = set(diagram_section.get("image_only_labels") or set()) | set(
        diagram_section.get("uploaded_labels") or set()
    )
    if not accounted:
        return False

    for candidate in image_candidates:
        label_key = asset_key(str(candidate.get("filename") or candidate.get("url") or ""))
        if label_key and label_key not in accounted:
            return False
    return True


def preferred_source_body_value(source_page_payload: dict[str, Any] | None) -> tuple[str, str]:
    if not isinstance(source_page_payload, dict):
        return "", ""

    page = source_page_payload.get("page") or {}
    body = page.get("body") or {}
    for key in ("storage", "export_view", "view", "styled_view"):
        value = (((body.get(key) or {}).get("value")) or "").strip()
        if value:
            return key, value
    return "", ""


def raw_source_indicators(source_page_payload: dict[str, Any] | None) -> dict[str, Any]:
    body_key, body_value = preferred_source_body_value(source_page_payload)
    if not body_value:
        return {"body_key": body_key, "color_marker_hits": 0, "ui_tab_hits": 0}

    return {
        "body_key": body_key,
        "color_marker_hits": len(RAW_SOURCE_COLOR_MARKER_RE.findall(body_value)),
        "ui_tab_hits": len(RAW_SOURCE_UI_TAB_RE.findall(body_value)),
    }


def run_python_script(script_path: Path, args: list[str]) -> None:
    subprocess.run([sys.executable, str(script_path), *args], check=True)


def count_markdown_tables(text: str) -> int:
    count = 0
    lines = text.splitlines()
    index = 0
    while index < len(lines) - 1:
        first = lines[index].strip()
        second = lines[index + 1].strip()
        if first.startswith("|") and first.endswith("|") and re.match(r"^\|(?:\s*:?-+:?\s*\|)+\s*$", second):
            count += 1
            index += 2
            while index < len(lines) and lines[index].strip().startswith("|"):
                index += 1
            continue
        index += 1
    return count


def extract_headings(text: str) -> list[str]:
    headings: list[str] = []
    for line in text.splitlines():
        match = HEADING_RE.match(line.strip())
        if match:
            headings.append(match.group(2).strip())
    return headings


def extract_sections(text: str) -> dict[str, str]:
    sections: dict[str, list[str]] = {}
    current_heading = ""
    for line in text.splitlines():
        match = HEADING_RE.match(line.strip())
        if match:
            current_heading = normalize_heading(match.group(2).strip())
            sections.setdefault(current_heading, [])
            continue
        if current_heading:
            sections[current_heading].append(line)
    return {heading: "\n".join(lines).strip() for heading, lines in sections.items()}


def extract_database_backed_headings(text: str) -> set[str]:
    headings: set[str] = set()
    current_heading = ""
    for line in text.splitlines():
        stripped = line.strip()
        match = HEADING_RE.match(stripped)
        if match:
            current_heading = normalize_heading(match.group(2).strip())
            continue
        if DATABASE_RE.search(stripped) and current_heading:
            headings.add(current_heading)
    return headings


def manual_followup_lines(text: str) -> list[str]:
    matches: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if any(pattern.search(stripped) for pattern in MANUAL_FOLLOWUP_PATTERNS):
            matches.append(stripped)
    return dedupe(matches)


def analyze_document(text: str) -> dict[str, Any]:
    headings = extract_headings(text)
    links = extract_document_links(text)
    corrupted_shortcode_links = [value for value in sorted(links) if has_corrupted_shortcode_segment(value)]
    diagram_section = extract_diagram_section(text, DEFAULT_DIAGRAM_SECTION_TITLE)
    html_tables = len(re.findall(r"<table(?:\s|>)", text, re.IGNORECASE))
    markdown_tables = count_markdown_tables(text)
    database_blocks = len(DATABASE_RE.findall(text))
    table_color_tokens = sorted(set(TABLE_COLOR_RE.findall(text)))
    table_artifact_hits = sum(text.lower().count(pattern) for pattern in ("<thead", "<tbody"))
    return {
        "text": text,
        "headings": headings,
        "normalized_headings": {normalize_heading(value) for value in headings},
        "section_bodies": extract_sections(text),
        "database_backed_headings": extract_database_backed_headings(text),
        "links": links,
        "canonical_links": {canonicalize_url(value) for value in links},
        "corrupted_shortcode_links": corrupted_shortcode_links,
        "page_blocks": len(PAGE_BLOCK_RE.findall(text)),
        "mention_pages": len(MENTION_PAGE_RE.findall(text)),
        "images": len(IMAGE_RE.findall(text)),
        "file_blocks": len(FILE_RE.findall(text)),
        "html_tables": html_tables,
        "markdown_tables": markdown_tables,
        "database_blocks": database_blocks,
        "table_blocks": html_tables + markdown_tables + database_blocks,
        "table_color_tokens": table_color_tokens,
        "table_artifact_hits": table_artifact_hits,
        "safe_provenance": bool(SAFE_PROVENANCE_RE.search(text)),
        "html_artifacts": sum(text.lower().count(pattern) for pattern in HTML_ARTIFACT_PATTERNS),
        "legacy_expand_artifacts": dedupe(LEGACY_EXPAND_RE.findall(text)),
        "manual_followup_lines": manual_followup_lines(text),
        "diagram_section": diagram_section,
    }


def iter_source_blocks(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for block in blocks:
        items.append(block)
        if block.get("type") == "toggle":
            items.extend(iter_source_blocks(block.get("blocks", [])))
        if block.get("type") == "tabs":
            for tab in block.get("tabs", []):
                items.extend(iter_source_blocks(tab.get("blocks", [])))
        if block.get("type") == "table":
            for row in block.get("cell_rows", []):
                for cell in row:
                    items.extend(iter_source_blocks(cell.get("blocks", [])))
    return items


def source_sections_with_block_type(normalized_source: dict[str, Any], block_type: str) -> list[str]:
    headings: list[str] = []
    for section in normalized_source.get("sections", []):
        section_heading = str(section.get("heading") or "").strip()
        if not section_heading:
            continue
        if any(block.get("type") == block_type for block in iter_source_blocks(section.get("blocks", []))):
            headings.append(section_heading)
    return dedupe(headings)


def source_compare_sections(normalized_source: dict[str, Any]) -> list[str]:
    headings: list[str] = []
    for section in normalized_source.get("sections", []):
        for block in section.get("blocks", []):
            if block.get("type") != "table":
                continue
            header_row = block.get("cell_rows", [])[:1]
            if not header_row:
                continue
            header_values = [normalize_heading(str(cell.get("text") or "")) for cell in header_row[0]]
            if not {"as-is", "to-be"}.issubset(set(header_values)):
                continue
            diagram_present = False
            for row in block.get("cell_rows", [])[1:]:
                for cell in row:
                    if any(item.get("type") == "diagram" for item in iter_source_blocks(cell.get("blocks", []))):
                        diagram_present = True
                        break
                if diagram_present:
                    break
            if diagram_present:
                heading = str(section.get("heading") or "").strip()
                if heading:
                    headings.append(heading)
    return dedupe(headings)


def notion_section_body(notion_info: dict[str, Any], heading: str) -> str:
    return str(notion_info["section_bodies"].get(normalize_heading(heading), "") or "")


def strip_markup(value: str) -> str:
    cleaned = re.sub(r"<[^>]+>", " ", value)
    cleaned = re.sub(r"[\\*_`]+", "", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def parse_notion_tabs(section_body: str) -> list[list[dict[str, Any]]]:
    groups: list[list[dict[str, Any]]] = []
    lines = section_body.splitlines()
    index = 0
    while index < len(lines):
        if lines[index].strip().lower() != "<tabs>":
            index += 1
            continue
        index += 1
        group: list[dict[str, Any]] = []
        while index < len(lines):
            stripped = lines[index].strip()
            lowered = stripped.lower()
            if lowered == "</tabs>":
                index += 1
                break
            if lowered != "<tab>":
                index += 1
                continue

            index += 1
            title = ""
            body_lines: list[str] = []
            while index < len(lines):
                candidate = lines[index]
                stripped_candidate = candidate.strip()
                lowered_candidate = stripped_candidate.lower()
                if lowered_candidate == "</tab>":
                    index += 1
                    break
                if not title and stripped_candidate:
                    title_candidate = strip_markup(stripped_candidate)
                    if title_candidate:
                        title = title_candidate
                        index += 1
                        continue
                body_lines.append(candidate)
                index += 1

            body = "\n".join(body_lines).strip()
            group.append(
                {
                    "title": title,
                    "normalized_title": normalize_heading(title),
                    "body": body,
                    "has_placeholder": bool(TAB_PLACEHOLDER_RE.search(body)),
                    "has_meaningful_body": tab_body_has_meaningful_content(body),
                }
            )
        if group:
            groups.append(group)
    return groups


def section_has_tabs(section_body: str) -> bool:
    return bool(TABS_RE.search(section_body))


def section_has_toggle(section_body: str) -> bool:
    return bool(DETAILS_RE.search(section_body))


def tab_body_has_meaningful_content(body: str) -> bool:
    for line in body.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if TAB_PLACEHOLDER_RE.search(stripped):
            continue
        if stripped.startswith("![]("):
            return True
        if TAG_ONLY_RE.match(stripped):
            continue
        if strip_markup(stripped):
            return True
    return False


def source_blocks_have_meaningful_content(blocks: list[dict[str, Any]]) -> bool:
    for block in blocks:
        block_type = str(block.get("type") or "")
        if block_type in {"table", "diagram", "image"}:
            return True
        if block_type == "list":
            if any(strip_markup(str(item)) for item in block.get("items", [])):
                return True
            continue
        if block_type == "toggle":
            if source_blocks_have_meaningful_content(block.get("blocks", [])):
                return True
            continue
        if block_type == "tabs":
            for tab in block.get("tabs", []):
                if source_blocks_have_meaningful_content(tab.get("blocks", [])):
                    return True
            continue
        text = strip_markup(str(block.get("text") or ""))
        if text:
            return True
    return False


def source_section_by_heading(normalized_source: dict[str, Any], heading: str) -> dict[str, Any] | None:
    normalized_heading = normalize_heading(heading)
    for section in normalized_source.get("sections", []):
        if normalize_heading(str(section.get("heading") or "")) == normalized_heading:
            return section
    return None


def source_tab_groups(normalized_source: dict[str, Any], heading: str) -> list[list[dict[str, Any]]]:
    section = source_section_by_heading(normalized_source, heading)
    if not section:
        return []

    groups: list[list[dict[str, Any]]] = []
    for block in section.get("blocks", []):
        if block.get("type") != "tabs":
            continue
        group: list[dict[str, Any]] = []
        for tab in block.get("tabs", []):
            title = str(tab.get("title") or "").strip()
            group.append(
                {
                    "title": title,
                    "normalized_title": normalize_heading(title),
                    "has_meaningful_body": source_blocks_have_meaningful_content(tab.get("blocks", [])),
                }
            )
        if group:
            groups.append(group)
    return groups


def has_safe_provenance(normalized_source: dict[str, Any], notion_info: dict[str, Any]) -> bool:
    text = notion_info["text"]
    if notion_info["safe_provenance"]:
        return True

    source_url = str(normalized_source.get("source_page_url") or "").strip()
    page_id = str(normalized_source.get("source_page_id") or "").strip()
    label_present = bool(PROVENANCE_LABEL_RE.search(text))
    url_present = bool(source_url and source_url in text)
    page_id_matches = {match.group(1) for match in CONFLUENCE_PAGE_ID_RE.finditer(text)}
    page_id_present = bool(page_id and (page_id in page_id_matches or f"pageId={page_id}" in text))
    return url_present and (label_present or page_id_present)


def make_finding(code: str, severity: str, message: str, details: list[str] | None = None) -> dict[str, Any]:
    payload = {
        "code": code,
        "severity": severity,
        "message": message,
    }
    if details:
        payload["details"] = details
    return payload


def status_from_findings(*finding_groups: list[dict[str, Any]]) -> str:
    severities = [finding["severity"] for group in finding_groups for finding in group]
    if "fail" in severities:
        return "fail"
    if "warn" in severities:
        return "warn"
    return "pass"


def ensure_source_page(
    source_mode: str,
    source_jira_url: str,
    source_page_json: str | None,
    confluence_page_id: str | None,
    base_url: str | None,
    output_dir: Path,
    scripts_dir: Path,
    insecure: bool,
) -> Path:
    source_dest = output_dir / "source-page.json"
    if source_page_json:
        shutil.copy2(source_page_json, source_dest)
        return source_dest

    if source_mode != "live_jira":
        raise SystemExit("--source-page-json is required when source_mode=archived_source")

    fetch_args = ["--output", str(source_dest)]
    if insecure:
        fetch_args.append("--insecure")
    if source_jira_url:
        fetch_args.extend(["page", "--page-url", source_jira_url])
    else:
        if not confluence_page_id or not base_url:
            raise SystemExit("live_jira validation requires --source-jira-url or (--confluence-page-id and --base-url)")
        fetch_args.extend(["--base-url", base_url, "page", "--page-id", confluence_page_id])
    run_python_script(scripts_dir / "fetch_confluence_tree.py", fetch_args)
    return source_dest


def ensure_normalized(
    source_normalized_json: str | None,
    output_dir: Path,
    scripts_dir: Path,
    source_page_json_path: Path,
) -> Path:
    normalized_dest = output_dir / "source-normalized.json"
    if source_normalized_json:
        shutil.copy2(source_normalized_json, normalized_dest)
        return normalized_dest

    run_python_script(
        scripts_dir / "normalize_confluence_page.py",
        ["--input", str(source_page_json_path), "--output", str(normalized_dest)],
    )
    return normalized_dest


def ordered_missing_headings(source_sections: list[dict[str, Any]], notion_info: dict[str, Any]) -> list[str]:
    missing: list[str] = []
    for section in source_sections:
        heading = str(section.get("heading") or "").strip()
        if not section.get("blocks"):
            continue
        if heading and normalize_heading(heading) not in notion_info["normalized_headings"]:
            missing.append(heading)
    return missing


def heading_order_issues(source_sections: list[dict[str, Any]], notion_info: dict[str, Any]) -> list[str]:
    source_headings = [str(section.get("heading") or "").strip() for section in source_sections if section.get("blocks")]
    source_headings = [heading for heading in source_headings if heading]
    source_indexes: list[int] = []
    notion_order = [normalize_heading(heading) for heading in notion_info["headings"]]
    next_search_start = 0
    for heading in source_headings:
        normalized = normalize_heading(heading)
        if normalized not in notion_info["normalized_headings"]:
            continue
        try:
            match_index = notion_order.index(normalized, next_search_start)
        except ValueError:
            match_index = notion_order.index(normalized)
        source_indexes.append(match_index)
        next_search_start = match_index + 1
    if source_indexes != sorted(source_indexes):
        return source_headings
    return []


def source_link_gaps(normalized_source: dict[str, Any], notion_info: dict[str, Any]) -> list[str]:
    def root_url_covered_by_deeper_link(href: str) -> bool:
        parsed = urlsplit(canonicalize_url(href))
        if not parsed.scheme or not parsed.netloc:
            return False
        if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
            return False
        for actual in notion_info["canonical_links"]:
            actual_parsed = urlsplit(actual)
            if (actual_parsed.scheme.lower(), actual_parsed.netloc.lower()) != (
                parsed.scheme.lower(),
                parsed.netloc.lower(),
            ):
                continue
            if actual_parsed.path not in ("", "/") or actual_parsed.query or actual_parsed.fragment:
                return True
        return False

    def section_contains_link_text(section: dict[str, Any], link_text: str) -> bool:
        normalized_text = normalize_heading(link_text)
        if not normalized_text:
            return False
        for block in section.get("blocks", []):
            if block.get("type") == "list":
                for item in block.get("items", []):
                    if normalized_text in normalize_heading(str(item)):
                        return True
            if block.get("type") == "table":
                for row in block.get("rows", []):
                    for cell in row:
                        if normalized_text in normalize_heading(str(cell)):
                            return True
        return False

    def hidden_inside_database_section(link: dict[str, Any]) -> bool:
        link_text = str(link.get("text") or "").strip()
        if not link_text or not notion_info["database_backed_headings"]:
            return False
        for section in normalized_source.get("sections", []):
            heading = normalize_heading(str(section.get("heading") or ""))
            if heading not in notion_info["database_backed_headings"]:
                continue
            if section_contains_link_text(section, link_text):
                return True
        return False

    gaps: list[str] = []
    for link in normalized_source.get("links", []):
        href = link.get("href")
        if not href or link.get("kind") != "anchor":
            continue
        if canonicalize_url(href) in notion_info["canonical_links"]:
            continue
        if root_url_covered_by_deeper_link(href):
            continue
        if hidden_inside_database_section(link):
            continue
        if href:
            gaps.append(href)
    return dedupe(gaps)


def meaningful_source_table_count(normalized_source: dict[str, Any]) -> int:
    count = 0
    for table in normalized_source.get("tables", []):
        rows = table.get("rows", [])
        if len(rows) < 2:
            continue
        max_columns = max((sum(1 for cell in row if str(cell).strip()) for row in rows), default=0)
        if max_columns < 2:
            continue
        count += 1
    return count


def colored_source_table_details(normalized_source: dict[str, Any]) -> list[str]:
    details: list[str] = []
    for index, table in enumerate(normalized_source.get("tables", []), start=1):
        if not table.get("has_semantic_color"):
            continue
        section = str(table.get("section") or "").strip() or f"table#{index}"
        palette = ", ".join(table.get("palette") or [])
        details.append(f"{section} [{palette}]")
    return details


def source_image_block_count(normalized_source: dict[str, Any]) -> int:
    count = 0
    for section in normalized_source.get("sections", []):
        for block in section.get("blocks", []):
            if block.get("type") == "image":
                count += 1
    return count


def build_source_fidelity_findings(
    normalized_source: dict[str, Any],
    notion_info: dict[str, Any],
    source_page_payload: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    missing_headings = ordered_missing_headings(normalized_source.get("sections", []), notion_info)
    if missing_headings:
        findings.append(
            make_finding(
                "missing_source_sections",
                "fail",
                "One or more source sections are missing from the Notion page.",
                missing_headings,
            )
        )

    order_issues = heading_order_issues(normalized_source.get("sections", []), notion_info)
    if order_issues and not missing_headings:
        findings.append(
            make_finding(
                "source_heading_order_changed",
                "warn",
                "Source section headings are present but their order differs from the source.",
                order_issues,
            )
        )

    link_gaps = source_link_gaps(normalized_source, notion_info)
    if link_gaps:
        findings.append(
            make_finding(
                "missing_source_links",
                "warn",
                "One or more meaningful source links are missing from the Notion page.",
                link_gaps,
            )
        )

    source_tables = meaningful_source_table_count(normalized_source)
    if source_tables and notion_info["table_blocks"] == 0:
        findings.append(
            make_finding(
                "missing_source_tables",
                "fail",
                "The source contains tables, but the Notion page has no detectable table blocks.",
                [f"source_tables={source_tables}"],
            )
        )
    elif source_tables and notion_info["table_blocks"] < source_tables:
        findings.append(
            make_finding(
                "partial_table_coverage",
                "warn",
                "The Notion page appears to contain fewer tables than the source.",
                [f"source_tables={source_tables}", f"target_tables={notion_info['table_blocks']}"],
            )
        )

    colored_tables = colored_source_table_details(normalized_source)
    raw_indicators = raw_source_indicators(source_page_payload)
    if raw_indicators["color_marker_hits"] and not colored_tables:
        details = [
            f"body={raw_indicators['body_key'] or 'unknown'}",
            f"color_markers={raw_indicators['color_marker_hits']}",
        ]
        if raw_indicators["ui_tab_hits"]:
            details.append(f"ui_tab_markers={raw_indicators['ui_tab_hits']}")
        findings.append(
            make_finding(
                "source_normalization_color_markers_lost",
                "warn",
                "The raw source contains semantic color markers, but normalization produced no colored source tables.",
                details,
            )
        )
    if colored_tables and not notion_info["table_color_tokens"]:
        findings.append(
            make_finding(
                "missing_meaningful_table_colors",
                "warn",
                "The source uses meaningful table background colors, but the Notion page has no detectable colored table cells.",
                colored_tables,
            )
        )

    image_candidates = normalized_source.get("image_candidates", [])
    if source_image_block_count(normalized_source) and notion_info["images"] == 0:
        details = []
        for image in image_candidates[:10]:
            details.append(image.get("filename") or image.get("url") or "unnamed-image")
        findings.append(
            make_finding(
                "missing_source_images",
                "warn",
                "The source contains image candidates, but the Notion page has no detectable image blocks.",
                details,
            )
        )

    if normalized_source.get("children") and notion_info["page_blocks"] == 0 and notion_info["mention_pages"] == 0:
        findings.append(
            make_finding(
                "missing_child_page_signals",
                "warn",
                "The source page has child pages, but the Notion page shows no page blocks or page mentions.",
                [f"source_children={len(normalized_source.get('children', []))}"],
            )
        )

    missing_tabs: list[str] = []
    tab_title_mismatches: list[str] = []
    tab_body_missing: list[str] = []
    tab_placeholders: list[str] = []
    for heading in source_sections_with_block_type(normalized_source, "tabs"):
        section_body = notion_section_body(notion_info, heading)
        if not section_has_tabs(section_body):
            missing_tabs.append(heading)
            continue

        source_groups = source_tab_groups(normalized_source, heading)
        target_groups = parse_notion_tabs(section_body)
        if len(target_groups) < len(source_groups):
            missing_tabs.append(heading)
            continue

        for index, source_group in enumerate(source_groups):
            target_group = target_groups[index]
            source_titles = [tab["normalized_title"] for tab in source_group]
            target_titles = [tab["normalized_title"] for tab in target_group]
            if source_titles != target_titles:
                tab_title_mismatches.append(
                    f"{heading}: expected [{', '.join(tab['title'] for tab in source_group)}] | found [{', '.join(tab['title'] for tab in target_group)}]"
                )
                continue
            for source_tab, target_tab in zip(source_group, target_group):
                if not source_tab["has_meaningful_body"]:
                    continue
                detail = f"{heading} :: {source_tab['title']}"
                if target_tab["has_placeholder"]:
                    tab_placeholders.append(detail)
                    continue
                if not target_tab["has_meaningful_body"]:
                    tab_body_missing.append(detail)

    if missing_tabs:
        findings.append(
            make_finding(
                "missing_source_tabs",
                "fail",
                "The source contains ui-tabs/ui-tab content, but the corresponding Notion sections do not contain tabs.",
                missing_tabs,
            )
        )
    if tab_title_mismatches:
        findings.append(
            make_finding(
                "source_tab_titles_mismatch",
                "fail",
                "The source tab titles or order do not match the Notion tab group.",
                tab_title_mismatches,
            )
        )
    if tab_body_missing:
        findings.append(
            make_finding(
                "source_tab_bodies_missing",
                "fail",
                "One or more source tabs have meaningful body content, but the matching Notion tabs are empty.",
                tab_body_missing,
            )
        )
    if tab_placeholders:
        findings.append(
            make_finding(
                "source_tab_placeholder_present",
                "fail",
                "One or more Notion tabs still contain placeholder copy such as `빈 탭입니다` or `empty tab`.",
                tab_placeholders,
            )
        )

    missing_toggles = [
        heading
        for heading in source_sections_with_block_type(normalized_source, "toggle")
        if not section_has_toggle(notion_section_body(notion_info, heading))
    ]
    if missing_toggles:
        findings.append(
            make_finding(
                "missing_source_toggles",
                "fail",
                "The source contains expand content, but the corresponding Notion sections do not contain toggles/details.",
                missing_toggles,
            )
        )

    damaged_compare_sections: list[str] = []
    for heading in source_compare_sections(normalized_source):
        section_body = notion_section_body(notion_info, heading)
        if not section_body:
            continue
        image_count = len(IMAGE_RE.findall(section_body))
        if "<database url=" in section_body:
            continue
        if image_count < 2 and "<columns>" not in section_body and "<tabs>" not in section_body:
            damaged_compare_sections.append(heading)
    if damaged_compare_sections:
        findings.append(
            make_finding(
                "damaged_compare_sections",
                "fail",
                "A source compare section is present, but the Notion section no longer renders as a usable visual comparison.",
                damaged_compare_sections,
            )
        )

    return findings


def diagram_rule_findings(normalized_source: dict[str, Any], notion_info: dict[str, Any]) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    section = notion_info["diagram_section"]
    diagram_assets = normalized_source.get("diagram_assets", [])
    if not diagram_assets:
        return findings

    uploaded_file_keys = set(section["uploaded_file_keys"])
    image_only_labels = set(section["image_only_labels"])

    for asset in diagram_assets:
        label_key = asset_key(asset.get("primary_label") or "")
        raw_file_keys = {asset_key(item) for item in asset.get("raw_files", []) if str(item).strip()}
        if asset.get("raw_available"):
            if not raw_file_keys.intersection(uploaded_file_keys):
                findings.append(
                    make_finding(
                        "diagram_raw_not_uploaded",
                        "warn",
                        "A draw.io raw source exists in the source attachments, but no uploaded Notion file was detected.",
                        [str(asset.get("primary_label") or "")],
                    )
                )
            continue

        if label_key and label_key not in image_only_labels:
            findings.append(
                make_finding(
                    "diagram_image_only_not_marked",
                    "warn",
                    "A diagram without editable raw source should be marked as image-only in the Notion diagram section.",
                    [str(asset.get("primary_label") or "")],
                )
            )

    return findings


def build_rule_compliance_findings(normalized_source: dict[str, Any], notion_info: dict[str, Any]) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []

    if not has_safe_provenance(normalized_source, notion_info):
        findings.append(
            make_finding(
                "missing_provenance_block",
                "fail",
                "The Notion page does not contain a recognizable provenance block.",
            )
        )

    if notion_info["html_artifacts"] > 0:
        findings.append(
            make_finding(
                "html_artifacts_present",
                "warn",
                "Imported HTML or CSS artifacts are still present in the Notion page.",
                [f"artifact_hits={notion_info['html_artifacts']}"],
            )
        )

    if notion_info["table_artifact_hits"] > 0:
        findings.append(
            make_finding(
                "non_native_table_markup",
                "warn",
                "Imported table artifact markup is still present inside the Notion page.",
                [f"table_artifact_hits={notion_info['table_artifact_hits']}"],
            )
        )

    if notion_info["manual_followup_lines"]:
        findings.append(
            make_finding(
                "manual_followup_unresolved",
                "warn",
                "The Notion page still contains visible manual follow-up markers.",
                notion_info["manual_followup_lines"],
            )
        )

    if notion_info["corrupted_shortcode_links"]:
        findings.append(
            make_finding(
                "corrupted_shortcode_links_present",
                "warn",
                "One or more external links contain corrupted shortcode path segments such as `❌` instead of the original SharePoint-style segment.",
                notion_info["corrupted_shortcode_links"],
            )
        )

    if notion_info["legacy_expand_artifacts"]:
        findings.append(
            make_finding(
                "legacy_expand_artifacts_present",
                "fail",
                "Legacy expand placeholder text is still visible instead of a native Notion toggle/details block.",
                notion_info["legacy_expand_artifacts"],
            )
        )

    compare_db_sections = [
        heading for heading in source_compare_sections(normalized_source) if "<database url=" in notion_section_body(notion_info, heading)
    ]
    if compare_db_sections:
        findings.append(
            make_finding(
                "compare_section_rendered_as_database",
                "fail",
                "A visual AS-IS/TO-BE compare section was incorrectly rendered as a database block.",
                compare_db_sections,
            )
        )

    if normalized_source.get("diagram_assets") and not notion_info["diagram_section"]["present"]:
        findings.append(
            make_finding(
                "missing_diagram_sources_section",
                "warn",
                f"The Notion page does not contain the `{DEFAULT_DIAGRAM_SECTION_TITLE}` toggle section.",
            )
        )

    findings.extend(diagram_rule_findings(normalized_source, notion_info))
    return findings


def build_manual_followups(
    normalized_source: dict[str, Any],
    notion_info: dict[str, Any],
    source_findings: list[dict[str, Any]],
    rule_findings: list[dict[str, Any]],
) -> list[str]:
    followups = list(notion_info["manual_followup_lines"])

    for finding in source_findings + rule_findings:
        if finding["code"] == "missing_source_images":
            followups.append(finding["message"])
        if finding["code"] == "diagram_raw_not_uploaded":
            followups.append(f"Upload editable raw diagram files for: {', '.join(finding.get('details', []))}")

    if normalized_source.get("image_candidates") and notion_info["images"] == 0 and not image_candidates_accounted_for(
        normalized_source, notion_info
    ):
        followups.append("Confirm whether source visuals should be re-added as images or retained as manual follow-up callouts.")

    return dedupe(followups)


def build_suggested_actions(
    normalized_source: dict[str, Any],
    notion_text: str,
    source_findings: list[dict[str, Any]],
    rule_findings: list[dict[str, Any]],
) -> list[str]:
    brief = build_brief(normalized_source, notion_text)
    actions = list(brief.get("checklist", []))

    finding_to_action = {
        "missing_provenance_block": "Add a provenance block with the source page URL and Confluence page ID.",
        "html_artifacts_present": "Remove imported HTML or CSS artifacts and rebuild the affected content as native Notion blocks.",
        "non_native_table_markup": "Replace HTML table markup with native Notion table content.",
        "missing_source_tabs": "Rebuild source ui-tabs/ui-tab groups as native Notion tabs with the original tab titles.",
        "source_tab_titles_mismatch": "Rebuild the Notion tab group so the tab titles and order match the source section.",
        "source_tab_bodies_missing": "Rewrite the source tab group so each Notion tab contains the original body content inside the tab.",
        "source_tab_placeholder_present": "Remove placeholder tab content such as `빈 탭입니다` and restore the original source tab body.",
        "missing_source_toggles": "Restore Confluence expand content as a native Notion toggle/details block.",
        "damaged_compare_sections": "Rebuild the AS-IS/TO-BE compare section as a visual comparison instead of flattened text.",
        "legacy_expand_artifacts_present": "Remove legacy expand placeholder text such as `여기를 클릭하여 펼치기...` and restore a native toggle.",
        "compare_section_rendered_as_database": "Replace the accidental inline database with a visual compare section that keeps the source diagrams.",
        "manual_followup_unresolved": "Review and resolve remaining manual follow-up callouts or warnings.",
        "corrupted_shortcode_links_present": "Replace corrupted external shortcode paths like `❌` with a Notion-safe encoded form such as `%3Ax%3A` while preserving the source destination.",
        "missing_child_page_signals": "Restore or preserve child page blocks or page mentions where the source page acts as a hub.",
        "missing_meaningful_table_colors": "Rebuild meaning-bearing source table cells with the nearest Notion table cell background colors.",
        "source_normalization_color_markers_lost": "Inspect source normalization coverage before trusting repair or validation; raw source color markers were lost before normalization.",
        "missing_diagram_sources_section": f"Add a `{DEFAULT_DIAGRAM_SECTION_TITLE}` toggle section for editable diagram sources.",
        "diagram_raw_not_uploaded": "Upload draw.io raw files into the Notion diagram sources section.",
        "diagram_image_only_not_marked": "Mark diagrams without editable raw sources as image-only in the Notion diagram sources section.",
    }
    for finding in source_findings + rule_findings:
        action = finding_to_action.get(finding["code"])
        if action:
            actions.append(action)
    return dedupe(actions)


def render_validation_report(result: dict[str, Any]) -> str:
    context = result["operation_context"]
    lines = [
        f"# Validation Report: {result.get('label') or result['target_notion_url']}",
        "",
        f"- Status: `{result['status']}`",
        f"- Source Jira URL: {result['source_jira_url']}",
        f"- Target Notion URL: {result['target_notion_url']}",
        f"- Validation mode: `{context['validation_mode']}`",
        f"- Validation basis: `{context['validation_basis']}`",
        f"- Source mode: `{context['source_mode']}`",
        f"- Expected operation mode: `{context['expected_operation_mode']}`",
        "",
        "## Source Fidelity Findings",
    ]
    if result["source_fidelity_findings"]:
        for finding in result["source_fidelity_findings"]:
            lines.append(f"- [{finding['severity']}] `{finding['code']}`: {finding['message']}")
            for detail in finding.get("details", []):
                lines.append(f"  - {detail}")
    else:
        lines.append("- No source fidelity issues were detected.")

    lines.extend(["", "## Rule Compliance Findings"])
    if result["rule_compliance_findings"]:
        for finding in result["rule_compliance_findings"]:
            lines.append(f"- [{finding['severity']}] `{finding['code']}`: {finding['message']}")
            for detail in finding.get("details", []):
                lines.append(f"  - {detail}")
    else:
        lines.append("- No rule compliance issues were detected.")

    lines.extend(["", "## Manual Follow-Ups"])
    if result["manual_followups"]:
        lines.extend(f"- {item}" for item in result["manual_followups"])
    else:
        lines.append("- No manual follow-ups were inferred.")

    lines.extend(["", "## Suggested Actions"])
    if result["suggested_actions"]:
        lines.extend(f"- [ ] {item}" for item in result["suggested_actions"])
    else:
        lines.append("- [ ] No remediation actions were suggested.")

    return "\n".join(lines) + "\n"


def render_suggestions(result: dict[str, Any]) -> str:
    lines = [
        f"# Remediation Suggestions: {result.get('label') or result['target_notion_url']}",
        "",
        f"- Current validation status: `{result['status']}`",
        "",
        "## Suggested Actions",
    ]
    if result["suggested_actions"]:
        lines.extend(f"- [ ] {item}" for item in result["suggested_actions"])
    else:
        lines.append("- [ ] No remediation actions were suggested.")
    return "\n".join(lines) + "\n"


def build_validation_result(
    label: str | None,
    source_jira_url: str,
    target_notion_url: str,
    validation_mode: str,
    validation_basis: str,
    source_mode: str,
    expected_operation_mode: str,
    normalized_source: dict[str, Any],
    notion_text: str,
    source_page_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    notion_info = analyze_document(notion_text)
    source_findings = build_source_fidelity_findings(normalized_source, notion_info, source_page_payload)
    rule_findings = build_rule_compliance_findings(normalized_source, notion_info)
    manual_followups = build_manual_followups(normalized_source, notion_info, source_findings, rule_findings)
    suggested_actions = build_suggested_actions(normalized_source, notion_text, source_findings, rule_findings)
    status = status_from_findings(source_findings, rule_findings)
    return {
        "status": status,
        "label": label,
        "source_jira_url": source_jira_url,
        "target_notion_url": target_notion_url,
        "operation_context": {
            "validation_mode": validation_mode,
            "validation_basis": validation_basis,
            "source_mode": source_mode,
            "expected_operation_mode": expected_operation_mode,
        },
        "source_fidelity_findings": source_findings,
        "rule_compliance_findings": rule_findings,
        "manual_followups": manual_followups,
        "suggested_actions": suggested_actions,
    }


def write_page_outputs(
    output_dir: Path,
    notion_text_path: Path,
    result: dict[str, Any],
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(notion_text_path, output_dir / "notion-current.md")
    write_json(output_dir / "validation-result.json", result)
    write_text(output_dir / "validation-report.md", render_validation_report(result))
    write_text(output_dir / "remediation-suggestions.md", render_suggestions(result))


def page_output_dir(bundle_root_value: str | None, target_notion_url: str, timestamp: str) -> Path:
    return validation_root(bundle_root_value) / notion_page_id(target_notion_url) / timestamp


def batch_output_dir(bundle_root_value: str | None, timestamp: str) -> Path:
    return validation_root(bundle_root_value) / "batch" / timestamp


def validate_page_common(
    *,
    source_mode: str,
    source_jira_url: str,
    target_notion_url: str,
    notion_text_path: Path,
    source_page_json: str | None,
    source_normalized_json: str | None,
    confluence_page_id: str | None,
    base_url: str | None,
    output_dir: Path,
    scripts_dir: Path,
    insecure: bool,
    label: str | None,
    expected_operation_mode: str | None,
    validation_mode: str,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    source_page_path = ensure_source_page(
        source_mode=source_mode,
        source_jira_url=source_jira_url,
        source_page_json=source_page_json,
        confluence_page_id=confluence_page_id,
        base_url=base_url,
        output_dir=output_dir,
        scripts_dir=scripts_dir,
        insecure=insecure,
    )
    normalized_path = ensure_normalized(source_normalized_json, output_dir, scripts_dir, source_page_path)
    source_page_payload = load_json(source_page_path)
    normalized_source = load_json(normalized_path)
    notion_text = load_text(notion_text_path)
    result = build_validation_result(
        label=label,
        source_jira_url=source_jira_url,
        target_notion_url=target_notion_url,
        validation_mode=validation_mode,
        validation_basis=VALIDATION_BASIS,
        source_mode=source_mode,
        expected_operation_mode=expected_operation_mode or "unknown",
        normalized_source=normalized_source,
        notion_text=notion_text,
        source_page_payload=source_page_payload,
    )
    write_page_outputs(output_dir, notion_text_path, result)
    return result


def render_batch_summary(summary: dict[str, Any]) -> str:
    lines = [
        "# Batch Validation Summary",
        "",
        f"- Status: `{summary['status']}`",
        f"- Total pages: `{summary['counts']['total']}`",
        f"- Pass: `{summary['counts']['pass']}`",
        f"- Warn: `{summary['counts']['warn']}`",
        f"- Fail: `{summary['counts']['fail']}`",
        "",
        "## Pages",
    ]
    for page in summary["pages"]:
        lines.append(f"- `{page['status']}` {page['label'] or page['target_notion_url']}")
        lines.append(f"  - Result: `{page['result_path']}`")
    return "\n".join(lines) + "\n"


def load_manifest_entries(path: Path) -> list[dict[str, Any]]:
    payload = load_json(path)
    entries = payload.get("entries") if isinstance(payload, dict) else payload
    if not isinstance(entries, list):
        raise SystemExit("Validation manifest must be a JSON array or an object with an 'entries' array.")
    validated: list[dict[str, Any]] = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise SystemExit(f"Manifest entry {index} must be an object.")
        unknown_keys = sorted(set(entry) - ALLOWED_MANIFEST_FIELDS)
        if unknown_keys:
            raise SystemExit(f"Manifest entry {index} has unsupported keys: {', '.join(unknown_keys)}")
        if not entry.get("source_jira_url") or not entry.get("target_notion_url"):
            raise SystemExit(f"Manifest entry {index} requires source_jira_url and target_notion_url.")
        validated.append(entry)
    return validated


def build_batch_failure_result(entry: dict[str, Any], message: str) -> dict[str, Any]:
    return {
        "status": "fail",
        "label": entry.get("label"),
        "source_jira_url": entry["source_jira_url"],
        "target_notion_url": entry["target_notion_url"],
        "operation_context": {
            "validation_mode": "batch",
            "validation_basis": VALIDATION_BASIS,
            "source_mode": entry.get("_source_mode", "unknown"),
            "expected_operation_mode": entry.get("expected_operation_mode") or "unknown",
        },
        "source_fidelity_findings": [],
        "rule_compliance_findings": [
            make_finding("technical_validation_error", "fail", message),
        ],
        "manual_followups": ["Resolve the technical validation error and re-run validation."],
        "suggested_actions": ["Resolve the technical validation error and re-run validation."],
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    page_parser = subparsers.add_parser("page", help="Validate a single existing Notion page.")
    page_parser.add_argument("--source-mode", choices=("live_jira", "archived_source"), default="live_jira")
    page_parser.add_argument("--source-jira-url", required=True)
    page_parser.add_argument("--target-notion-url", required=True)
    page_parser.add_argument("--notion-text", required=True)
    page_parser.add_argument("--expected-operation-mode", choices=("repair_existing", "create_from_source"))
    page_parser.add_argument("--source-page-json")
    page_parser.add_argument("--source-normalized-json")
    page_parser.add_argument("--confluence-page-id")
    page_parser.add_argument("--base-url", default=os.getenv("JIRA_BASE_URL", DEFAULT_BASE_URL) or None)
    page_parser.add_argument("--output-dir")
    page_parser.add_argument("--bundle-root")
    page_parser.add_argument("--timestamp")
    page_parser.add_argument("--label")
    page_parser.add_argument("--insecure", action="store_true")

    batch_parser = subparsers.add_parser("batch", help="Validate multiple existing Notion pages from a JSON manifest.")
    batch_parser.add_argument("--source-mode", choices=("live_jira", "archived_source"), default="live_jira")
    batch_parser.add_argument("--manifest", required=True)
    batch_parser.add_argument("--notion-dumps-dir", required=True)
    batch_parser.add_argument("--source-page-json-dir")
    batch_parser.add_argument("--base-url", default=os.getenv("JIRA_BASE_URL", DEFAULT_BASE_URL) or None)
    batch_parser.add_argument("--output-dir")
    batch_parser.add_argument("--bundle-root")
    batch_parser.add_argument("--timestamp")
    batch_parser.add_argument("--insecure", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    scripts_dir = Path(__file__).resolve().parent
    timestamp, created_at = now_timestamp(getattr(args, "timestamp", None))

    if args.command == "page":
        output_dir = Path(args.output_dir).expanduser().resolve() if args.output_dir else page_output_dir(
            args.bundle_root,
            args.target_notion_url,
            timestamp,
        )
        result = validate_page_common(
            source_mode=args.source_mode,
            source_jira_url=args.source_jira_url,
            target_notion_url=args.target_notion_url,
            notion_text_path=Path(args.notion_text).expanduser().resolve(),
            source_page_json=args.source_page_json,
            source_normalized_json=args.source_normalized_json,
            confluence_page_id=args.confluence_page_id,
            base_url=args.base_url,
            output_dir=output_dir,
            scripts_dir=scripts_dir,
            insecure=args.insecure,
            label=args.label,
            expected_operation_mode=args.expected_operation_mode,
            validation_mode="page",
        )
        sys.stdout.write(str(output_dir) + "\n")
        if result["status"] == "fail":
            sys.exit(2)
        return

    output_dir = Path(args.output_dir).expanduser().resolve() if args.output_dir else batch_output_dir(args.bundle_root, timestamp)
    pages_dir = output_dir / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)
    entries = load_manifest_entries(Path(args.manifest).expanduser().resolve())
    notion_dumps_dir = Path(args.notion_dumps_dir).expanduser().resolve()
    source_json_dir = Path(args.source_page_json_dir).expanduser().resolve() if args.source_page_json_dir else None

    page_summaries: list[dict[str, Any]] = []
    counts = {"pass": 0, "warn": 0, "fail": 0}
    for entry in entries:
        entry = {**entry, "_source_mode": args.source_mode}
        page_id = notion_page_id(entry["target_notion_url"])
        page_dir = pages_dir / page_id
        notion_text_path = notion_dumps_dir / f"{page_id}.md"
        source_page_json = None
        if args.source_mode == "archived_source":
            if source_json_dir is None:
                result = build_batch_failure_result(entry, "--source-page-json-dir is required for archived_source batch validation.")
                page_dir.mkdir(parents=True, exist_ok=True)
                write_json(page_dir / "validation-result.json", result)
                write_text(page_dir / "validation-report.md", render_validation_report(result))
                write_text(page_dir / "remediation-suggestions.md", render_suggestions(result))
                page_summaries.append(
                    {
                        "label": entry.get("label"),
                        "target_notion_url": entry["target_notion_url"],
                        "status": result["status"],
                        "result_path": str((page_dir / "validation-result.json").relative_to(output_dir)),
                    }
                )
                counts[result["status"]] += 1
                continue
            source_page_id = extract_page_id(entry["source_jira_url"])
            source_page_json = str(source_json_dir / f"{source_page_id}.json")

        if not notion_text_path.exists():
            result = build_batch_failure_result(entry, f"Missing notion dump: {notion_text_path}")
            page_dir.mkdir(parents=True, exist_ok=True)
            write_json(page_dir / "validation-result.json", result)
            write_text(page_dir / "validation-report.md", render_validation_report(result))
            write_text(page_dir / "remediation-suggestions.md", render_suggestions(result))
            page_summaries.append(
                {
                    "label": entry.get("label"),
                    "target_notion_url": entry["target_notion_url"],
                    "status": result["status"],
                    "result_path": str((page_dir / "validation-result.json").relative_to(output_dir)),
                }
            )
            counts[result["status"]] += 1
            continue

        try:
            result = validate_page_common(
                source_mode=args.source_mode,
                source_jira_url=entry["source_jira_url"],
                target_notion_url=entry["target_notion_url"],
                notion_text_path=notion_text_path,
                source_page_json=source_page_json,
                source_normalized_json=None,
                confluence_page_id=None,
                base_url=args.base_url,
                output_dir=page_dir,
                scripts_dir=scripts_dir,
                insecure=args.insecure,
                label=entry.get("label"),
                expected_operation_mode=entry.get("expected_operation_mode"),
                validation_mode="batch",
            )
        except Exception as exc:  # pragma: no cover - defensive batch isolation
            result = build_batch_failure_result(entry, f"Validation error: {exc}")
            page_dir.mkdir(parents=True, exist_ok=True)
            write_json(page_dir / "validation-result.json", result)
            write_text(page_dir / "validation-report.md", render_validation_report(result))
            write_text(page_dir / "remediation-suggestions.md", render_suggestions(result))

        counts[result["status"]] += 1
        page_summaries.append(
            {
                "label": entry.get("label"),
                "target_notion_url": entry["target_notion_url"],
                "status": result["status"],
                "result_path": str((page_dir / "validation-result.json").relative_to(output_dir)),
            }
        )

    batch_status = "fail" if counts["fail"] else "warn" if counts["warn"] else "pass"
    summary = {
        "status": batch_status,
        "created_at": created_at.isoformat(),
        "validation_basis": VALIDATION_BASIS,
        "counts": {
            "total": len(entries),
            **counts,
        },
        "pages": page_summaries,
    }
    write_json(output_dir / "batch-validation-summary.json", summary)
    write_text(output_dir / "batch-validation-summary.md", render_batch_summary(summary))
    sys.stdout.write(str(output_dir) + "\n")
    if batch_status == "fail":
        sys.exit(2)


if __name__ == "__main__":
    main()
