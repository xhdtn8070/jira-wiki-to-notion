# Sunset Archive Mode

## Goal

Keep the remediation workflow useful after Jira or the on-prem Confluence server is gone.

## Modes

- `live_jira`
  - Fetch from Confluence REST with `JIRA_PAT`
  - Always archive the resulting `source-page.json`

- `archived_source`
  - Use an existing `source-page.json`
  - Re-run normalization, remediation planning, evidence generation, and validation without network access

## Archive Contract

- A successful live run must leave a reusable source archive in the bundle.
- The archived payload must be sufficient to:
  - normalize the page again
  - explain the source structure
  - rebuild a case study
  - validate the Notion page after the live Jira link is dead

## Provenance After Shutdown

- Keep `Confluence pageId` in the Notion page for historical traceability.
- Do not depend on the live Jira URL for future runs.
- Use the bundle ID plus archived payload as the durable source reference.

## Replay Workflow

1. Start from an existing bundle or saved `source-page.json`
2. Run normalization again if needed
3. Compare with the latest Notion export
4. Regenerate `change-report.md` or a case study from the archived evidence

## Limits

- Archive mode cannot recover source pages that were never fetched and saved.
- If screenshots were never captured during the original run, later sharing may need replacement captures or supplied legacy assets.
