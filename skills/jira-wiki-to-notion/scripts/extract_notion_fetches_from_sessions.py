#!/usr/bin/env python3
"""Extract latest Notion fetch outputs from Codex session logs into page dump files."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any


NOTION_ID_RE = re.compile(r"([0-9a-f]{32})", re.IGNORECASE)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--manifest",
        required=True,
        help="Validation manifest JSON containing target_notion_url entries.",
    )
    parser.add_argument(
        "--output-dir",
        required=True,
        help="Directory to write <notion-page-id>.md dump files into.",
    )
    parser.add_argument(
        "--sessions-root",
        default=str(Path.home() / ".codex" / "sessions"),
        help="Root directory that contains Codex session jsonl files.",
    )
    return parser.parse_args()


def notion_page_id(url: str) -> str:
    match = NOTION_ID_RE.search(url.replace("-", ""))
    if not match:
        raise SystemExit(f"Could not derive a Notion page ID from URL: {url}")
    return match.group(1).lower()


def load_manifest(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise SystemExit("Manifest must be a JSON array.")
    return data


def iter_session_files(root: Path) -> list[Path]:
    return sorted(root.rglob("*.jsonl"), key=lambda path: path.stat().st_mtime)


def decode_fetch_output(output_text: str) -> tuple[str, str] | None:
    try:
        outer = json.loads(output_text)
        if not isinstance(outer, list) or not outer:
            return None
        first = outer[0]
        if not isinstance(first, dict):
            return None
        inner_text = first.get("text")
        if not isinstance(inner_text, str):
            return None
        payload = json.loads(inner_text)
        url = payload.get("url")
        text = payload.get("text")
        if isinstance(url, str) and isinstance(text, str):
            return url, text
    except Exception:
        return None
    return None


def collect_latest_fetches(sessions_root: Path) -> dict[str, str]:
    latest_by_url: dict[str, str] = {}
    for session_file in iter_session_files(sessions_root):
        with session_file.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                payload = event.get("payload") or {}
                if payload.get("type") != "function_call_output":
                    continue
                if not isinstance(payload.get("output"), str):
                    continue
                decoded = decode_fetch_output(payload["output"])
                if not decoded:
                    continue
                url, text = decoded
                latest_by_url[url] = text
    return latest_by_url


def main() -> None:
    args = parse_args()
    manifest = load_manifest(Path(args.manifest).expanduser())
    output_dir = Path(args.output_dir).expanduser()
    sessions_root = Path(args.sessions_root).expanduser()
    output_dir.mkdir(parents=True, exist_ok=True)

    latest_by_url = collect_latest_fetches(sessions_root)

    missing_urls: list[str] = []
    written = 0
    for entry in manifest:
        target_url = str(entry.get("target_notion_url") or "").strip()
        if not target_url:
            continue
        text = latest_by_url.get(target_url)
        if text is None:
            missing_urls.append(target_url)
            continue
        page_id = notion_page_id(target_url)
        (output_dir / f"{page_id}.md").write_text(text.rstrip() + "\n", encoding="utf-8")
        written += 1

    if missing_urls:
        raise SystemExit(
            f"Wrote {written} dump files, but {len(missing_urls)} pages were missing fetch outputs. "
            f"Fetch them first and retry. First missing URL: {missing_urls[0]}"
        )

    print(f"Wrote {written} dump files to {output_dir}")


if __name__ == "__main__":
    main()
