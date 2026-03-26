#!/usr/bin/env python3
"""Normalize Confluence storage content into a Notion remediation-friendly shape."""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from link_utils import sanitize_extracted_url

try:
    from bs4 import BeautifulSoup
    from bs4 import NavigableString
    from bs4.element import Tag
except Exception:  # pragma: no cover - optional dependency
    BeautifulSoup = None
    NavigableString = Any
    Tag = Any


XML_NAMESPACES = {
    "ac": "http://atlassian.com/content",
    "ri": "http://atlassian.com/resource/identifier",
}
HEADING_LEVELS = {f"h{level}": level for level in range(1, 7)}
LIST_TAGS = {"ul", "ol"}
RAW_DIAGRAM_SUFFIXES = (".drawio", ".dio", ".drawio.xml")
RENDERED_SUFFIXES = (".drawio.png", ".drawio.svg", ".png", ".jpg", ".jpeg", ".svg", ".webp")
HIGHLIGHT_CLASS_RE = re.compile(r"highlight-(#(?:[0-9a-fA-F]{6}))")


def local_name(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def collapse_whitespace(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def text_content(node: ET.Element) -> str:
    parts = [node.text or ""]
    for child in list(node):
        child_name = local_name(child.tag)
        if child_name == "link" and child.text:
            parts.append(child.text)
        else:
            parts.append(text_content(child))
        parts.append(child.tail or "")
    return collapse_whitespace(html.unescape(" ".join(parts)))


def serialize_list(node: ET.Element) -> list[str]:
    items: list[str] = []
    for child in list(node):
        if local_name(child.tag) == "li":
            value = text_content(child)
            if value:
                items.append(value)
    return items


def hex_to_rgb(value: str) -> tuple[int, int, int] | None:
    match = re.fullmatch(r"#?([0-9a-fA-F]{6})", value.strip())
    if not match:
        return None
    digits = match.group(1)
    return tuple(int(digits[index : index + 2], 16) for index in (0, 2, 4))


def notion_bg_from_hex(value: str) -> str | None:
    rgb = hex_to_rgb(value)
    if not rgb:
        return None
    red, green, blue = rgb
    maximum = max(rgb)
    minimum = min(rgb)
    chroma = maximum - minimum

    if maximum < 40 or chroma < 18:
        return "gray_bg"

    if maximum == red:
        hue = ((green - blue) / chroma) % 6
    elif maximum == green:
        hue = ((blue - red) / chroma) + 2
    else:
        hue = ((red - green) / chroma) + 4
    hue_degrees = hue * 60

    if 15 <= hue_degrees < 35:
        return "brown_bg"
    if 30 <= hue_degrees < 42:
        return "orange_bg"
    if 42 <= hue_degrees < 75:
        return "yellow_bg"
    if 75 <= hue_degrees < 165:
        return "green_bg"
    if 165 <= hue_degrees < 250:
        return "blue_bg"
    if 250 <= hue_degrees < 290:
        return "purple_bg"
    if 290 <= hue_degrees < 345:
        return "pink_bg"
    return "red_bg"


def extract_et_cell_color(node: ET.Element) -> tuple[str | None, str | None]:
    raw_hex = (node.get("data-highlight-colour") or "").strip()
    if not raw_hex:
        class_name = (node.get("class") or "").strip()
        match = HIGHLIGHT_CLASS_RE.search(class_name)
        if match:
            raw_hex = match.group(1)
    if not raw_hex:
        return None, None
    return raw_hex, notion_bg_from_hex(raw_hex)


def render_et_cell_text(node: ET.Element) -> str:
    list_items = [text_content(child) for child in node.iter() if local_name(child.tag) == "li" and text_content(child)]
    if list_items:
        return "<br>".join(f"• {item}" for item in list_items)
    text = text_content(node)
    if any(local_name(child.tag) in {"strong", "b"} for child in node.iter()):
        return f"**{text}**" if text else text
    return text


def build_cell_record(cell_text: str, tag_name: str, raw_hex: str | None, notion_color: str | None) -> dict[str, Any]:
    record: dict[str, Any] = {"text": cell_text, "kind": tag_name}
    if raw_hex:
        record["source_bg_hex"] = raw_hex
    if notion_color:
        record["color"] = notion_color
    return record


def collect_tables_from_blocks(blocks: list[dict[str, Any]], section_heading: str | None) -> list[dict[str, Any]]:
    tables: list[dict[str, Any]] = []
    for block in blocks:
        block_type = str(block.get("type") or "")
        if block_type == "table":
            tables.append(
                {
                    "section": section_heading,
                    "rows": block.get("rows", []),
                    "cell_rows": block.get("cell_rows", []),
                    "has_semantic_color": block.get("has_semantic_color", False),
                    "palette": block.get("palette", []),
                }
            )
            for row in block.get("cell_rows", []):
                for cell in row:
                    tables.extend(collect_tables_from_blocks(cell.get("blocks", []), section_heading))
            continue

        if block_type == "tabs":
            for tab in block.get("tabs", []):
                tables.extend(collect_tables_from_blocks(tab.get("blocks", []), section_heading))
            continue

        if block_type == "toggle":
            tables.extend(collect_tables_from_blocks(block.get("blocks", []), section_heading))

    return tables


def collect_normalized_tables(intro_blocks: list[dict[str, Any]], sections: list[dict[str, Any]]) -> list[dict[str, Any]]:
    tables = collect_tables_from_blocks(intro_blocks, None)
    for section in sections:
        tables.extend(collect_tables_from_blocks(section.get("blocks", []), str(section.get("heading") or "").strip() or None))
    return tables


def serialize_table(node: ET.Element) -> dict[str, Any]:
    rows: list[list[str]] = []
    cell_rows: list[list[dict[str, Any]]] = []
    palette: set[str] = set()
    for row in node.findall(".//tr"):
        cells: list[str] = []
        detailed_cells: list[dict[str, Any]] = []
        for cell in list(row):
            if local_name(cell.tag) in {"th", "td"}:
                cell_text = render_et_cell_text(cell)
                raw_hex, notion_color = extract_et_cell_color(cell)
                cells.append(cell_text)
                detailed_cells.append(build_cell_record(cell_text, local_name(cell.tag), raw_hex, notion_color))
                if notion_color:
                    palette.add(notion_color)
        if detailed_cells:
            rows.append(cells)
            cell_rows.append(detailed_cells)
    return {
        "rows": rows,
        "cell_rows": cell_rows,
        "has_semantic_color": bool(palette),
        "palette": sorted(palette),
    }


def walk_links(node: ET.Element) -> list[dict[str, str]]:
    links: list[dict[str, str]] = []
    for link in node.iter():
        name = local_name(link.tag)
        if name == "a":
            href = sanitize_extracted_url((link.get("href") or "").strip())
            text = text_content(link)
            if href:
                links.append({"text": text or href, "href": href, "kind": "anchor"})
        if name == "url":
            value = sanitize_extracted_url((link.get(f"{{{XML_NAMESPACES['ri']}}}value") or "").strip())
            if value:
                links.append({"text": value, "href": value, "kind": "ri:url"})
        if name == "page":
            page_title = (link.get(f"{{{XML_NAMESPACES['ri']}}}content-title") or "").strip()
            page_id = (link.get(f"{{{XML_NAMESPACES['ri']}}}content-id") or "").strip()
            if page_title or page_id:
                links.append(
                    {
                        "text": page_title or page_id,
                        "href": page_id,
                        "kind": "ri:page",
                    }
                )
    return links


def walk_attachment_refs(node: ET.Element) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    attachments: list[dict[str, str]] = []
    images: list[dict[str, str]] = []
    for child in node.iter():
        name = local_name(child.tag)
        if name == "attachment":
            filename = (child.get(f"{{{XML_NAMESPACES['ri']}}}filename") or "").strip()
            container = (child.get(f"{{{XML_NAMESPACES['ri']}}}content-title") or "").strip()
            record = {
                "filename": filename,
                "container": container,
            }
            attachments.append(record)
        if name == "image":
            image_record: dict[str, str] = {}
            for nested in child.iter():
                if local_name(nested.tag) == "attachment":
                    image_record["filename"] = (
                        nested.get(f"{{{XML_NAMESPACES['ri']}}}filename") or ""
                    ).strip()
                if local_name(nested.tag) == "url":
                    image_record["url"] = (nested.get(f"{{{XML_NAMESPACES['ri']}}}value") or "").strip()
            if image_record:
                images.append(image_record)
    return attachments, images


def make_block(node: ET.Element) -> dict[str, Any] | None:
    name = local_name(node.tag)
    if name in HEADING_LEVELS:
        return {
            "type": "heading",
            "level": HEADING_LEVELS[name],
            "text": text_content(node),
        }
    if name == "p":
        text = text_content(node)
        if text:
            return {"type": "paragraph", "text": text}
        return None
    if name in LIST_TAGS:
        items = serialize_list(node)
        if items:
            return {"type": "list", "ordered": name == "ol", "items": items}
        return None
    if name == "table":
        table = serialize_table(node)
        if table["rows"]:
            return {"type": "table", **table}
        return None
    if name == "structured-macro":
        macro_name = node.get(f"{{{XML_NAMESPACES['ac']}}}name") or ""
        text = text_content(node)
        if macro_name or text:
            return {
                "type": "macro",
                "name": macro_name,
                "text": text,
            }
        return None
    if name == "image":
        return {"type": "image", "text": text_content(node)}
    return None


def requires_bs4_storage_parse(storage_value: str) -> bool:
    interesting_macros = (
        "<ac:layout",
        "<ac:layout-section",
        "<ac:layout-cell",
        'ac:name="ui-tab"',
        "ac:name='ui-tab'",
        'ac:name="ui-tabs"',
        "ac:name='ui-tabs'",
        'ac:name="expand"',
        "ac:name='expand'",
    )
    return any(token in storage_value for token in interesting_macros)


def parse_storage_body(storage_value: str) -> dict[str, Any]:
    storage_value = html.unescape(storage_value)
    if BeautifulSoup is not None and requires_bs4_storage_parse(storage_value):
        return parse_storage_body_bs4(storage_value)
    wrapped = (
        '<root xmlns:ac="http://atlassian.com/content" '
        'xmlns:ri="http://atlassian.com/resource/identifier">'
        f"{storage_value}"
        "</root>"
    )
    try:
        root = ET.fromstring(wrapped)
    except ET.ParseError:
        if BeautifulSoup is None:
            raise
        return parse_storage_body_bs4(storage_value)
    sections: list[dict[str, Any]] = []
    intro_blocks: list[dict[str, Any]] = []
    current_section: dict[str, Any] | None = None

    for child in list(root):
        block = make_block(child)
        if not block:
            continue
        if block["type"] == "heading":
            current_section = {
                "heading": block["text"],
                "level": block["level"],
                "blocks": [],
            }
            sections.append(current_section)
            continue
        if current_section is None:
            intro_blocks.append(block)
        else:
            current_section["blocks"].append(block)

    links = walk_links(root)
    attachment_refs, image_candidates = walk_attachment_refs(root)

    summary_chunks: list[str] = []
    for block in intro_blocks:
        if block["type"] == "paragraph":
            summary_chunks.append(block["text"])
        if len(summary_chunks) == 3:
            break

    return {
        "summary": " ".join(summary_chunks).strip(),
        "sections": sections,
        "tables": collect_normalized_tables(intro_blocks, sections),
        "links": links,
        "attachment_refs": attachment_refs,
        "image_candidates": image_candidates,
    }


def bs4_name(tag: Tag) -> str:
    return (getattr(tag, "name", "") or "").lower()


def bs4_text(tag: Tag) -> str:
    return collapse_whitespace(tag.get_text(" ", strip=True))


def bs4_direct_tags(tag: Tag) -> list[Tag]:
    return [child for child in getattr(tag, "children", []) if isinstance(child, Tag)]


def bs4_macro_name(tag: Tag) -> str:
    return str(tag.attrs.get("ac:name") or tag.attrs.get("name") or "").strip().lower()


def bs4_macro_body(tag: Tag) -> Tag | None:
    for child in bs4_direct_tags(tag):
        if bs4_name(child).endswith("rich-text-body"):
            return child
    return None


def bs4_macro_parameter(tag: Tag, key: str) -> str:
    for child in bs4_direct_tags(tag):
        if not bs4_name(child).endswith("parameter"):
            continue
        name = str(child.attrs.get("ac:name") or child.attrs.get("name") or "").strip()
        if name == key:
            return bs4_text(child)
    return ""


def bs4_inline_text_without_macros(tag: Tag) -> str:
    parts: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, NavigableString):
            parts.append(str(node))
            return
        if not isinstance(node, Tag):
            return
        name = bs4_name(node)
        if name.endswith("structured-macro") or name.endswith("image"):
            return
        if name == "br":
            parts.append(" ")
            return
        for child in getattr(node, "children", []):
            walk(child)

    for child in getattr(tag, "children", []):
        walk(child)
    return collapse_whitespace(html.unescape(" ".join(parts)))


def extract_bs4_cell_color(tag: Tag) -> tuple[str | None, str | None]:
    raw_hex = str(tag.attrs.get("data-highlight-colour") or "").strip()
    if not raw_hex:
        class_values = tag.attrs.get("class") or []
        if isinstance(class_values, str):
            class_name = class_values
        else:
            class_name = " ".join(str(value) for value in class_values)
        match = HIGHLIGHT_CLASS_RE.search(class_name)
        if match:
            raw_hex = match.group(1)
    if not raw_hex:
        return None, None
    return raw_hex, notion_bg_from_hex(raw_hex)


def render_bs4_cell_text(tag: Tag) -> str:
    list_items = [bs4_text(item) for item in tag.find_all("li") if bs4_text(item)]
    if list_items:
        return "<br>".join(f"• {item}" for item in list_items)
    text = bs4_inline_text_without_macros(tag)
    if tag.find(["strong", "b"]):
        return f"**{text}**" if text else text
    return text


def is_ui_tab_macro(tag: Tag) -> bool:
    if not bs4_name(tag).endswith("structured-macro"):
        return False
    return bs4_macro_name(tag) == "ui-tab"


def bs4_block(tag: Tag) -> dict[str, Any] | None:
    name = bs4_name(tag)
    if name in HEADING_LEVELS:
        text = bs4_text(tag)
        if text:
            return {"type": "heading", "level": HEADING_LEVELS[name], "text": text}
        return None
    if name == "p":
        text = bs4_text(tag)
        if text:
            return {"type": "paragraph", "text": text}
        return None
    if name in LIST_TAGS:
        items = [bs4_text(item) for item in tag.find_all("li", recursive=False) if bs4_text(item)]
        if items:
            return {"type": "list", "ordered": name == "ol", "items": items}
        return None
    if name == "table":
        rows: list[list[str]] = []
        cell_rows: list[list[dict[str, Any]]] = []
        palette: set[str] = set()
        for row in tag.find_all("tr"):
            cells: list[str] = []
            detailed_cells: list[dict[str, Any]] = []
            for cell in row.find_all(["th", "td"], recursive=False):
                cell_text = render_bs4_cell_text(cell)
                raw_hex, notion_color = extract_bs4_cell_color(cell)
                cell_record = build_cell_record(cell_text, bs4_name(cell), raw_hex, notion_color)
                cell_blocks = table_cell_blocks(cell)
                if cell_blocks:
                    cell_record["blocks"] = cell_blocks
                cells.append(cell_text)
                detailed_cells.append(cell_record)
                if notion_color:
                    palette.add(notion_color)
            if detailed_cells:
                rows.append(cells)
                cell_rows.append(detailed_cells)
        if rows:
            return {
                "type": "table",
                "rows": rows,
                "cell_rows": cell_rows,
                "has_semantic_color": bool(palette),
                "palette": sorted(palette),
            }
        return None
    if name.endswith("structured-macro"):
        macro_name = tag.attrs.get("ac:name") or tag.attrs.get("name") or ""
        if str(macro_name).strip().lower() == "ui-tab":
            return None
        text = bs4_text(tag)
        if macro_name or text:
            return {"type": "macro", "name": str(macro_name), "text": text}
        return None
    if name.endswith("image"):
        return {"type": "image", "text": bs4_text(tag)}
    return None


def table_cell_blocks(tag: Tag) -> list[dict[str, Any]]:
    blocks = bs4_blocks_from_container(tag)
    return [block for block in blocks if not (block.get("type") == "paragraph" and not str(block.get("text") or "").strip())]


def build_diagram_block(tag: Tag) -> dict[str, Any]:
    diagram_name = bs4_macro_parameter(tag, "diagramName")
    width = bs4_macro_parameter(tag, "width")
    diagram_width = bs4_macro_parameter(tag, "diagramWidth")
    revision = bs4_macro_parameter(tag, "revision")
    text = diagram_name or bs4_inline_text_without_macros(tag) or bs4_text(tag)
    rendered_filenames: list[str] = []
    if diagram_name:
        rendered_filenames.extend([f"{diagram_name}.png", f"{diagram_name}.svg"])
    return {
        "type": "diagram",
        "macro": "drawio",
        "text": text,
        "diagram_name": diagram_name,
        "width": width,
        "diagram_width": diagram_width,
        "revision": revision,
        "rendered_filenames": rendered_filenames,
    }


def build_tabs_block(tag: Tag) -> dict[str, Any]:
    tabs: list[dict[str, Any]] = []
    body = bs4_macro_body(tag)
    if body:
        for child in bs4_direct_tags(body):
            if bs4_name(child).endswith("structured-macro") and bs4_macro_name(child) == "ui-tab":
                tabs.append(
                    {
                        "title": bs4_macro_parameter(child, "title") or "Tab",
                        "blocks": bs4_blocks_from_container(bs4_macro_body(child) or child),
                    }
                )
    return {"type": "tabs", "tabs": tabs}


def build_toggle_block(tag: Tag) -> dict[str, Any]:
    title = bs4_macro_parameter(tag, "title") or "상세 보기"
    body = bs4_macro_body(tag)
    return {
        "type": "toggle",
        "title": title,
        "blocks": bs4_blocks_from_container(body or tag),
    }


def macro_to_block(tag: Tag) -> dict[str, Any] | None:
    macro_name = bs4_macro_name(tag)
    if macro_name == "drawio":
        return build_diagram_block(tag)
    if macro_name == "ui-tabs":
        return build_tabs_block(tag)
    if macro_name == "expand":
        return build_toggle_block(tag)
    if macro_name == "ui-tab":
        return None
    text = bs4_text(tag)
    if macro_name or text:
        return {"type": "macro", "name": str(macro_name), "text": text}
    return None


def generic_macro_blocks(tag: Tag) -> list[dict[str, Any]]:
    body = bs4_macro_body(tag)
    if body:
        nested_blocks = bs4_blocks_from_container(body)
        if nested_blocks:
            return nested_blocks

    block = macro_to_block(tag)
    return [block] if block else []


def paragraph_blocks(tag: Tag) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    text = bs4_inline_text_without_macros(tag)
    if text:
        blocks.append({"type": "paragraph", "text": text})
    for child in bs4_direct_tags(tag):
        child_name = bs4_name(child)
        if child_name.endswith("structured-macro"):
            macro_name = bs4_macro_name(child)
            if macro_name in {"drawio", "ui-tabs", "expand"}:
                block = macro_to_block(child)
                if block:
                    blocks.append(block)
            else:
                blocks.extend(generic_macro_blocks(child))
        elif child_name.endswith("image"):
            blocks.append({"type": "image", "text": bs4_text(child)})
    return blocks


def bs4_blocks_from_container(root: Tag) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    for child in bs4_direct_tags(root):
        name = bs4_name(child)
        if name in HEADING_LEVELS:
            text = bs4_text(child)
            if text:
                blocks.append({"type": "heading", "level": HEADING_LEVELS[name], "text": text})
            continue
        if name == "p":
            blocks.extend(paragraph_blocks(child))
            continue
        if name in LIST_TAGS:
            items = [bs4_text(item) for item in child.find_all("li", recursive=False) if bs4_text(item)]
            if items:
                blocks.append({"type": "list", "ordered": name == "ol", "items": items})
            continue
        if name == "table":
            table = bs4_block(child)
            if table:
                blocks.append(table)
            continue
        if name.endswith("structured-macro"):
            macro_name = bs4_macro_name(child)
            if macro_name in {"drawio", "ui-tabs", "expand"}:
                block = macro_to_block(child)
                if block:
                    blocks.append(block)
            else:
                blocks.extend(generic_macro_blocks(child))
            continue
        if name.endswith("image"):
            blocks.append({"type": "image", "text": bs4_text(child)})
            continue
        if name in {"div"} or name.endswith(("layout", "layout-section", "layout-cell", "rich-text-body")):
            blocks.extend(bs4_blocks_from_container(child))
    return blocks


def has_block_ancestor(tag: Tag) -> bool:
    for parent in tag.parents:
        if not isinstance(parent, Tag):
            continue
        parent_name = bs4_name(parent)
        if parent_name in {"table", "tr", "th", "td", "li"}:
            return True
        if parent_name in LIST_TAGS and bs4_name(tag) in {"p", "ul", "ol"}:
            return True
        if parent_name.endswith("structured-macro") and not is_ui_tab_macro(parent):
            return True
        if parent_name.endswith("image"):
            return True
    return False


def iter_bs4_blocks(root: Tag) -> list[Tag]:
    blocks: list[Tag] = []
    for tag in root.find_all(True):
        name = bs4_name(tag)
        if name not in {"p", "ul", "ol", "table", "h1", "h2", "h3", "h4", "h5", "h6"} and not name.endswith(
            ("structured-macro", "image")
        ):
            continue
        if has_block_ancestor(tag):
            continue
        blocks.append(tag)
    return blocks


def parse_storage_body_bs4(storage_value: str) -> dict[str, Any]:
    soup = BeautifulSoup(storage_value, "lxml")
    root = soup.body or soup
    sections: list[dict[str, Any]] = []
    intro_blocks: list[dict[str, Any]] = []
    current_section: dict[str, Any] | None = None

    for block in bs4_blocks_from_container(root):
        if not block:
            continue
        if block["type"] == "heading":
            current_section = {
                "heading": block["text"],
                "level": block["level"],
                "blocks": [],
            }
            sections.append(current_section)
            continue
        if current_section is None:
            intro_blocks.append(block)
        else:
            current_section["blocks"].append(block)

    links: list[dict[str, str]] = []
    for tag in root.find_all(True):
        name = bs4_name(tag)
        if name == "a":
            href = sanitize_extracted_url((tag.attrs.get("href") or "").strip())
            text = bs4_text(tag)
            if href:
                links.append({"text": text or href, "href": href, "kind": "anchor"})
        if name.endswith("url"):
            href = sanitize_extracted_url((tag.attrs.get("ri:value") or tag.attrs.get("value") or "").strip())
            if href:
                links.append({"text": href, "href": href, "kind": "ri:url"})
        if name.endswith("page"):
            page_title = (tag.attrs.get("ri:content-title") or tag.attrs.get("content-title") or "").strip()
            page_id = (tag.attrs.get("ri:content-id") or tag.attrs.get("content-id") or "").strip()
            if page_title or page_id:
                links.append({"text": page_title or page_id, "href": page_id, "kind": "ri:page"})

    attachment_refs: list[dict[str, str]] = []
    image_candidates: list[dict[str, str]] = []
    for tag in root.find_all(True):
        name = bs4_name(tag)
        if name.endswith("attachment"):
            attachment_refs.append(
                {
                    "filename": (tag.attrs.get("ri:filename") or tag.attrs.get("filename") or "").strip(),
                    "container": (tag.attrs.get("ri:content-title") or tag.attrs.get("content-title") or "").strip(),
                }
            )
        if name.endswith("image"):
            record: dict[str, str] = {}
            attachment = tag.find(lambda nested: bs4_name(nested).endswith("attachment"))
            url_tag = tag.find(lambda nested: bs4_name(nested).endswith("url"))
            if attachment:
                record["filename"] = (
                    attachment.attrs.get("ri:filename") or attachment.attrs.get("filename") or ""
                ).strip()
            if url_tag:
                record["url"] = (url_tag.attrs.get("ri:value") or url_tag.attrs.get("value") or "").strip()
            if record:
                image_candidates.append(record)

    summary_chunks: list[str] = []
    for block in intro_blocks:
        if block["type"] == "paragraph":
            summary_chunks.append(block["text"])
        if len(summary_chunks) == 3:
            break

    return {
        "summary": " ".join(summary_chunks).strip(),
        "sections": sections,
        "tables": collect_normalized_tables(intro_blocks, sections),
        "links": links,
        "attachment_refs": attachment_refs,
        "image_candidates": image_candidates,
    }


def load_input(path: str) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def select_body_value(page: dict[str, Any]) -> tuple[str, str]:
    body = page.get("body") or {}
    for key in ("storage", "styled_view", "export_view", "view"):
        value = (((body.get(key) or {}).get("value")) or "").strip()
        if value:
            return key, value
    return "", ""


def basename_for_label(label: str) -> str:
    if not label:
        return ""
    cleaned = label.split("?", 1)[0].rsplit("/", 1)[-1]
    return cleaned.strip()


def diagram_group_key(label: str) -> str:
    filename = basename_for_label(label).lower()
    for suffix in (".drawio.png", ".drawio.svg", ".drawio.xml", ".drawio", ".dio", ".png", ".jpg", ".jpeg", ".svg", ".webp"):
        if filename.endswith(suffix):
            return filename[: -len(suffix)] or filename
    if filename:
        return Path(filename).stem
    return "unnamed-diagram"


def diagram_label_kind(label: str) -> str:
    filename = basename_for_label(label).lower()
    if any(filename.endswith(suffix) for suffix in RAW_DIAGRAM_SUFFIXES):
        return "raw"
    if filename.endswith((".drawio.png", ".drawio.svg")):
        return "rendered"
    if "drawio" in filename and any(filename.endswith(suffix) for suffix in (".png", ".jpg", ".jpeg", ".svg", ".webp")):
        return "rendered"
    return "other"


def derive_diagram_assets(attachments: list[dict[str, Any]], image_candidates: list[dict[str, str]]) -> list[dict[str, Any]]:
    groups: dict[str, dict[str, Any]] = {}

    for attachment in attachments:
        filename = basename_for_label(str(attachment.get("title") or attachment.get("filename") or ""))
        if not filename:
            continue
        kind = diagram_label_kind(filename)
        if kind == "other" and "drawio" not in filename.lower():
            continue
        key = diagram_group_key(filename)
        record = groups.setdefault(
            key,
            {
                "group_id": key,
                "primary_label": filename,
                "asset_type": "drawio" if "drawio" in filename.lower() else "attachment",
                "raw_files": [],
                "rendered_files": [],
                "raw_available": False,
                "rendered_available": False,
                "future_edit_risk": "high",
                "handling": "image_only",
            },
        )
        if kind == "raw":
            record["raw_files"].append(filename)
            record["raw_available"] = True
            record["asset_type"] = "drawio"
        else:
            record["rendered_files"].append(filename)
            record["rendered_available"] = True

    for candidate in image_candidates:
        label = basename_for_label(candidate.get("filename") or candidate.get("url") or "")
        if not label:
            continue
        key = diagram_group_key(label)
        record = groups.setdefault(
            key,
            {
                "group_id": key,
                "primary_label": label,
                "asset_type": "drawio" if "drawio" in label.lower() else "image_diagram",
                "raw_files": [],
                "rendered_files": [],
                "raw_available": False,
                "rendered_available": False,
                "future_edit_risk": "high",
                "handling": "image_only",
            },
        )
        if label not in record["rendered_files"]:
            record["rendered_files"].append(label)
        record["rendered_available"] = True

    diagram_assets = []
    for record in groups.values():
        if record["raw_available"]:
            record["handling"] = "preserve_image_and_archive_raw"
            record["future_edit_risk"] = "low"
        diagram_assets.append(record)

    return sorted(diagram_assets, key=lambda item: item["primary_label"].lower())


def write_output(payload: dict[str, Any], output: str | None) -> None:
    rendered = json.dumps(payload, ensure_ascii=False, indent=2)
    if output:
        with open(output, "w", encoding="utf-8") as handle:
            handle.write(rendered)
            handle.write("\n")
        return
    sys.stdout.write(rendered)
    sys.stdout.write("\n")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, help="Path to fetch_confluence_tree.py page-mode JSON output.")
    parser.add_argument("--output", help="Optional output JSON path.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    payload = load_input(args.input)
    page = payload.get("page") or {}
    body_representation, body = select_body_value(page)
    if not body:
        raise SystemExit("Input JSON does not contain any usable page body value (storage/styled_view/export_view/view).")

    normalized = parse_storage_body(body)
    normalized["title"] = page.get("title")
    normalized["body_representation"] = body_representation or "unknown"
    normalized["source_page_id"] = page.get("id")
    normalized["base_url"] = payload.get("base_url")
    normalized["source_page_url"] = (
        f"{str(payload.get('base_url') or '').rstrip('/')}{str((page.get('_links') or {}).get('webui') or '')}"
    )
    normalized["children"] = payload.get("children", [])
    normalized["attachments"] = payload.get("attachments", [])
    normalized["diagram_assets"] = derive_diagram_assets(normalized["attachments"], normalized["image_candidates"])
    write_output(normalized, args.output)


if __name__ == "__main__":
    main()
