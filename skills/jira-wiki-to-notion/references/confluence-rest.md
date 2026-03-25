# Confluence REST

## Authentication

- Use `Authorization: Bearer $JIRA_PAT` for REST requests.
- Keep the token in the environment only. Do not write it to files, prompts, or shell history snippets.
- Prefer a full source page URL as the primary input and derive the base URL from it.
- Use `--base-url` only when a full source page URL is unavailable.
- If the source system uses a private CA, use `fetch_confluence_tree.py --insecure` for that environment instead of editing system trust settings during a migration run.

## Minimum Endpoints

- Root tree metadata:
  - `GET /rest/api/content/{rootPageId}?expand=space,version,ancestors`
- Descendant pages:
  - `GET /rest/api/content/{rootPageId}/descendant/page?start=0&limit=100&expand=space,version,ancestors`
- Single page with storage body:
  - `GET /rest/api/content/{pageId}?expand=space,version,ancestors,body.storage,children.page`
- Attachments:
  - `GET /rest/api/content/{pageId}/child/attachment?start=0&limit=100&expand=version,metadata,extensions`
- Direct children:
  - `GET /rest/api/content/{pageId}/child/page?start=0&limit=100&expand=space,version,ancestors`

## Expected Usage

- Prefer accepting a full source page URL from the user and deriving `pageId` from it.
- Treat explicit `pageId` and base URL inputs as advanced or fallback controls.
- Run a tree fetch first when the mapping between Jira/Confluence and Notion pages is not yet explicit.
- Prefer recursive `child/page` traversal as the portable default. Some installs do not implement `descendant/page` for normal pages.
- Run a page fetch after you know the exact source page ID.
- Preserve the raw page JSON so a validator can re-run normalization or inspect attachment metadata without re-fetching.

## Notes

- Confluence storage bodies are XML-like and often include `ac:` and `ri:` namespaced nodes.
- Expect attachments and images to appear through `ri:attachment`, `ri:url`, `ac:image`, or macro wrappers.
- Pagination is mandatory for descendants and attachments even on modest trees.
