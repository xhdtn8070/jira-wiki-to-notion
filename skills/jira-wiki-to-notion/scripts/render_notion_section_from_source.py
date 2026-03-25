#!/usr/bin/env python3
"""Render one normalized source section into Notion-flavored Markdown."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from render_notion_table_from_source import render_table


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
    return str(value).translate(ESCAPE_TRANSLATION)


def indent_lines(text: str, level: int) -> str:
    prefix = "\t" * level
    return "\n".join(f"{prefix}{line}" if line else line for line in text.splitlines())


def find_section(payload: dict[str, Any], heading: str) -> dict[str, Any]:
    for section in payload.get("sections", []):
        if str(section.get("heading") or "").strip() == heading:
            return section
    raise SystemExit(f"Unknown section heading: {heading}")


def diagram_url(block: dict[str, Any], diagram_map: dict[str, str]) -> str:
    candidates = [str(block.get("diagram_name") or "").strip()]
    candidates.extend(str(item).strip() for item in block.get("rendered_filenames", []) if str(item).strip())
    for candidate in candidates:
        if candidate and candidate in diagram_map:
            return diagram_map[candidate]
    return ""


def is_compare_table(block: dict[str, Any]) -> bool:
    if block.get("type") != "table":
        return False
    cell_rows = block.get("cell_rows", [])
    if len(cell_rows) < 2 or len(cell_rows[0]) < 2:
        return False
    headers = {str(cell.get("text") or "").strip().lower() for cell in cell_rows[0][:2]}
    if not {"as-is", "to-be"}.issubset(headers):
        return False
    for row in cell_rows[1:]:
        for cell in row[:2]:
            nested_blocks = cell.get("blocks", [])
            if any(str(item.get("type") or "") == "diagram" for item in nested_blocks):
                return True
    return False


def render_paragraph(text: str) -> str:
    return escape_rich_text(text)


def render_list(block: dict[str, Any], indent: int) -> str:
    lines = []
    for item in block.get("items", []):
        lines.append(f"- {escape_rich_text(str(item))}")
    return indent_lines("\n".join(lines), indent)


def render_diagram(block: dict[str, Any], diagram_map: dict[str, str], indent: int) -> str:
    url = diagram_url(block, diagram_map)
    caption = escape_rich_text(str(block.get("diagram_name") or block.get("text") or "Diagram"))
    if not url:
        return indent_lines(f"Diagram: {caption}", indent)
    return indent_lines(f"![{caption}]({url})", indent)


def render_compare_columns(block: dict[str, Any], diagram_map: dict[str, str], indent: int) -> str:
    cell_rows = block.get("cell_rows", [])
    header_row = cell_rows[0]
    compare_row = cell_rows[1]
    lines = ["<columns>"]
    for index in range(2):
        header = escape_rich_text(str(header_row[index].get("text") or "").strip())
        cell = compare_row[index]
        lines.append("\t<column>")
        lines.append(f"\t\t### {header}")
        for nested in cell.get("blocks", []):
            lines.append(indent_lines(render_block(nested, diagram_map, 0), 2))
        lines.append("\t</column>")
    lines.append("</columns>")
    return indent_lines("\n".join(lines), indent)


def render_tabs(block: dict[str, Any], diagram_map: dict[str, str], indent: int) -> str:
    lines = ["<tabs>"]
    for tab in block.get("tabs", []):
        title = escape_rich_text(str(tab.get("title") or "Tab"))
        lines.append("\t<tab>")
        lines.append(f"\t\t{title}")
        for child in tab.get("blocks", []):
            lines.append(indent_lines(render_block(child, diagram_map, 0), 2))
        lines.append("\t</tab>")
    lines.append("</tabs>")
    return indent_lines("\n".join(lines), indent)


def render_toggle(block: dict[str, Any], diagram_map: dict[str, str], indent: int) -> str:
    title = escape_rich_text(str(block.get("title") or "상세 보기"))
    lines = ["<details>", f"<summary>{title}</summary>"]
    for child in block.get("blocks", []):
        lines.append(indent_lines(render_block(child, diagram_map, 0), 1))
    lines.append("</details>")
    return indent_lines("\n".join(lines), indent)


def render_block(block: dict[str, Any], diagram_map: dict[str, str], indent: int = 0) -> str:
    block_type = str(block.get("type") or "")
    if block_type == "paragraph":
        return indent_lines(render_paragraph(str(block.get("text") or "")), indent)
    if block_type == "list":
        return render_list(block, indent)
    if block_type == "diagram":
        return render_diagram(block, diagram_map, indent)
    if block_type == "tabs":
        return render_tabs(block, diagram_map, indent)
    if block_type == "toggle":
        return render_toggle(block, diagram_map, indent)
    if block_type == "table":
        if is_compare_table(block):
            return render_compare_columns(block, diagram_map, indent)
        return indent_lines(render_table(block), indent)
    return indent_lines(escape_rich_text(str(block.get("text") or "")), indent)


def render_section(section: dict[str, Any], diagram_map: dict[str, str]) -> str:
    chunks = [render_block(block, diagram_map, 0) for block in section.get("blocks", [])]
    return "\n".join(chunk for chunk in chunks if chunk).strip()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--normalized-json", required=True)
    parser.add_argument("--section-heading", required=True)
    parser.add_argument("--diagram-map-json")
    parser.add_argument("--output")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    payload = load_json(Path(args.normalized_json))
    section = find_section(payload, args.section_heading)
    diagram_map = load_json(Path(args.diagram_map_json)) if args.diagram_map_json else {}
    rendered = render_section(section, diagram_map)
    if args.output:
        Path(args.output).write_text(rendered.rstrip() + "\n", encoding="utf-8")
    else:
        print(rendered)


if __name__ == "__main__":
    main()
