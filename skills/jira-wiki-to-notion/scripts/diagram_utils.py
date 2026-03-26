#!/usr/bin/env python3
"""Shared helpers for diagram source handling."""

from __future__ import annotations

import os
import re
import unicodedata
from pathlib import Path
from typing import Any


DEFAULT_DIAGRAM_SECTION_TITLE = "Editable Diagram Sources"
UPLOADED_STATUS = "uploaded_to_notion"
IMAGE_ONLY_STATUSES = {"image-only", "image_only", "원본 없음"}
FILE_BLOCK_RE = re.compile(r'<file\s+src="([^"]+)"[^>]*>(.*?)</file>', re.IGNORECASE | re.DOTALL)
DETAILS_RE_TEMPLATE = r"<details[^>]*>\s*<summary>\s*{title}\s*</summary>(?P<body>.*?)</details>"
STATUS_LINE_RE = re.compile(
    r"^\s*-\s*(?P<label>.+?)\s*:\s*(?P<status>uploaded_to_notion|image-only|image_only|원본 없음)\s*$",
    re.IGNORECASE,
)


def asset_key(label: str) -> str:
    normalized = unicodedata.normalize("NFC", str(label or ""))
    return re.sub(r"\s+", " ", os.path.basename(normalized).strip()).lower()


def build_status_line(label: str, status: str) -> str:
    return f"- {os.path.basename(label)}: {status}"


def _details_pattern(title: str) -> re.Pattern[str]:
    return re.compile(DETAILS_RE_TEMPLATE.format(title=re.escape(title)), re.IGNORECASE | re.DOTALL)


def extract_diagram_section(text: str, section_title: str = DEFAULT_DIAGRAM_SECTION_TITLE) -> dict[str, Any]:
    match = _details_pattern(section_title).search(text)
    if not match:
        return {
            "present": False,
            "body": "",
            "uploaded_files": [],
            "uploaded_file_keys": set(),
            "status_by_key": {},
            "uploaded_labels": set(),
            "image_only_labels": set(),
        }

    body = match.group("body")
    uploaded_files: list[dict[str, str]] = []
    uploaded_file_keys: set[str] = set()
    for file_match in FILE_BLOCK_RE.finditer(body):
        src = file_match.group(1).strip()
        caption = (file_match.group(2) or "").strip() or Path(src).name
        uploaded_files.append({"src": src, "caption": caption})
        uploaded_file_keys.add(asset_key(caption))

    status_by_key: dict[str, str] = {}
    uploaded_labels: set[str] = set()
    image_only_labels: set[str] = set()
    for line in body.splitlines():
        status_match = STATUS_LINE_RE.match(line.strip())
        if not status_match:
            continue
        label = status_match.group("label").strip()
        status = status_match.group("status").strip().lower()
        key = asset_key(label)
        status_by_key[key] = status
        if status == UPLOADED_STATUS:
            uploaded_labels.add(key)
        if status in IMAGE_ONLY_STATUSES:
            image_only_labels.add(key)

    return {
        "present": True,
        "body": body,
        "uploaded_files": uploaded_files,
        "uploaded_file_keys": uploaded_file_keys,
        "status_by_key": status_by_key,
        "uploaded_labels": uploaded_labels,
        "image_only_labels": image_only_labels,
    }
