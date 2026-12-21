# SST Lecture Authoring System

HTML-first, Git-backed interactive lecture authoring for **SST Study Platform**.

## Overview

Every new lecture is an independent HTML/CSS/TypeScript project stored in `content/lectures/<note_id>/`.
Lectures share the repository's pinned Node.js (`>=22`) and Vite toolchain (`web/node_modules`) plus the platform-maintained `@sst/lecture-bridge` package (`packages/lecture-bridge/`).

## Documentation Index

- [LOCAL_DEVELOPMENT.md](./LOCAL_DEVELOPMENT.md) — Environment setup, `lecture:new`, `lecture:dev`, `lecture:preview`, and testing inside the Reader.
- [HTML_CONTRACT.md](./HTML_CONTRACT.md) — Required DOM attributes, stable IDs, `data-sst-no-annotate`, and relative asset rules.
- [AUTHORING_GUIDELINES.md](./AUTHORING_GUIDELINES.md) — Semantic HTML, accessibility, responsive layout, light/dark themes, and reduced-motion rules.
- [LECTURE_BRIDGE.md](./LECTURE_BRIDGE.md) — Versioned `MessageChannel` bridge protocol (`v1`) and client API.
- [ANNOTATIONS.md](./ANNOTATIONS.md) — How text selection, W3C-inspired anchoring, and highlight restoration work.
- [BUILD_AND_PUBLISH.md](./BUILD_AND_PUBLISH.md) — Validation, deterministic builds, checksums, immutable versioning, and rollback.
- [DEPLOYMENT.md](./DEPLOYMENT.md) — Production Cloudflare Workers Static Assets setup, limits, security model, and automated release workflow.
- [CONTENT_QUALITY_CHECKLIST.md](./CONTENT_QUALITY_CHECKLIST.md) — Strict content, accessibility, and interactive quality checklist prior to release.
- [EXAMPLES.md](./EXAMPLES.md) — Concrete patterns from `basic` and `interactive` starter templates.

## Quick Start

```bash
npm --prefix web install
npm run lecture:new -- --id cn-t5-l99 --template interactive --title "Sample Lecture" --subject CN --term "Term 5"
npm run lecture:dev -- --id cn-t5-l99
npm run lecture:validate -- --id cn-t5-l99
npm run lecture:build -- --id cn-t5-l99
npm run lecture:preview -- --id cn-t5-l99
```
