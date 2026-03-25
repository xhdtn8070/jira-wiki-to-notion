#!/usr/bin/env python3
"""Build a validation manifest JSON from a page-mapping markdown file."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

FIELD_NAMES = {
    "Notion page": "notion_page",
    "Notion pilot page": "notion_page",
    "Notion title": "notion_title",
    "Notion pilot title": "notion_title",
    "Confluence page ID": "confluence_page_id",
    "Confluence pilot page ID": "confluence_page_id",
    "Notion root page": "ignore",
    "Confluence root page ID": "ignore",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mapping-md", required=True, help="Path to page-mapping markdown.")
    parser.add_argument("--base-url", required=True, help="Confluence base URL, for example https://wiki.example.com")
    parser.add_argument("--output", required=True, help="Output validation manifest path.")
    parser.add_argument(
        "--expected-operation-mode",
        default="repair_existing",
        choices=("repair_existing", "create_from_source"),
        help="Value to include in each manifest entry.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        help="Optional maximum number of entries to emit, preserving input order.",
    )
    parser.add_argument(
        "--include-page-ids",
        nargs="*",
        default=[],
        help="Optional allowlist of Confluence page IDs. If provided, emit only matching entries.",
    )
    return parser.parse_args()


def normalize_base_url(value: str) -> str:
    return value.rstrip("/")


def build_entry(base_url: str, notion_url: str, label: str, page_id: str, expected_operation_mode: str) -> dict[str, str]:
    return {
        "label": label,
        "source_jira_url": f"{base_url}/pages/viewpage.action?pageId={page_id}",
        "target_notion_url": notion_url,
        "expected_operation_mode": expected_operation_mode,
    }


def extract_backticked_value(line: str) -> str | None:
    start = line.find("`")
    end = line.rfind("`")
    if start == -1 or end == -1 or end <= start:
        return None
    return line[start + 1 : end].strip()


def tokenize_mapping(text: str) -> list[tuple[str, str]]:
    tokens: list[tuple[str, str]] = []
    lines = text.splitlines()
    index = 0

    while index < len(lines):
        stripped = lines[index].strip()
        if not stripped.startswith("- ") or not stripped.endswith(":"):
            index += 1
            continue

        raw_name = stripped[2:-1].strip()
        field_name = FIELD_NAMES.get(raw_name)
        if not field_name:
            index += 1
            continue

        value: str | None = None
        probe = index + 1
        while probe < len(lines):
            candidate = lines[probe].strip()
            if not candidate:
                probe += 1
                continue
            if candidate.startswith("- "):
                value = extract_backticked_value(candidate)
            break

        if value is not None:
            tokens.append((field_name, value))
        index = probe

    return tokens


def collect_entries(text: str, base_url: str, expected_operation_mode: str) -> list[dict[str, str]]:
    entries: list[dict[str, str]] = []
    seen_targets: set[str] = set()
    current_url: str | None = None
    current_label: str | None = None

    for field_name, value in tokenize_mapping(text):
        if field_name == "ignore":
            continue
        if field_name == "notion_page":
            current_url = value
            continue
        if field_name == "notion_title":
            current_label = value
            continue
        if field_name == "confluence_page_id":
            if not current_url or not current_label:
                raise SystemExit(
                    "Encountered a Confluence page ID before a complete Notion page/title pair in the mapping."
                )
            if current_url in seen_targets:
                raise SystemExit(f"Duplicate Notion page URL found in mapping: {current_url}")
            entries.append(build_entry(base_url, current_url, current_label, value, expected_operation_mode))
            seen_targets.add(current_url)
            current_url = None
            current_label = None

    if not entries:
        raise SystemExit("No source-target pairs were parsed from the mapping markdown.")
    return entries


def main() -> None:
    args = parse_args()
    mapping_path = Path(args.mapping_md).expanduser()
    output_path = Path(args.output).expanduser()
    base_url = normalize_base_url(args.base_url)

    text = mapping_path.read_text(encoding="utf-8")
    entries = collect_entries(text, base_url, args.expected_operation_mode)

    if args.include_page_ids:
        allowlist = set(args.include_page_ids)
        entries = [
            entry
            for entry in entries
            if entry["source_jira_url"].rsplit("=", 1)[-1] in allowlist
        ]

    if args.limit is not None:
        entries = entries[: args.limit]

    if not entries:
        raise SystemExit("No entries remain after applying filters.")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(entries, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    sys.stdout.write(f"Wrote {len(entries)} entries to {output_path}\n")


if __name__ == "__main__":
    main()
