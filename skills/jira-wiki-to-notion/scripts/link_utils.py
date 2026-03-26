#!/usr/bin/env python3
"""Helpers for preserving and comparing links in Notion-safe form."""

from __future__ import annotations

import html
import re
import urllib.parse


RAW_URL_RE = re.compile(r"(?<![\w@])(https?://[^\s<>\"']+)")
SHORTCODE_SEGMENT_RE = re.compile(r"/:([a-z0-9_+-]+):/", re.IGNORECASE)
BROKEN_X_SEGMENT_RE = re.compile(r"/(?:%E2%9D%8C|❌)/", re.IGNORECASE)
TRAILING_URL_PUNCTUATION = ".,;:!?)]}>"


def is_plausible_url(url: str) -> bool:
    value = html.unescape(url.strip())
    if not value.lower().startswith(("http://", "https://")):
        return bool(value)
    try:
        parsed = urllib.parse.urlsplit(value)
    except ValueError:
        return False
    if not parsed.scheme or not parsed.netloc:
        return False
    host = (parsed.hostname or "").strip()
    if not host:
        return False
    for label in host.split("."):
        if not label or label.startswith("-") or label.endswith("-"):
            return False
    return True


def sanitize_extracted_url(url: str) -> str:
    value = html.unescape(url.strip())
    if "](" in value:
        value = value.split("](", 1)[0]
    while value and value[-1] in TRAILING_URL_PUNCTUATION:
        value = value[:-1]
    if value.lower().startswith(("http://", "https://")) and not is_plausible_url(value):
        return ""
    return value.strip()


def notion_safe_url(url: str) -> str:
    """Encode emoji-shortcode path segments that Notion rewrites incorrectly."""
    value = url.strip()
    # Repair already-corrupted SharePoint-style x-segments before applying safe encoding.
    value = BROKEN_X_SEGMENT_RE.sub("/%3Ax%3A/", value)
    return SHORTCODE_SEGMENT_RE.sub(lambda match: f"/%3A{match.group(1)}%3A/", value)


def has_corrupted_shortcode_segment(url: str) -> bool:
    value = sanitize_extracted_url(url)
    if not value:
        return False
    return bool(BROKEN_X_SEGMENT_RE.search(value))


def canonicalize_url(url: str) -> str:
    value = sanitize_extracted_url(url)
    if not value:
        return ""
    try:
        parsed = urllib.parse.urlsplit(value)
    except ValueError:
        fallback = value.replace("[", "").replace("]", "")
        try:
            parsed = urllib.parse.urlsplit(fallback)
        except ValueError:
            return fallback.rstrip("/")
    if not parsed.scheme or not parsed.netloc:
        return value.rstrip("/")
    path = urllib.parse.unquote(parsed.path)
    query = urllib.parse.unquote(parsed.query)
    fragment = urllib.parse.unquote(parsed.fragment)
    return urllib.parse.urlunsplit(
        (
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            path.rstrip("/") or path,
            query,
            fragment,
        )
    )


def urls_equivalent(expected: str, actual: str) -> bool:
    return canonicalize_url(expected) == canonicalize_url(actual)


def extract_markdown_link_hrefs(text: str) -> list[tuple[int, int, str]]:
    matches: list[tuple[int, int, str]] = []
    cursor = 0
    while cursor < len(text):
        label_start = text.find("[", cursor)
        if label_start == -1:
            break
        url_start_marker = text.find("](", label_start)
        if url_start_marker == -1:
            break
        url_start = url_start_marker + 2
        depth = 1
        cursor = url_start
        while cursor < len(text):
            char = text[cursor]
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0:
                    matches.append((label_start, cursor + 1, text[url_start:cursor]))
                    cursor += 1
                    break
            cursor += 1
        else:
            break
    return matches


def extract_document_links(text: str) -> set[str]:
    markdown_links = extract_markdown_link_hrefs(text)
    links = {sanitized for _, _, href in markdown_links if (sanitized := sanitize_extracted_url(href))}

    scrubbed_parts: list[str] = []
    last_index = 0
    for start, end, _ in markdown_links:
        scrubbed_parts.append(text[last_index:start])
        scrubbed_parts.append(" " * max(end - start, 1))
        last_index = end
    scrubbed_parts.append(text[last_index:])
    scrubbed = "".join(scrubbed_parts)

    links.update(
        sanitized
        for match in RAW_URL_RE.finditer(scrubbed)
        if (sanitized := sanitize_extracted_url(match.group(1)))
    )
    return links
