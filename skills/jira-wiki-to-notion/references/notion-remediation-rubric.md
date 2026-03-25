# Notion Remediation Rubric

## Goal

Rebuild the migrated Notion page so it reads like a native Notion document while preserving the source-of-truth information from Jira/Confluence.

## Content Rules

- In `repair_existing`, preserve the existing Notion page URL and title.
- In `create_from_source`, create a new page under the requested parent page or database/data source target and use the source title by default unless the user overrides it.
- Reconstruct headings, summary prose, lists, tables, and links from the source.
- Preserve existing child page blocks and mentions unless hierarchy changes are explicitly requested.
- Prefer a clean table block to pasted HTML artifacts.
- When a source table uses background color to convey state or schedule fill, preserve that meaning with the nearest Notion table cell background colors.
- Preserve Confluence `expand` macros as native Notion toggles/details.
- Preserve Confluence `ui-tabs` / `ui-tab` groups as native Notion tabs instead of flattening them into prose.
- If a source compare section uses diagrams in an `AS-IS` / `TO-BE` matrix, rebuild it as a visual comparison. Do not replace it with an inline database.
- Keep source links when they are meaningful to a reader. Do not drop links just because the surrounding sentence is rewritten.

## Formatting Rules

- Use clear headings in source order unless there is an obvious readability win from merging trivial subsections.
- Use callouts for migration notes, warnings, or manual follow-up items.
- Use section-level screenshots only when a visual cannot be recreated well as text or a Notion table.
- Prefer columns for diagram compare sections because Notion tables cannot contain image blocks.
- Caption screenshots with the matching section title.
- Avoid whole-page screenshots except when the source page itself is a diagram or dashboard.

## Failure Handling

- If an image upload fails, leave a visible callout that names the missing source visual and says manual confirmation is required.
- If the source/target interpretation is ambiguous, stop before editing or creating the Notion page.
- If the validator finds missing sections or broken table structure, repair those before declaring success.
