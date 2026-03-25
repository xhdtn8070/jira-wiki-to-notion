#!/usr/bin/env python3
"""Compare normalized Confluence content against a fetched Notion page dump."""

from __future__ import annotations

import argparse
import json
import re
import sys
from typing import Any

from link_utils import extract_document_links, notion_safe_url, urls_equivalent


HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")


def normalize_title(value: str) -> str:
    value = re.sub(r"<[^>]+>", " ", value)
    value = re.sub(r"\\", "", value)
    value = re.sub(r"\s+", " ", value)
    return value.strip().lower()


def extract_headings(text: str) -> list[str]:
    headings: list[str] = []
    for line in text.splitlines():
        match = HEADING_RE.match(line.strip())
        if match:
            headings.append(normalize_title(match.group(2)))
    return headings


def load_json(path: str) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def load_text(path: str) -> str:
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read()


def build_brief(normalized_source: dict[str, Any], notion_text: str) -> dict[str, Any]:
    notion_headings = extract_headings(notion_text)
    notion_links = extract_document_links(notion_text)

    source_sections = normalized_source.get("sections", [])
    source_links = normalized_source.get("links", [])
    image_candidates = normalized_source.get("image_candidates", [])

    keep: list[str] = []
    add: list[str] = []
    rewrite: list[str] = []

    for section in source_sections:
        heading = section.get("heading", "")
        normalized_heading = normalize_title(heading)
        if normalized_heading in notion_headings:
            rewrite.append(heading)
        else:
            add.append(heading)

    if normalized_source.get("summary"):
        keep.append("Keep or refresh the overview/summary using the source summary.")
    if normalized_source.get("tables"):
        keep.append("Rebuild source tables in Notion table blocks instead of keeping HTML artifacts.")

    link_gaps = []
    for link in source_links:
        href = link.get("href")
        if href and link.get("kind") == "anchor":
            if not any(urls_equivalent(href, candidate) for candidate in notion_links):
                link_copy = dict(link)
                safe_href = notion_safe_url(href)
                if safe_href != href:
                    link_copy["notion_safe_href"] = safe_href
                link_gaps.append(link_copy)

    checklist: list[str] = []
    for heading in add:
        checklist.append(f"Add missing section: {heading}")
    for heading in rewrite:
        checklist.append(f"Rewrite existing section from source of truth: {heading}")
    for link in link_gaps:
        safe_href = link.get("notion_safe_href")
        if safe_href and safe_href != link["href"]:
            checklist.append(f"Restore source link with Notion-safe shortcode encoding: {safe_href}")
        else:
            checklist.append(f"Restore source link: {link['href']}")
    for image in image_candidates:
        target = image.get("filename") or image.get("url") or "unnamed-image"
        checklist.append(f"Confirm image handling for: {target}")

    return {
        "source_title": normalized_source.get("title"),
        "source_page_id": normalized_source.get("source_page_id"),
        "notion_headings": notion_headings,
        "keep": keep,
        "add_sections": add,
        "rewrite_sections": rewrite,
        "link_gaps": link_gaps,
        "image_followups": image_candidates,
        "checklist": checklist,
    }


def render_markdown(brief: dict[str, Any]) -> str:
    lines = [
        f"# Remediation Brief: {brief.get('source_title', 'Unknown source')}",
        "",
        f"- Source page ID: {brief.get('source_page_id', 'unknown')}",
        "",
        "## Keep",
    ]
    if brief["keep"]:
        lines.extend(f"- {item}" for item in brief["keep"])
    else:
        lines.append("- No guaranteed keep items were inferred.")

    lines.extend(["", "## Add"])
    if brief["add_sections"]:
        lines.extend(f"- {item}" for item in brief["add_sections"])
    else:
        lines.append("- No missing source headings were inferred.")

    lines.extend(["", "## Rewrite"])
    if brief["rewrite_sections"]:
        lines.extend(f"- {item}" for item in brief["rewrite_sections"])
    else:
        lines.append("- No matching headings were found to rewrite.")

    lines.extend(["", "## Link Gaps"])
    if brief["link_gaps"]:
        lines.extend(f"- {item['href']}" for item in brief["link_gaps"])
    else:
        lines.append("- No obvious source link gaps were inferred.")

    lines.extend(["", "## Image Follow-Ups"])
    if brief["image_followups"]:
        for image in brief["image_followups"]:
            label = image.get("filename") or image.get("url") or "unnamed-image"
            lines.append(f"- {label}")
    else:
        lines.append("- No source image candidates were found.")

    lines.extend(["", "## Checklist"])
    if brief["checklist"]:
        lines.extend(f"- [ ] {item}" for item in brief["checklist"])
    else:
        lines.append("- [ ] Review the page manually; no automatic checklist items were inferred.")

    return "\n".join(lines)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--normalized-json", required=True)
    parser.add_argument("--notion-text", required=True, help="Path to a saved Notion fetch text dump.")
    parser.add_argument("--output", help="Optional output path.")
    parser.add_argument("--format", choices=("json", "markdown"), default="markdown")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    normalized_source = load_json(args.normalized_json)
    notion_text = load_text(args.notion_text)
    brief = build_brief(normalized_source, notion_text)
    if args.format == "json":
        rendered = json.dumps(brief, ensure_ascii=False, indent=2)
    else:
        rendered = render_markdown(brief)

    if args.output:
        with open(args.output, "w", encoding="utf-8") as handle:
            handle.write(rendered)
            handle.write("\n")
        return
    sys.stdout.write(rendered)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
