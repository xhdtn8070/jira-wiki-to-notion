#!/usr/bin/env python3
"""Download editable draw.io diagram sources from Confluence attachment metadata."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import ssl
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from normalize_confluence_page import diagram_label_kind


def require_pat() -> str:
    token = os.getenv("JIRA_PAT")
    if not token:
        raise SystemExit("JIRA_PAT is required in the environment.")
    return token


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def attachment_filename(attachment: dict[str, Any]) -> str:
    return str(attachment.get("title") or "").strip()


def is_raw_diagram_attachment(attachment: dict[str, Any]) -> bool:
    filename = attachment_filename(attachment)
    if not filename:
        return False
    return diagram_label_kind(filename) == "raw"


def attachment_download_url(base_url: str, attachment: dict[str, Any]) -> str:
    download_path = ((attachment.get("_links") or {}).get("download") or "").strip()
    if not download_path:
        raise SystemExit(f"Attachment {attachment.get('id')} has no _links.download entry.")
    return urllib.parse.urljoin(base_url.rstrip("/") + "/", download_path.lstrip("/"))


def unique_output_path(output_dir: Path, filename: str, attachment_id: str) -> Path:
    target = output_dir / filename
    if not target.exists():
        return target
    return output_dir / f"{attachment_id}__{filename}"


def download_file(url: str, token: str, destination: Path, insecure: bool) -> None:
    request = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "*/*",
        },
    )
    context = ssl._create_unverified_context() if insecure else None
    try:
        with urllib.request.urlopen(request, context=context) as response, destination.open("wb") as handle:
            shutil.copyfileobj(response, handle)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise SystemExit(f"HTTP {exc.code} while downloading {url}: {body[:500]}") from exc
    except urllib.error.URLError as exc:
        raise SystemExit(f"Download failed for {url}: {exc}") from exc


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-page-json", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--report", help="Optional JSON report path. Defaults to <output-dir>/diagram-download-report.json")
    parser.add_argument("--insecure", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    token = require_pat()
    source_page = load_json(Path(args.source_page_json))
    base_url = str(source_page.get("base_url") or "").strip()
    if not base_url:
        raise SystemExit("source-page.json is missing base_url.")

    output_dir = Path(args.output_dir).expanduser()
    output_dir.mkdir(parents=True, exist_ok=True)
    report_path = Path(args.report).expanduser() if args.report else output_dir / "diagram-download-report.json"

    results: list[dict[str, Any]] = []
    for attachment in source_page.get("attachments", []):
        if not is_raw_diagram_attachment(attachment):
            continue
        filename = attachment_filename(attachment)
        attachment_id = str(attachment.get("id") or "unknown")
        download_url = attachment_download_url(base_url, attachment)
        destination = unique_output_path(output_dir, filename, attachment_id)
        status = "downloaded"
        if destination.exists():
            status = "already_present"
        else:
            download_file(download_url, token, destination, args.insecure)
        results.append(
            {
                "attachment_id": attachment_id,
                "filename": filename,
                "stored_path": str(destination),
                "status": status,
                "version": ((attachment.get("version") or {}).get("number")),
                "download_url": download_url,
                "media_type": ((attachment.get("metadata") or {}).get("mediaType")),
                "file_size": ((attachment.get("extensions") or {}).get("fileSize")),
            }
        )

    payload = {
        "source_page_id": ((source_page.get("page") or {}).get("id")),
        "source_page_title": ((source_page.get("page") or {}).get("title")),
        "output_dir": str(output_dir),
        "downloads": results,
    }
    write_json(report_path, payload)
    sys.stdout.write(str(report_path) + "\n")


if __name__ == "__main__":
    main()
