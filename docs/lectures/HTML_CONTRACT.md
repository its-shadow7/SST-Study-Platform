# HTML Lecture Authoring Contract

Every HTML lecture must satisfy the automated validator (`npm run lecture:validate -- --id <id>`):

## Required Metadata (`lecture.json`)

```json
{
  "note_id": "cn-t5-l06",
  "title": "Shortest Path Routing — Dijkstra, Bellman-Ford & MST",
  "subject_code": "CN",
  "term": "Term 5",
  "bridge_protocol_version": 1,
  "tags": ["Routing", "Dijkstra"]
}
```

## Required DOM Attributes (`index.html`)

1. **Doctype & Viewport:** `<!doctype html>` and `<meta name="viewport" content="width=device-width, initial-scale=1">`.
2. **Single Lecture Root:** Exactly one `[data-sst-lecture-root]` element wrapping the lecture content.
3. **Stable Section IDs:** Each major section uses a unique `data-sst-section-id="sec-01-..."`.
4. **Stable Block IDs:** Each annotatable prose block uses a unique `data-sst-block-id="blk-01-..."`.
5. **Non-Annotatable Regions:** Wrap interactive widgets, sliders, buttons, headers, and code editors in `data-sst-no-annotate` so text selection inside them does not trigger highlight creation.
6. **Relative Assets:** Use `./src/styles.css`, `./src/main.ts`, and `./assets/...` (never root-relative `/assets/...` or external `https://...`).

## Maintaining Stable IDs

- Never rename an existing `data-sst-section-id` or `data-sst-block-id` during copy-edits; student highlights anchor inside `data-sst-block-id`.
- When splitting a paragraph, keep the original `data-sst-block-id` on the primary block and assign a fresh ID to the new block.
