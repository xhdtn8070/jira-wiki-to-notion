# jira-wiki-to-notion

Public Codex skill for turning Jira/Confluence wiki pages into clean Notion documentation and validating the migrated result.

## What It Does

- Repair an existing Notion page from a Jira/Confluence source page
- Create a new Notion page from a Jira/Confluence source page
- Validate an existing Notion page against the source page and the current skill rules
- Capture evidence bundles for before/after comparison and future replay

## Minimum Inputs

- `JIRA_PAT`
- `source_jira_url`
- `target_notion_url`

## Operation Modes

- `repair_existing`
- `create_from_source`
- `validate_existing`

## Install In Codex

From a GitHub repo/path, install with the skill installer:

```bash
python ~/.codex/skills/.system/skill-installer/scripts/install-skill-from-github.py \
  --repo <owner>/<repo> \
  --path skills/jira-wiki-to-notion
```

After installing, restart Codex to pick up the new skill.

## Repository Layout

```text
README.md
skills/
  jira-wiki-to-notion/
```

## Private Overlays

Keep organization-specific mappings, internal defaults, and real case studies outside this public repo.
