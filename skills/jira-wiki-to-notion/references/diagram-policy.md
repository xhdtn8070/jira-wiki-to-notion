# Diagram Policy

## Default Policy

Use `preserve_image_and_archive_raw` unless the user explicitly asks for something else.

That means:

- Keep the rendered image in Notion so the page stays readable.
- Archive raw diagram data when it exists in the source attachments.
- Record diagram handling in the evidence bundle and change report.

## draw.io Handling

- If a draw.io raw file is available, archive it in the evidence bundle metadata and mark the diagram as low future-edit risk.
- If only a rendered image exists, mark it as `image-only` and high future-edit risk.
- Do not paste raw draw.io XML into Notion captions, comments, or body text by default.

## Page Body Rules

- The page should keep the human-facing visual, not the raw diagram payload.
- Use a note or callout in the page only when the user explicitly asks for page-local traceability.
- Otherwise keep all raw-source traceability in the bundle and manifest.

## Bundle Reporting

Each diagram asset recorded in the manifest should capture:

- whether a raw editable source exists
- which attachment names were observed
- whether a rendered image exists
- the chosen handling mode
- future edit risk

## When To Escalate

- The page contains an image that appears to be a diagram, but no raw source is present.
- The diagram is likely to change after Jira shutdown.
- The visual is central to ongoing maintenance and redrawing it manually would be costly.
