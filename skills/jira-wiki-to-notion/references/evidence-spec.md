# Evidence Bundle Spec

## Goal

Every remediation run should leave behind a bundle that explains what changed, what source it came from, and what can still be replayed after Jira is gone.

## Bundle Root

- Default root: `$CODEX_HOME/skill-runs/jira-wiki-to-notion/`
- If `CODEX_HOME` is unset, resolve it as `~/.codex`
- Per-page bundle path:
  - `$CODEX_HOME/skill-runs/jira-wiki-to-notion/<notion-page-id>/<timestamp>/`

## Minimum Files

- `source-page.json`
- `source-normalized.json`
- `notion-before.md`
- `notion-after.md`
- `change-report.md`
- `manifest.json`
- `screenshots/before.png`
- `screenshots/after.png`
- `diagrams/raw/`
- `diagram-download-report.json`
- `diagram-sync-report.json` when Notion upload is attempted

## Validation Outputs

For `validate_existing`, produce these files per validated page:

- `validation-report.md`
- `validation-result.json`
- `remediation-suggestions.md`

Batch validation should also produce:

- `batch-validation-summary.md`
- `batch-validation-summary.json`

For subtree-first runs, the batch manifest should normally be generated from:

- a Confluence source tree JSON from `fetch_confluence_tree.py tree`
- a target Notion descendant index
- `scripts/build_subtree_manifest.py`

## `manifest.json`

Required top-level fields:

- `bundle_id`
- `created_at`
- `notion_page_url`
- `notion_page_title`
- `operation_mode`
- `source_mode`
- `source_page_url`
- `confluence_page_id`
- `change_categories`
- `artifacts`
- `diagram_assets`
- `manual_followups`

Recommended support fields:

- `diagram_mode`
- `diagram_delivery_mode`
- `sharing_audience`
- `archive_bundle_id`

## `change-report.md`

Required sections:

- Change categories
- Modified sections or modified document areas
- Preserved elements
- Manual follow-ups
- Image or diagram handling
- Artifact inventory

Do not use raw text diffs as the only explanation. The report must read like a human review summary.

## `validation-result.json`

Required top-level fields:

- `status`
- `source_jira_url`
- `target_notion_url`
- `operation_context`
- `source_fidelity_findings`
- `rule_compliance_findings`
- `manual_followups`
- `suggested_actions`

## Screenshot Rules

- `before.png` and `after.png` should represent the same page and similar viewport scope.
- Prefer page-top capture for structural changes and section-scoped capture for local repairs.
- Redact tokens, personal data, and volatile session values before sharing.

## Redaction Rules

- Never store PATs, bearer tokens, cookies, or session IDs.
- Redact personally identifying data from screenshots when the package is intended for a broader audience.
- For public sharing, redact or replace internal URLs, workspace names, page IDs, and organization-specific identifiers.
- Secrets are never allowed regardless of audience.
