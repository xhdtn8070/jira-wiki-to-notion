---
name: jira-wiki-to-notion
description: Read authenticated Jira/Confluence wiki pages and use them to repair an existing Notion page or create a new Notion page from the source. Use when a Notion page was imported from HTML or another system and needs source-of-truth recovery for headings, tables, links, child-page structure, diagrams, screenshots, or evidence capture.
---

# Jira Wiki To Notion

## Overview

Use this skill to turn a Jira/Confluence wiki page into a clean Notion document, either by repairing an existing Notion page or by creating a new page from the source.

The default operating model is subtree-first, not page-first. If the source page has descendants and the target Notion page is a hub/root for that material, recurse through the full descendant tree unless the user explicitly asks for page-only handling.

Prefer text-first reconstruction through Confluence REST and Notion MCP. Use screenshots only for visuals that cannot be recreated cleanly in Notion. Archive the source payload during the run so the same remediation or creation can be explained and replayed later, even after the source system is unavailable.

This skill supports three workflows:

- `repair_existing`: repair an already-created Notion page in place
- `create_from_source`: create a new Notion page under a target Notion page or database/data source
- `validate_existing`: validate one existing Notion page or a mapped batch of pages against the source and current skill rules

## Behavior Contract

### This Skill Changes

- New page creation from source when `operation_mode=create_from_source`
- Heading cleanup and source-order section reconstruction
- HTML or pasted-import artifact cleanup
- Table reconstruction into Notion-native tables
- Preservation of meaning-bearing source table background colors with the nearest Notion table cell colors
- Confluence `expand` to Notion toggle/details reconstruction
- Confluence `ui-tabs` / `ui-tab` to Notion tabs reconstruction
- Diagram compare sections restored as visual comparisons instead of accidental database blocks
- Link recovery and preservation
- Exact external URL preservation. If Notion rewrites shortcode-like path segments such as `/:x:/`, encode the colons as `%3A` so the destination stays correct.
- Child page and mention preservation
- Descendant traversal and batch expansion when the source page is a subtree root
- Provenance insertion
- Visual fallback for diagrams or screenshots that cannot be recreated cleanly
- Evidence bundle generation for every run
- Read-only validation reports and remediation suggestions

### This Skill Does Not Change By Default

- The URL or title of an existing Notion page under repair
- Page hierarchy or child-page structure unless the user explicitly requests it
- The source meaning or business intent
- Broad stylistic rewrites that are not needed to make the page accurate and readable
- Raw diagram data in the Notion body or caption
- Unrelated sibling pages when `operation_mode=create_from_source`

### Default Outputs

- Updated or newly created Notion page
- Evidence bundle under `$CODEX_HOME/skill-runs/jira-wiki-to-notion/<notion-page-id>/<timestamp>/`
- `change-report.md` and `manifest.json`
- Archived source payload for future replay
- Validation artifacts for `validate_existing`

### Failure Handling

- If the source/target mapping is ambiguous, stop before editing or creating content in Notion.
- If live Jira access fails, switch to `archived_source` mode if a saved source payload exists.
- If a screenshot upload fails, leave a visible follow-up note in the page.
- If draw.io raw data is unavailable, keep the rendered image and record the diagram as `image-only` in the evidence bundle.
- If raw diagram upload to Notion fails, keep the downloaded raw file in the bundle and surface the gap through validation and manual follow-up output.
- If imported macro content such as tabs or expand blocks was flattened into artifact text, rebuild the structure before declaring success.
- Validation should cross-check raw source markers such as semantic table highlight colors against normalized output so normalization blind spots do not silently pass.
- Broken Confluence anchor fragments created by split or malformed `nolink` markup, such as hosts ending with `-`, should be ignored during source link extraction instead of being surfaced as missing links.

## Minimal Shared Inputs

The human-facing input contract should stay small:

- `JIRA_PAT`
- `source_jira_url`
- `target_notion_url`

That is enough to start a first run.

The meaning of `target_notion_url` depends on the operation mode:

- `repair_existing`: the existing Notion page to repair
- `create_from_source`: the Notion parent page or database/data source where the new page should be created

If the source page has descendants, interpret `target_notion_url` as the root of the corresponding Notion subtree by default. Only stay on the current page when the user explicitly requests page-only mode.

The skill should derive the Confluence `pageId` from `source_jira_url`, inspect or create the target Notion page from `target_notion_url`, and only ask for extra inputs when the user wants advanced control.

For `validate_existing`, the agent should also save the current Notion page fetch to a local text file before running the validator script.
Validation should prefer the archived raw source page JSON plus normalized output together, so the validator can detect when normalization dropped semantic markers such as colored tables before repair or sign-off.

## Advanced Inputs

- `operation_mode`
  - `repair_existing`
  - `create_from_source`
- `validate_existing`
- `scope_mode`
  - `subtree`: default. Recurse through the full descendant tree.
  - `page_only`: only process the current source page.
- `source_mode`
  - `live_jira`: fetch Confluence directly through REST
  - `archived_source`: reuse a saved `source-page.json`
- `source_jira_url` or explicit Confluence page ID
- Confluence base URL when a full source URL is unavailable
- Saved Notion page dump for validation runs, or a directory of dumps for batch validation
- Evidence mode. Default to `required`.
- Diagram mode. Default to `preserve_image_and_archive_raw`.
- Diagram delivery mode. Default to `upload_to_notion`, with `archive_only` as the fallback.
- Sharing audience. Default to `general`.
- Optional page-mapping cache for repeated or bulk migrations
- Validation manifest JSON for batch validation

## Standard Run

1. Start from `source_jira_url`, `target_notion_url`, and `operation_mode`.
2. Derive the Confluence `pageId` from the source URL or reuse a cached mapping if one already exists.
3. Inspect whether the source page has descendants. If it does, default to `scope_mode=subtree`; only use `page_only` when the user explicitly narrows the scope.
4. If the mode is `repair_existing`, capture the current Notion root page to local `notion-before.md` and a before screenshot.
5. If the mode is `create_from_source`, fetch the destination Notion location and determine whether it is a parent page or a database/data source target.
6. Fetch the Confluence source with `scripts/fetch_confluence_tree.py page` for page-only runs, or `scripts/fetch_confluence_tree.py tree` for subtree runs.
7. For subtree runs, collect or refresh a target Notion descendant index rooted at `target_notion_url`, then build a recursive manifest with `scripts/build_subtree_manifest.py`.
8. Normalize the source with `scripts/normalize_confluence_page.py`.
9. Build the repair or creation checklist with `scripts/build_remediation_brief.py`.
10. If the mode is `repair_existing`, update the Notion page or matched subtree pages in place, preserving child pages, mentions, and meaningful links.
11. If the mode is `create_from_source`, create the new Notion page or subtree under the target location, using the source titles by default unless the user overrides them.
12. If the mode is `validate_existing`, fetch the current Notion page or subtree into local dumps and run `scripts/validate_existing.py` in `page` or `batch` mode.
13. Capture the resulting page or repaired subtree pages to local `notion-after.md` and after screenshots for repair/create flows.
14. Build the evidence bundle with `scripts/create_evidence_bundle.py` for repair/create flows.
15. Optionally turn the bundle into a shareable case-study draft with `scripts/render_case_study.py`.
16. For validation flows, produce `validation-report.md`, `validation-result.json`, and `remediation-suggestions.md` without modifying the page.

## Default Scope Rules

- If the source page has descendants, assume the user wants the full subtree.
- If the target Notion page is acting as a root or hub, match and process all reachable descendants under that root.
- Use page-only handling only when the user explicitly narrows scope to a single page.
- In subtree runs, the default operator path is:
  - fetch source tree
  - collect target descendant index
  - build a recursive batch manifest
  - run repair/create/validate across that manifest

## Operation Modes

### `repair_existing`

- Use when a Notion page already exists and needs source-of-truth correction.
- Typical input shape:
  - `JIRA_PAT`
  - source Jira page URL or subtree root URL
  - existing Notion page URL or subtree root URL
- Preserve the existing page identity and repair the body in place.
- If the source page has descendants, repair the full subtree by default.

### `create_from_source`

- Use when no acceptable Notion page exists yet and a fresh page should be created from the Jira/Confluence source.
- Typical input shape:
  - `JIRA_PAT`
  - source Jira page URL or subtree root URL
  - target Notion parent page or database/data source URL
- Create a new page under the target location and then validate it against the source.
- If the source page has descendants, create the descendant subtree by default unless the user explicitly asks for page-only creation.
- After a successful creation run, optionally append the new source-to-target pair to a private page-mapping cache outside the public core.

### `validate_existing`

- Use when a Notion page already exists and should be re-checked against the source and the current skill rules.
- Typical input shape for one page:
  - `JIRA_PAT`
  - source Jira page URL
  - target Notion page URL
- Default input shape for a subtree:
  - `JIRA_PAT`
  - source Jira root URL
  - target Notion root URL
- Typical input shape for a batch:
  - `JIRA_PAT`
  - validation manifest JSON
  - directory of saved Notion page dumps named as `<notion-page-id>.md`
- Keep this workflow read-only.
- Produce validation results and remediation suggestions, but do not modify Notion directly.
- When the source page has descendants, prefer a recursive batch generated from the source root and target root instead of validating only the current page.

## Mapping Policy

`references/page-mapping.md` is optional.

- Use it as a private cache when the same project is migrated repeatedly.
- Use it for bulk expansion after the first pages are already mapped.
- Do not require it for a first-time user who already has a source page URL and a target Notion URL.
- Keep real mappings outside the public core.

## Minimum CLI Shape

The operator-facing shape should read like this:

```text
JIRA_PAT=<token>
source_jira_url=<original wiki page URL>
target_notion_url=<page to repair or location where a new page should be created>
```

Internally, the skill may still use a derived `pageId`, operation mode, evidence mode, archive mode, or mapping files, but those are implementation details rather than the primary user contract.

## Validation Interfaces

The public validator interface is:

- `validate_existing page`
- `validate_existing batch`

Batch validation should use a JSON manifest plus a directory of Notion dumps. Each manifest entry should minimally contain:

- `source_jira_url`
- `target_notion_url`

Optional manifest fields:

- `label`
- `expected_operation_mode`
- `notes`

## Run Modes

### `live_jira`

- Use when Jira/Confluence is still reachable.
- Fetch the page through REST and archive the raw page payload into the evidence bundle.
- Keep the Confluence page ID in the page provenance block, but rely on the archived payload for long-term traceability.

### `archived_source`

- Use when Jira is unavailable or the run must be replayed offline.
- Provide an existing `source-page.json` to the evidence bundler.
- Use the archived payload as the source of truth for remediation, validation, and case-study generation.

## Visual And Diagram Rules

- Keep rendered images in the Notion page when they are already useful to the reader.
- Download draw.io or other raw diagram payloads when they are available in Confluence attachments.
- Upload editable raw files into an `Editable Diagram Sources` toggle section when browser automation is available.
- Do not paste raw diagram XML into the Notion body or captions.
- Use section-scoped screenshots only when text or a Notion table cannot adequately replace the visual.

## Resources

- Confluence REST details: [references/confluence-rest.md](references/confluence-rest.md)
- Notion remediation rules: [references/notion-remediation-rubric.md](references/notion-remediation-rubric.md)
- Change taxonomy: [references/change-taxonomy.md](references/change-taxonomy.md)
- Evidence bundle spec: [references/evidence-spec.md](references/evidence-spec.md)
- Diagram handling policy: [references/diagram-policy.md](references/diagram-policy.md)
- Jira sunset and archive mode: [references/sunset-archive-mode.md](references/sunset-archive-mode.md)
- Optional mapping template: [references/page-mapping.md](references/page-mapping.md)
- Source fetcher: `scripts/fetch_confluence_tree.py`
- Source normalizer: `scripts/normalize_confluence_page.py`
- Repair checklist generator: `scripts/build_remediation_brief.py`
- Validator: `scripts/validate_existing.py`
- Evidence bundle builder: `scripts/create_evidence_bundle.py`
- Diagram raw downloader: `scripts/download_diagram_sources.py`
- Notion diagram source sync: `scripts/sync_notion_diagram_sources.py`
- Case-study renderer: `scripts/render_case_study.py`
- Validation manifest template: `references/validation-manifest.example.json`
- Subtree target index template: `references/subtree-target-index.example.json`
- Recursive manifest builder: `scripts/build_subtree_manifest.py`
- Shareable case-study templates: `case-studies/`
