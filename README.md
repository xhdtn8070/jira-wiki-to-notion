# jira-wiki-to-notion

Public Codex skill for turning Jira/Confluence wiki pages into clean Notion documentation and validating the migrated result.

Korean version: [README.ko.md](./README.ko.md)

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

## Recent Validation Improvements

- Repeated headings are now matched in occurrence order during validation, which avoids false order warnings on pages that legitimately reuse the same heading text.
- Markdown link extraction now handles URLs that contain parentheses, which keeps long Swagger, SharePoint, and sequence-diagram links from being truncated during validation.
- Validation now fails tab groups that only preserve tab titles while leaving the original body content empty or as placeholders such as `빈 탭입니다`.
- Source normalization now preserves semantic table colors inside standalone `ui-tab`, `ui-tabs`, and layout wrappers, and the validator cross-checks raw color markers so those blind spots do not silently pass.
- Diagram source matching now normalizes Unicode filenames, which prevents false warnings when Korean attachment names differ only by composed vs. decomposed characters.

## Install In Codex

Use the Git-based installer path by default:

```bash
python ~/.codex/skills/.system/skill-installer/scripts/install-skill-from-github.py \
  --repo xhdtn8070/jira-wiki-to-notion \
  --path skills/jira-wiki-to-notion \
  --method git
```

After installing, restart Codex to pick up the new skill.

Fork or GUI clients such as Fork do not break this flow. As long as the public GitHub repository contains `README.md` at the root and `skills/jira-wiki-to-notion/` in the repo, the installer can use it.

Alternative install command:

```bash
python ~/.codex/skills/.system/skill-installer/scripts/install-skill-from-github.py \
  --url https://github.com/xhdtn8070/jira-wiki-to-notion/tree/main/skills/jira-wiki-to-notion \
  --method git
```

## Troubleshooting

- If you see `CERTIFICATE_VERIFY_FAILED`, use `--method git`.
- Public repo installs do not require `GITHUB_TOKEN` or `GH_TOKEN`.
- Restart Codex after installation so the new skill is discovered.
- If the installer still fails, use the manual fallback below.

## Manual Fallback

```bash
git clone https://github.com/xhdtn8070/jira-wiki-to-notion.git
cp -R jira-wiki-to-notion/skills/jira-wiki-to-notion "${CODEX_HOME:-$HOME/.codex}/skills/"
```

## Repository Layout

```text
README.md
skills/
  jira-wiki-to-notion/
```

## Private Overlays

Keep organization-specific mappings, internal defaults, and real case studies outside this public repo.
