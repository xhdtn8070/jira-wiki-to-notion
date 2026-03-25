# Diagram Policy

## Default Policy

Use `preserve_image_and_archive_raw` together with `diagram_delivery_mode=upload_to_notion` unless the user explicitly asks for something else.

That means:

- Keep the rendered image in Notion so the page stays readable.
- Download raw diagram data when it exists in the source attachments.
- Upload editable raw files into the Notion page when browser automation is available.
- Record diagram handling in the evidence bundle and change report.

## draw.io Handling

- If a draw.io raw file is available, download it into the evidence bundle and upload it into the page's `Editable Diagram Sources` toggle when possible.
- If only a rendered image exists, mark it as `image-only` and high future-edit risk.
- Do not paste raw draw.io XML into Notion captions, comments, or body text by default.

## Page Body Rules

- The page should keep the human-facing visual, not the raw diagram payload.
- Use a dedicated `Editable Diagram Sources` toggle section for uploaded raw files and image-only markers.
- Do not use comments or captions for raw-source traceability by default.

## Bundle Reporting

Each diagram asset recorded in the manifest should capture:

- whether a raw editable source exists
- which attachment names were observed
- which raw files were downloaded locally
- whether a Notion upload succeeded
- whether a rendered image exists
- the chosen handling mode
- future edit risk

## When To Escalate

- The page contains an image that appears to be a diagram, but no raw source is present.
- The diagram is likely to change after Jira shutdown.
- The visual is central to ongoing maintenance and redrawing it manually would be costly.
