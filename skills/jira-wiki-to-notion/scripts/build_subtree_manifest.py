#!/usr/bin/env python3
"""Build a recursive source-target manifest from a Confluence tree and a Notion target index."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from fetch_confluence_tree import extract_page_id


ALLOWED_TARGET_FIELDS = {
    "title",
    "label",
    "target_notion_url",
    "source_page_id",
    "source_jira_url",
    "expected_operation_mode",
    "notes",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-tree-json", required=True, help="Path to fetch_confluence_tree.py tree output.")
    parser.add_argument(
        "--target-index-json",
        required=True,
        help="Path to a JSON array or object with an 'entries' array describing target Notion descendant pages.",
    )
    parser.add_argument("--output", required=True, help="Output manifest JSON path.")
    parser.add_argument(
        "--expected-operation-mode",
        default="repair_existing",
        choices=("repair_existing", "create_from_source"),
        help="Fallback operation mode for emitted manifest entries.",
    )
    parser.add_argument(
        "--scope-mode",
        default="subtree",
        choices=("subtree", "page_only"),
        help="Default is recursive subtree. Use page_only only when the operator explicitly wants the root page alone.",
    )
    parser.add_argument(
        "--allow-partial",
        action="store_true",
        help="Allow output even when some source descendants cannot be matched to a target Notion page.",
    )
    parser.add_argument(
        "--exclude-root",
        action="store_true",
        help="Skip the root page itself and emit only descendants.",
    )
    parser.add_argument("--include-page-ids", nargs="*", default=[], help="Optional allowlist of Confluence page IDs.")
    parser.add_argument("--exclude-page-ids", nargs="*", default=[], help="Optional denylist of Confluence page IDs.")
    parser.add_argument("--include-titles", nargs="*", default=[], help="Optional allowlist of source page titles.")
    parser.add_argument("--exclude-titles", nargs="*", default=[], help="Optional denylist of source page titles.")
    parser.add_argument("--report-json", help="Optional JSON report path describing matches and gaps.")
    parser.add_argument("--report-md", help="Optional Markdown report path describing matches and gaps.")
    return parser.parse_args()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_text(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value.rstrip() + "\n", encoding="utf-8")


def normalize_title(value: str) -> str:
    cleaned = re.sub(r"<[^>]+>", " ", value)
    cleaned = re.sub(r"[\\*_`]+", "", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip().lower()


def build_source_page_url(base_url: str, page_id: str) -> str:
    return f"{base_url.rstrip('/')}/pages/viewpage.action?pageId={page_id}"


def load_source_nodes(path: Path) -> tuple[str, dict[str, Any], list[dict[str, Any]]]:
    payload = load_json(path)
    if payload.get("mode") != "tree":
        raise SystemExit("source-tree-json must come from fetch_confluence_tree.py tree mode.")
    base_url = str(payload.get("base_url") or "").strip()
    root = payload.get("root")
    descendants = payload.get("descendants", [])
    if not base_url or not isinstance(root, dict) or not isinstance(descendants, list):
        raise SystemExit("source-tree-json is missing base_url, root, or descendants.")
    return base_url, root, descendants


def load_target_entries(path: Path) -> list[dict[str, Any]]:
    payload = load_json(path)
    entries = payload.get("entries") if isinstance(payload, dict) else payload
    if not isinstance(entries, list):
        raise SystemExit("target-index-json must be a JSON array or an object with an 'entries' array.")

    validated: list[dict[str, Any]] = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise SystemExit(f"Target index entry {index} must be an object.")
        unknown_keys = sorted(set(entry) - ALLOWED_TARGET_FIELDS)
        if unknown_keys:
            raise SystemExit(f"Target index entry {index} has unsupported keys: {', '.join(unknown_keys)}")
        if not entry.get("target_notion_url"):
            raise SystemExit(f"Target index entry {index} requires target_notion_url.")
        if not any(entry.get(key) for key in ("title", "label", "source_page_id", "source_jira_url")):
            raise SystemExit(
                f"Target index entry {index} requires at least one of title, label, source_page_id, or source_jira_url."
            )
        validated.append(entry)
    return validated


def filter_source_nodes(
    nodes: list[dict[str, Any]],
    *,
    include_page_ids: set[str],
    exclude_page_ids: set[str],
    include_titles: set[str],
    exclude_titles: set[str],
) -> list[dict[str, Any]]:
    filtered: list[dict[str, Any]] = []
    for node in nodes:
        page_id = str(node.get("id") or "").strip()
        title = str(node.get("title") or "").strip()
        normalized = normalize_title(title)
        if include_page_ids and page_id not in include_page_ids:
            continue
        if include_titles and normalized not in include_titles:
            continue
        if page_id in exclude_page_ids or normalized in exclude_titles:
            continue
        filtered.append(node)
    return filtered


def build_target_lookup(entries: list[dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    by_source_page_id: dict[str, dict[str, Any]] = {}
    by_title: dict[str, list[dict[str, Any]]] = {}

    for index, entry in enumerate(entries):
        source_page_id = str(entry.get("source_page_id") or "").strip()
        source_jira_url = str(entry.get("source_jira_url") or "").strip()
        if not source_page_id and source_jira_url:
            source_page_id = extract_page_id(source_jira_url)
        if source_page_id:
            if source_page_id in by_source_page_id:
                raise SystemExit(f"Duplicate source_page_id mapping in target index: {source_page_id}")
            by_source_page_id[source_page_id] = entry

        title = str(entry.get("title") or entry.get("label") or "").strip()
        if title:
            by_title.setdefault(normalize_title(title), []).append(entry)

        if not source_page_id and not title:
            raise SystemExit(f"Target index entry {index} must provide a title/label or an explicit source page reference.")

    return by_source_page_id, by_title


def resolve_target_entry(
    node: dict[str, Any],
    by_source_page_id: dict[str, dict[str, Any]],
    by_title: dict[str, list[dict[str, Any]]],
) -> tuple[dict[str, Any] | None, str | None]:
    page_id = str(node.get("id") or "").strip()
    title = str(node.get("title") or "").strip()
    if page_id in by_source_page_id:
        return by_source_page_id[page_id], None

    candidates = by_title.get(normalize_title(title), [])
    if not candidates:
        return None, None
    if len(candidates) > 1:
        urls = ", ".join(str(item.get("target_notion_url")) for item in candidates)
        return None, f"Ambiguous target match for `{title}`: {urls}"
    return candidates[0], None


def build_manifest_entry(
    *,
    base_url: str,
    source_node: dict[str, Any],
    target_entry: dict[str, Any],
    default_operation_mode: str,
) -> dict[str, str]:
    notes = str(target_entry.get("notes") or "").strip()
    payload = {
        "label": str(source_node.get("title") or "").strip(),
        "source_jira_url": build_source_page_url(base_url, str(source_node["id"])),
        "target_notion_url": str(target_entry["target_notion_url"]).strip(),
        "expected_operation_mode": str(target_entry.get("expected_operation_mode") or default_operation_mode),
    }
    if notes:
        payload["notes"] = notes
    return payload


def render_report_md(report: dict[str, Any]) -> str:
    lines = [
        "# Subtree Manifest Report",
        "",
        f"- Scope mode: `{report['scope_mode']}`",
        f"- Source root: `{report['source_root']['title']}` (`{report['source_root']['id']}`)",
        f"- Matched entries: `{report['matched_count']}`",
        f"- Unresolved source nodes: `{len(report['unresolved'])}`",
        f"- Ambiguous matches: `{len(report['ambiguous'])}`",
        "",
        "## Matched",
    ]
    if report["matched"]:
        for item in report["matched"]:
            lines.append(f"- `{item['source_page_id']}` {item['title']}")
            lines.append(f"  - Target: {item['target_notion_url']}")
    else:
        lines.append("- No matched entries.")

    lines.extend(["", "## Unresolved"])
    if report["unresolved"]:
        for item in report["unresolved"]:
            lines.append(f"- `{item['source_page_id']}` {item['title']}")
    else:
        lines.append("- No unresolved source nodes.")

    lines.extend(["", "## Ambiguous"])
    if report["ambiguous"]:
        for item in report["ambiguous"]:
            lines.append(f"- `{item['source_page_id']}` {item['title']}: {item['message']}")
    else:
        lines.append("- No ambiguous matches.")

    return "\n".join(lines) + "\n"


def main() -> None:
    args = parse_args()
    source_tree_path = Path(args.source_tree_json).expanduser().resolve()
    target_index_path = Path(args.target_index_json).expanduser().resolve()
    output_path = Path(args.output).expanduser().resolve()

    base_url, root, descendants = load_source_nodes(source_tree_path)
    target_entries = load_target_entries(target_index_path)
    by_source_page_id, by_title = build_target_lookup(target_entries)

    source_nodes = [] if args.exclude_root else [root]
    if args.scope_mode == "subtree":
        source_nodes.extend(descendants)
    source_nodes = filter_source_nodes(
        source_nodes,
        include_page_ids=set(args.include_page_ids),
        exclude_page_ids=set(args.exclude_page_ids),
        include_titles={normalize_title(value) for value in args.include_titles},
        exclude_titles={normalize_title(value) for value in args.exclude_titles},
    )

    matched_manifest: list[dict[str, str]] = []
    matched_report: list[dict[str, str]] = []
    unresolved: list[dict[str, str]] = []
    ambiguous: list[dict[str, str]] = []

    for node in source_nodes:
        target_entry, ambiguity = resolve_target_entry(node, by_source_page_id, by_title)
        if ambiguity:
            ambiguous.append(
                {
                    "source_page_id": str(node.get("id") or ""),
                    "title": str(node.get("title") or ""),
                    "message": ambiguity,
                }
            )
            continue
        if target_entry is None:
            unresolved.append(
                {
                    "source_page_id": str(node.get("id") or ""),
                    "title": str(node.get("title") or ""),
                }
            )
            continue

        matched_manifest.append(
            build_manifest_entry(
                base_url=base_url,
                source_node=node,
                target_entry=target_entry,
                default_operation_mode=args.expected_operation_mode,
            )
        )
        matched_report.append(
            {
                "source_page_id": str(node.get("id") or ""),
                "title": str(node.get("title") or ""),
                "target_notion_url": str(target_entry.get("target_notion_url") or ""),
            }
        )

    report = {
        "scope_mode": args.scope_mode,
        "source_root": {
            "id": str(root.get("id") or ""),
            "title": str(root.get("title") or ""),
        },
        "matched_count": len(matched_manifest),
        "matched": matched_report,
        "unresolved": unresolved,
        "ambiguous": ambiguous,
    }

    if args.report_json:
        write_json(Path(args.report_json).expanduser().resolve(), report)
    if args.report_md:
        write_text(Path(args.report_md).expanduser().resolve(), render_report_md(report))

    if (unresolved or ambiguous) and not args.allow_partial:
        sys.stderr.write(
            "Subtree manifest is incomplete. Re-run with --allow-partial only if unresolved or ambiguous descendants are intentional.\n"
        )
        sys.stderr.write(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        raise SystemExit(2)

    write_json(output_path, matched_manifest)
    sys.stdout.write(f"Wrote {len(matched_manifest)} entries to {output_path}\n")


if __name__ == "__main__":
    main()
