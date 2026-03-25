# Change Taxonomy

## Goal

Use a small, stable set of change labels so another engineer can understand what the skill actually changed without reading the entire page diff.

## Categories

- `page_creation`
  - A new Notion page was created from the Jira/Confluence source instead of repairing an existing imported page.
  - Use when the run targets a parent Notion location and creates a fresh page under it.

- `provenance_added`
  - A top-of-page source block was inserted or normalized.
  - Use when the run adds `Confluence pageId` or a source reference block.

- `html_artifact_cleanup`
  - Imported HTML, CSS, CDATA, pasted style fragments, or broken markup were removed or replaced.
  - Use for cleanup that improves readability without changing business meaning.

- `heading_restructure`
  - Headings were reordered, normalized, or reconstructed from source.
  - Use when the page outline changed materially.

- `table_rebuild`
  - A source table was rewritten into a Notion-native table or cleaned up in place.
  - Use for broken import tables, empty rows, or unreadable cell formatting.

- `link_restoration`
  - Source links were restored, preserved, or relabeled safely.
  - Use only when links materially matter to the reader.

- `child_page_preservation`
  - Child page blocks or page mentions were preserved while surrounding content changed.
  - Use when hierarchy safety is part of the run outcome.

- `image_preservation`
  - Existing images remained in place or were explicitly kept instead of being rewritten as text.
  - Use when visuals survived the remediation unchanged.

- `image_fallback`
  - A screenshot or image block was added because the source visual could not be reconstructed well as text.
  - Use only for section-level or diagram-level fallback.

- `diagram_archival`
  - Diagram source or attachment metadata was archived for future reuse.
  - Use for draw.io or other editable diagram formats.

- `duplicate_block_cleanup`
  - Repeated provenance blocks, duplicated callouts, or repeated import artifacts were removed.

- `manual_followup`
  - The run intentionally left a visible or bundle-level follow-up item because a safe automatic repair was not possible.

## Usage Rules

- Prefer 2 to 5 categories per page. Do not tag every possible category.
- Use the smallest label that explains the main effect.
- If nothing material changed except the source block, use only `provenance_added`.
- If a page contains diagrams but only rendered images were preserved, pair `image_preservation` with `diagram_archival` or `manual_followup` depending on raw availability.
