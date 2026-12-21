# Local Lecture Development Guide

## 1. Prerequisites & Fresh-Clone Setup

- **Node.js:** `>= 22.0.0`
- **Python:** `>= 3.12` (for backend & publishing scripts)

Install shared dependencies once from the repository root:

```bash
npm --prefix web install
pip install -r api/requirements.txt
```

No production R2/S3 credentials are required for local authoring or previewing.

## 2. Creating a New Lecture

Choose either `basic` (prose + diagrams) or `interactive` (prose + interactive simulation):

```bash
npm run lecture:new -- --id cn-t5-l99 --template basic --title "Lecture Title" --subject CN --term "Term 5"
npm run lecture:new -- --id cn-t5-l98 --template interactive --title "Interactive Lab" --subject CN --term "Term 5"
```

This creates `content/lectures/<note_id>/` with `lecture.json`, `index.html`, `src/main.ts`, `src/styles.css`, `public/assets/`, and `README.md`.

## 3. Running Locally (Isolated Origin)

Start the Vite dev server for one lecture on `http://127.0.0.1:4173`:

```bash
npm run lecture:dev -- --id cn-t5-l99
```

To test inside the full SST Reader with FastAPI (`:8000`) + isolated content gateway (`:8001`) + React/Vite (`:5173`):

```bash
# In .env (development only):
# CONTENT_ORIGIN=http://127.0.0.1:8001
# CONTENT_CAPABILITY_SECRET=<at-least-32-char-random-secret>
# AUTO_LOAD_LOCAL_HTML_LECTURES=true
npm run dev
```

## 4. Testing Light & Dark Themes and Responsive Layouts

- Toggle `data-theme="dark"` / `class="dark"` vs `class="light"` on `<html>` in DevTools, or test via the Reader navbar toggle (synchronized automatically through the Lecture Bridge `set_theme` message).
- Verify desktop (`1280px`), tablet (`768px`), and mobile (`375px`) viewports in browser DevTools with zero horizontal overflow.

## 5. Previewing the Production Bundle

```bash
npm run lecture:build -- --id cn-t5-l99
npm run lecture:preview -- --id cn-t5-l99
```

`lecture:preview` serves `content/lectures/<id>/dist/` on `http://127.0.0.1:4174` with `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer`.
