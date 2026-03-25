# Page Mapping Template

This file is an optional private cache, not a required public input.

Use it when:

- the same migration project is run repeatedly
- a first remediation pass already established reliable source-to-target pairs
- bulk expansion work needs a stable recorded mapping
- a `create_from_source` run created a new Notion page and the pair should now be remembered

For a first recursive run, prefer a subtree target index plus `scripts/build_subtree_manifest.py`.
Use page-mapping after the project already has stable source-to-target pairs or when you need a long-lived private cache.

Do not require it when the operator already has:

- a source Jira/Confluence page URL
- a target Notion URL

## Suggested Shape

Record one entry per source-to-target pair.

```markdown
## Entry Name

- Source page URL:
  - `https://example.atlassian.net/wiki/spaces/TEAM/pages/123456789/sample-page`
- Source page ID:
  - `123456789`
- Target Notion URL:
  - `<example-notion-url>`
- Target title:
  - `Sample Page`
- Operation mode:
  - `repair_existing`
- Notes:
  - `Optional notes about hierarchy, screenshots, or follow-up work`
```

## Usage Rules

- Keep real mappings outside the public core when sharing the skill publicly.
- Prefer URLs as the main human-facing keys; treat page IDs as derived support data.
- If the same source page was used to create a new page and later repaired in place, keep the latest target URL and add a note rather than duplicating noisy entries.
