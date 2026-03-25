#!/usr/bin/env python3
"""Render a normalized source table as Notion-flavored table markup."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


ESCAPE_TRANSLATION = str.maketrans(
    {
        "\\": "\\\\",
        "~": "\\~",
        "$": "\\$",
        "[": "\\[",
        "]": "\\]",
        "{": "\\{",
        "}": "\\}",
        "|": "\\|",
        "^": "\\^",
    }
)


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def escape_rich_text(value: str) -> str:
    return value.translate(ESCAPE_TRANSLATION)


def infer_header_row(table: dict[str, Any]) -> bool:
    first_row = table.get("cell_rows", [])[:1]
    if not first_row:
        return False
    return all(str(cell.get("kind") or "") == "th" for cell in first_row[0])


def select_table(payload: dict[str, Any], table_index: int, section_substring: str | None) -> tuple[int, dict[str, Any]]:
    tables = payload.get("tables", [])
    if section_substring:
        lowered = section_substring.strip().lower()
        for index, table in enumerate(tables):
            section = str(table.get("section") or "").strip().lower()
            if lowered in section:
                return index, table
        raise SystemExit(f"No source table found for section substring: {section_substring}")
    if table_index < 0 or table_index >= len(tables):
        raise SystemExit(f"Table index out of range: {table_index} (tables={len(tables)})")
    return table_index, tables[table_index]


def render_table(table: dict[str, Any]) -> str:
    lines = [f'<table header-row="{"true" if infer_header_row(table) else "false"}">']
    for row in table.get("cell_rows", []):
        lines.append("<tr>")
        for cell in row:
            tag = "td"
            color = str(cell.get("color") or "").strip()
            attrs = f' color="{color}"' if color else ""
            text = escape_rich_text(str(cell.get("text") or ""))
            lines.append(f"<{tag}{attrs}>{text}</{tag}>")
        lines.append("</tr>")
    lines.append("</table>")
    return "\n".join(lines)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--normalized-json", required=True)
    parser.add_argument("--table-index", type=int, default=0)
    parser.add_argument("--section-contains")
    parser.add_argument("--output")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    payload = load_json(Path(args.normalized_json))
    index, table = select_table(payload, args.table_index, args.section_contains)
    rendered = render_table(table)
    if args.output:
        Path(args.output).write_text(rendered + "\n", encoding="utf-8")
    else:
        sys.stdout.write(f"<!-- table_index={index} section={table.get('section')!r} -->\n")
        sys.stdout.write(rendered)
        sys.stdout.write("\n")


if __name__ == "__main__":
    main()
