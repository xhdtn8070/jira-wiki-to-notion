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

try:
    from bs4 import BeautifulSoup
    from bs4.element import Tag
except Exception:  # pragma: no cover - optional dependency
    BeautifulSoup = None
    Tag = Any


XML_NAMESPACES = {
    "ac": "http://atlassian.com/content",
    "ri": "http://atlassian.com/resource/identifier",
}
HEADING_LEVELS = {f"h{level}": level for level in range(1, 7)}
LIST_TAGS = {"ul", "ol"}
RAW_DIAGRAM_SUFFIXES = (".drawio", ".dio", ".drawio.xml")
RENDERED_SUFFIXES = (".drawio.png", ".drawio.svg", ".png", ".jpg", ".jpeg", ".svg", ".webp")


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


def serialize_table(node: ET.Element) -> list[list[str]]:
    rows: list[list[str]] = []
    for row in node.findall(".//tr"):
        cells: list[str] = []
        for cell in list(row):
            if local_name(cell.tag) in {"th", "td"}:
                cells.append(text_content(cell))
        if cells:
            rows.append(cells)
    return rows


def walk_links(node: ET.Element) -> list[dict[str, str]]:
    links: list[dict[str, str]] = []
    for link in node.iter():
        name = local_name(link.tag)
        if name == "a":
            href = (link.get("href") or "").strip()
            text = text_content(link)
            if href:
                links.append({"text": text or href, "href": href, "kind": "anchor"})
        if name == "url":
            value = (link.get(f"{{{XML_NAMESPACES['ri']}}}value") or "").strip()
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
        rows = serialize_table(node)
        if rows:
            return {"type": "table", "rows": rows}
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


def parse_storage_body(storage_value: str) -> dict[str, Any]:
    storage_value = html.unescape(storage_value)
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
    tables: list[dict[str, Any]] = []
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
        if block["type"] == "table":
            tables.append(
                {
                    "section": (current_section or {}).get("heading"),
                    "rows": block["rows"],
                }
            )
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
        "tables": tables,
        "links": links,
        "attachment_refs": attachment_refs,
        "image_candidates": image_candidates,
    }


def bs4_name(tag: Tag) -> str:
    return (getattr(tag, "name", "") or "").lower()


def bs4_text(tag: Tag) -> str:
    return collapse_whitespace(tag.get_text(" ", strip=True))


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
        for row in tag.find_all("tr"):
            cells = [bs4_text(cell) for cell in row.find_all(["th", "td"], recursive=False)]
            if cells:
                rows.append(cells)
        if rows:
            return {"type": "table", "rows": rows}
        return None
    if name.endswith("structured-macro"):
        macro_name = tag.attrs.get("ac:name") or tag.attrs.get("name") or ""
        text = bs4_text(tag)
        if macro_name or text:
            return {"type": "macro", "name": str(macro_name), "text": text}
        return None
    if name.endswith("image"):
        return {"type": "image", "text": bs4_text(tag)}
    return None


def has_block_ancestor(tag: Tag) -> bool:
    for parent in tag.parents:
        if not isinstance(parent, Tag):
            continue
        parent_name = bs4_name(parent)
        if parent_name in {"table", "tr", "th", "td", "li"}:
            return True
        if parent_name in LIST_TAGS and bs4_name(tag) in {"p", "ul", "ol"}:
            return True
        if parent_name.endswith("structured-macro") or parent_name.endswith("image"):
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
    tables: list[dict[str, Any]] = []
    current_section: dict[str, Any] | None = None

    for child in iter_bs4_blocks(root):
        block = bs4_block(child)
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
        if block["type"] == "table":
            tables.append(
                {
                    "section": (current_section or {}).get("heading"),
                    "rows": block["rows"],
                }
            )
        if current_section is None:
            intro_blocks.append(block)
        else:
            current_section["blocks"].append(block)

    links: list[dict[str, str]] = []
    for tag in root.find_all(True):
        name = bs4_name(tag)
        if name == "a":
            href = (tag.attrs.get("href") or "").strip()
            text = bs4_text(tag)
            if href:
                links.append({"text": text or href, "href": href, "kind": "anchor"})
        if name.endswith("url"):
            href = (tag.attrs.get("ri:value") or tag.attrs.get("value") or "").strip()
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
        "tables": tables,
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
