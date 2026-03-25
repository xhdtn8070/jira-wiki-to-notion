#!/usr/bin/env python3
"""Fetch Confluence tree metadata or a single page with storage content."""

from __future__ import annotations

import argparse
import json
import os
import re
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


DEFAULT_BASE_URL = ""
PAGE_ID_PATTERNS = (
    re.compile(r"[?&]pageId=(\d+)"),
    re.compile(r"/pages/(\d+)(?:/|$)"),
    re.compile(r"/content/(\d+)(?:/|$)"),
)


def require_pat() -> str:
    token = os.getenv("JIRA_PAT")
    if not token:
        raise SystemExit("JIRA_PAT is required in the environment.")
    return token


def build_url(base_url: str, path: str, **params: Any) -> str:
    query = urllib.parse.urlencode({key: value for key, value in params.items() if value is not None})
    if query:
        return f"{base_url.rstrip('/')}{path}?{query}"
    return f"{base_url.rstrip('/')}{path}"


def extract_page_id(value: str) -> str:
    candidate = value.strip()
    if not candidate:
        raise SystemExit("Page identifier must not be empty.")
    if candidate.isdigit():
        return candidate

    parsed = urllib.parse.urlparse(candidate)
    if parsed.scheme and parsed.netloc:
        page_id = urllib.parse.parse_qs(parsed.query).get("pageId", [None])[0]
        if page_id and page_id.isdigit():
            return page_id
        for pattern in PAGE_ID_PATTERNS:
            match = pattern.search(candidate)
            if match:
                return match.group(1)
    raise SystemExit(f"Unable to extract Confluence pageId from: {value}")


def base_url_from_page_url(value: str) -> str:
    parsed = urllib.parse.urlparse(value)
    if not parsed.scheme or not parsed.netloc:
        raise SystemExit(f"Expected an absolute Confluence page URL, got: {value}")
    return f"{parsed.scheme}://{parsed.netloc}"


def require_base_url(value: str | None) -> str:
    if not value:
        raise SystemExit("--base-url is required when a full Confluence page URL is not provided.")
    return value


def get_json(
    base_url: str,
    token: str,
    path: str,
    insecure: bool = False,
    **params: Any,
) -> dict[str, Any]:
    request = urllib.request.Request(
        build_url(base_url, path, **params),
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        },
    )
    context = ssl._create_unverified_context() if insecure else None
    try:
        with urllib.request.urlopen(request, context=context) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise SystemExit(f"HTTP {exc.code} for {path}: {body[:500]}") from exc
    except urllib.error.URLError as exc:
        raise SystemExit(f"Request failed for {path}: {exc}") from exc


def paginate(base_url: str, token: str, path: str, insecure: bool = False, **params: Any) -> list[dict[str, Any]]:
    start = 0
    limit = params.pop("limit", 100)
    results: list[dict[str, Any]] = []
    while True:
        payload = get_json(base_url, token, path, start=start, limit=limit, insecure=insecure, **params)
        page_results = payload.get("results", [])
        results.extend(page_results)
        size = payload.get("size", len(page_results))
        if size == 0 or len(page_results) < limit:
            return results
        start += limit


def slim_page(page: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": page.get("id"),
        "type": page.get("type"),
        "title": page.get("title"),
        "status": page.get("status"),
        "space": (page.get("space") or {}).get("key"),
        "version": ((page.get("version") or {}).get("number")),
        "ancestors": [
            {
                "id": ancestor.get("id"),
                "title": ancestor.get("title"),
            }
            for ancestor in page.get("ancestors", [])
        ],
        "_links": page.get("_links", {}),
    }


def fetch_tree(base_url: str, token: str, root_page_id: str, insecure: bool = False) -> dict[str, Any]:
    root = get_json(
        base_url,
        token,
        f"/rest/api/content/{root_page_id}",
        insecure=insecure,
        expand="space,version,ancestors",
    )
    queue = [root_page_id]
    descendants: list[dict[str, Any]] = []
    seen: set[str] = {root_page_id}

    while queue:
        parent_id = queue.pop(0)
        children = paginate(
            base_url,
            token,
            f"/rest/api/content/{parent_id}/child/page",
            insecure=insecure,
            expand="space,version,ancestors",
        )
        for child in children:
            child_id = child.get("id")
            if not child_id or child_id in seen:
                continue
            seen.add(child_id)
            descendants.append(child)
            queue.append(child_id)

    return {
        "mode": "tree",
        "base_url": base_url,
        "root": slim_page(root),
        "descendants": [slim_page(page) for page in descendants],
    }


def fetch_page(base_url: str, token: str, page_id: str, insecure: bool = False) -> dict[str, Any]:
    page = get_json(
        base_url,
        token,
        f"/rest/api/content/{page_id}",
        insecure=insecure,
        expand="space,version,ancestors,body.storage,body.view,body.export_view,body.styled_view,children.page",
    )
    attachments = paginate(
        base_url,
        token,
        f"/rest/api/content/{page_id}/child/attachment",
        insecure=insecure,
        expand="version,metadata,extensions",
    )
    children = paginate(
        base_url,
        token,
        f"/rest/api/content/{page_id}/child/page",
        insecure=insecure,
        expand="space,version,ancestors",
    )
    return {
        "mode": "page",
        "base_url": base_url,
        "page": page,
        "children": [slim_page(child) for child in children],
        "attachments": attachments,
    }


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
    parser.add_argument("--base-url", default=os.getenv("JIRA_BASE_URL", DEFAULT_BASE_URL) or None)
    parser.add_argument("--output", help="Optional JSON output path.")
    parser.add_argument(
        "--insecure",
        action="store_true",
        help="Disable TLS certificate verification for internal environments with a private CA.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    tree_parser = subparsers.add_parser("tree", help="Fetch subtree metadata from a root page.")
    tree_group = tree_parser.add_mutually_exclusive_group(required=True)
    tree_group.add_argument("--root-page-id")
    tree_group.add_argument("--root-page-url")

    page_parser = subparsers.add_parser("page", help="Fetch a single page with storage body and attachments.")
    page_group = page_parser.add_mutually_exclusive_group(required=True)
    page_group.add_argument("--page-id")
    page_group.add_argument("--page-url")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    token = require_pat()
    if args.command == "tree":
        root_input = args.root_page_url or args.root_page_id
        base_url = base_url_from_page_url(args.root_page_url) if args.root_page_url else require_base_url(args.base_url)
        payload = fetch_tree(base_url, token, extract_page_id(root_input), insecure=args.insecure)
    else:
        page_input = args.page_url or args.page_id
        base_url = base_url_from_page_url(args.page_url) if args.page_url else require_base_url(args.base_url)
        payload = fetch_page(base_url, token, extract_page_id(page_input), insecure=args.insecure)
    write_output(payload, args.output)


if __name__ == "__main__":
    main()
