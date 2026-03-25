#!/usr/bin/env python3
"""Helpers for preserving and comparing links in Notion-safe form."""

from __future__ import annotations

import html
import re
import urllib.parse


LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
RAW_URL_RE = re.compile(r"(?<![\w@])(https?://[^\s<>\"']+)")
SHORTCODE_SEGMENT_RE = re.compile(r"/:([a-z0-9_+-]+):/", re.IGNORECASE)
BROKEN_X_SEGMENT_RE = re.compile(r"/(?:%E2%9D%8C|❌)/", re.IGNORECASE)
TRAILING_URL_PUNCTUATION = ".,;:!?)]}>"


def sanitize_extracted_url(url: str) -> str:
    value = html.unescape(url.strip())
    if "](" in value:
        value = value.split("](", 1)[0]
    while value and value[-1] in TRAILING_URL_PUNCTUATION:
        value = value[:-1]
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


def extract_document_links(text: str) -> set[str]:
    links = {
        sanitized
        for _, href in LINK_RE.findall(text)
        if (sanitized := sanitize_extracted_url(href))
    }
    scrubbed = LINK_RE.sub(" ", text)
    links.update(
        sanitized
        for match in RAW_URL_RE.finditer(scrubbed)
        if (sanitized := sanitize_extracted_url(match.group(1)))
    )
    return links
