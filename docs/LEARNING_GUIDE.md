# SST Study Platform — From-Scratch Learning Guide

If you are opening this codebase for the first time, **do not read files alphabetically**. Start by running the app locally so you have a live UI and interactive API docs, then read one request end-to-end before exploring individual features.

> **Related Docs:**
> - Follow [`docs/BACKEND_LINE_BY_LINE_GUIDE.md`](./BACKEND_LINE_BY_LINE_GUIDE.md) to read every backend Python file in strict topological import order.
> - Use [`docs/AI_PROJECT_CONTEXT.md`](./AI_PROJECT_CONTEXT.md) as a deeper architectural overview, and treat [`docs/PROJECT_OVERVIEW.md`](./PROJECT_OVERVIEW.md) as an archived v1.0 snapshot only.

---

## 0. Your #1 Starting Point (First 15 Minutes)

### Step A — Run it locally without external services
You do **not** need MongoDB or Upstash Redis to learn the codebase. In local development (`MONGODB_URI` unset), the backend automatically seeds the 31 note files from `content/fixtures/` into `InMemoryStore` on startup. *(In production, missing config or unreachable MongoDB fails closed rather than falling back to memory.)*

```bash
npm run dev
```

This runs [`scripts/dev.js`](../scripts/dev.js), starting two local servers in parallel:
- **Frontend (React + Vite):** `http://localhost:5173`
- **Backend API (FastAPI + Swagger UI):** `http://127.0.0.1:8000` (`http://127.0.0.1:8000/api/docs` for interactive API docs, and `http://127.0.0.1:8000/api/health` for health checks)

### Step B — Read the 2 entrypoints side by side
If you only read two files today, start here:
1. [`api/index.py`](../api/index.py) — FastAPI entrypoint: fail-closed production startup `lifespan`, CORS, exception handlers, `/api/health`, `/api/curriculum/config`, and all 7 API routers.
2. [`web/src/App.tsx`](../web/src/App.tsx) — Every URL route, lazy-loaded page, global search shortcut (`Ctrl/Cmd+K`), and error boundary.

Once you see the routes and mounted APIs, follow the **5-Phase Reading Plan** below.

---

## 1. The Big-Picture Mental Model

Every user action flows through the same layered pipeline. **Route handlers never touch MongoDB or `InMemoryStore` directly**—they go through `RepositoryBundle`, while note access checks pass through shared dependencies.

```text
Browser (React 19 + Vite on :5173)
  │
  ├─ web/src/App.tsx (Lazy routes, ErrorBoundary, Suspense)
  ├─ web/src/context/ (AuthContext, BookmarkContext, ThemeContext)
  └─ web/src/services/apiClient.ts
       │  • Sends cookies (`credentials: 'include'`)
       │  • Attaches `x-csrf-token` on POST/PUT/DELETE/PATCH
       │  • Auto-refreshes session once via `/api/auth/refresh` on 401/CSRF 403
       ▼
  Vite dev proxy (`/api` -> `http://127.0.0.1:8000`)  [Production: `vercel.json`]
       │
       ▼
Backend (FastAPI on :8000)
  ├─ api/index.py (App, fail-closed lifespan, CORS, mounts 7 routers)
  ├─ api/routes/*.py (HTTP validation, CSRF, rate limiting, shared access gates)
  ├─ api/core/dependencies.py (`get_current_student`, `require_roles`, `require_note_access`)
  └─ api/repositories/base.py (`RepositoryBundle`)
       ├── api/repositories/mongo/   (Modular PyMongo package when MONGODB_URI is active)
       └── api/repositories/memory.py (Wraps api/core/in_memory_store.py for local dev & tests)
```

---

## 2. Phase-by-Phase File Reading Path

Follow these 5 phases in order.

### Phase 1: How the Two Servers Boot & Connect
**Goal:** Understand how `npm run dev` wires React to FastAPI and how Vercel deploys the same repo.

| Order | File | What to look for |
| :--- | :--- | :--- |
| 1 | [`package.json`](../package.json) | Root orchestration scripts (`dev`, `dev:api`, `dev:web`, `build`, `seed`, `clean:db`, `set:role`, `test:api`, `test:web`). |
| 2 | [`scripts/dev.js`](../scripts/dev.js) | Launches Uvicorn (`api.index:app --reload --port 8000`) and Vite (`web/`) concurrently. |
| 3 | [`web/vite.config.ts`](../web/vite.config.ts) | `envDir: '..'`, `/api` proxy -> `127.0.0.1:8000`, `manualChunks`, Vitest `jsdom` config. |
| 4 | [`vercel.json`](../vercel.json) | Production routing: `/api/(.*)` -> `/api/index.py`, static `web/dist`, SPA fallback -> `/index.html`. |

---

### Phase 2: Trace One Request End-to-End ("Open a Lecture Note")
**Goal:** Trace a real feature from React click through auth/access gating to repository read and back.

1. [`web/src/main.tsx`](../web/src/main.tsx) — Provider stack: `BrowserRouter` -> `ThemeProvider` -> `AuthProvider` -> `BookmarkProvider` -> `AppShell`.
2. [`web/src/App.tsx`](../web/src/App.tsx) — Lazy page imports, `<ErrorBoundary>`, and `<Suspense>` route definitions.
3. [`web/src/services/apiClient.ts`](../web/src/services/apiClient.ts) — `credentials: 'include'`, `x-csrf-token` header injection, and deduplicated `refreshAuthSession()`.
4. [`web/src/services/notesService.ts`](../web/src/services/notesService.ts) — Thin wrappers around `/api/notes`.
5. [`api/index.py`](../api/index.py) — Startup invariant checks (`RuntimeError` in production on misconfiguration), Mongo seeding, and router mounting.
6. [`api/core/dependencies.py`](../api/core/dependencies.py) — `get_current_student()` JWT + live-user lookup, `get_user_max_allowed_term()`, and shared `require_note_access()` (term eligibility + `approval_status == "approved"`).
7. [`api/routes/notes.py`](../api/routes/notes.py) — Catalogue listing and note CRUD via `require_note_access()`.
8. [`api/repositories/__init__.py`](../api/repositories/__init__.py) & [`api/repositories/base.py`](../api/repositories/base.py) — `get_repositories()` and the 7 `RepositoryBundle` protocol contracts.

---

### Phase 3: Understand the Data Shapes & Persistence Layer
**Goal:** Inspect schemas, fixtures, and how the MongoDB package parallels `InMemoryStore`.

| Order | File | What to look for |
| :--- | :--- | :--- |
| 1 | [`content/fixtures/term-5/cml/cml-t5-l01.json`](../content/fixtures/term-5/cml/cml-t5-l01.json) | Sample lecture JSON from the 31 seed fixtures across `term-3` and `term-5`. |
| 2 | [`api/schemas/note.py`](../api/schemas/note.py) & [`web/src/types/note.ts`](../web/src/types/note.ts) | Aligned backend Pydantic (`NoteDocument`, `NoteQuiz`) and frontend TypeScript models. |
| 3 | [`api/schemas/`](../api/schemas/) | Request/response contracts in `auth.py`, `comment.py`, `quiz.py`, and `scratchpad.py`. |
| 4 | [`api/core/collections.py`](../api/core/collections.py), [`api/core/seeder.py`](../api/core/seeder.py) & [`api/core/database.py`](../api/core/database.py) | Collection constants, fixture seeding, Mongo connection/indexes, and fail-closed `get_db_or_fail()`. |
| 5 | [`api/core/in_memory_store.py`](../api/core/in_memory_store.py) & [`api/repositories/memory.py`](../api/repositories/memory.py) | In-memory store implementation (`rotate_session` lock, `delete_user` cleanup/anonymization). |
| 6 | [`api/repositories/mongo/`](../api/repositories/mongo/) | Split PyMongo modules: `common.py`, `users.py`, `content.py`, `community.py`, `workspace.py`, and `__init__.py`. |

---

### Phase 4: Read Paired Subsystems (Backend + Frontend Together)

#### A. Configuration, Auth, OAuth Nonce & Security
- **Backend:**
  - [`api/core/config.py`](../api/core/config.py) — Curriculum config (`TOTAL_TERMS=16`, `TERMS_PER_YEAR=4`, `ACADEMIC_START_MONTH=7`, `GOOGLE_ALLOWED_HD="sst.scaler.com"`), `COOKIE_SECURE`, `APP_ORIGIN`, `validate_production_invariants()`.
  - [`api/core/security.py`](../api/core/security.py) — `extract_batch_info()`, one-time nonces, mandatory nonce verification for Google OAuth tokens, RS256 `kid`-tagged JWTs, CSRF tokens, and HttpOnly auth cookies.
  - [`api/routes/auth.py`](../api/routes/auth.py) — `/api/auth/nonce`, `/api/auth/google`, atomic `/api/auth/refresh` rotation, `/api/auth/logout`, profiles, cascade deletion/anonymization, and note-gated bookmarks.
- **Frontend:**
  - [`web/src/components/GoogleSignInButton.tsx`](../web/src/components/GoogleSignInButton.tsx) — Fetches single-use `/api/auth/nonce`, passes it to Google GIS `initialize()`, rotates on retry/expiry, and forwards `(credential, nonce)`.
  - [`web/src/context/AuthContext.tsx`](../web/src/context/AuthContext.tsx) — Silent `/api/auth/refresh` boot restore (`hasInitializedAuth`), `loginWithGoogle(idToken, nonce)`, `loginDevMock`.
  - [`web/src/services/curriculumService.ts`](../web/src/services/curriculumService.ts) & [`web/src/pages/LoginPage.tsx`](../web/src/pages/LoginPage.tsx).

#### B. Reading, Bookmarks, Quizzes & Scratchpad
- **Backend:**
  - [`api/routes/quizzes.py`](../api/routes/quizzes.py) — Note access gating + server-side `_grade_quiz_attempt()` (never trusts client scores).
  - [`api/routes/scratchpad.py`](../api/routes/scratchpad.py) — CSRF protection, note access gating, and 30/min save rate limit.
- **Frontend:**
  - [`web/src/pages/TermsPage.tsx`](../web/src/pages/TermsPage.tsx), [`web/src/pages/ReaderPage.tsx`](../web/src/pages/ReaderPage.tsx), [`web/src/components/MarkdownViewer.tsx`](../web/src/components/MarkdownViewer.tsx), [`web/src/components/Scratchpad.tsx`](../web/src/components/Scratchpad.tsx).
  - [`web/src/components/QuizSection.tsx`](../web/src/components/QuizSection.tsx) + [`web/src/components/quiz/`](../web/src/components/quiz/) (`useQuizAttempt.ts`, `QuizProgressHeader.tsx`, `QuizSummaryView.tsx`, `QuizResetModal.tsx`, `quizHelpers.tsx`).
  - [`web/src/context/BookmarkContext.tsx`](../web/src/context/BookmarkContext.tsx), [`web/src/pages/BookmarksPage.tsx`](../web/src/pages/BookmarksPage.tsx), [`web/src/services/workspaceService.ts`](../web/src/services/workspaceService.ts).

#### C. Comments, Moderation Pipeline & Notifications
- **Backend:**
  - [`api/routes/comments.py`](../api/routes/comments.py) — Shared `require_note_access`, cross-note reply check, XSS sanitization, moderation quarantine.
  - [`api/core/moderation_providers.py`](../api/core/moderation_providers.py), [`api/routes/moderation.py`](../api/routes/moderation.py), [`api/routes/notifications.py`](../api/routes/notifications.py).
- **Frontend:**
  - [`web/src/components/CommentSection.tsx`](../web/src/components/CommentSection.tsx) + [`web/src/components/comments/`](../web/src/components/comments/) (`useComments.ts`, `CommentThread.tsx`, `CommentForm.tsx`, `CommentMedia.tsx`, `DeleteCommentModal.tsx`, `commentUtils.ts`).
  - [`web/src/pages/ModerationPage.tsx`](../web/src/pages/ModerationPage.tsx) & [`web/src/components/NotificationsDropdown.tsx`](../web/src/components/NotificationsDropdown.tsx).

#### D. Authoring Studio, Profiles & Infrastructure
- **Frontend:**
  - [`web/src/pages/NoteStudioPage.tsx`](../web/src/pages/NoteStudioPage.tsx) + [`web/src/components/studio/`](../web/src/components/studio/) (`useNoteStudio.ts`, `studioDefaults.ts`, `StudioMetadataForm.tsx`, `StudioSectionsEditor.tsx`, `StudioQuizEditor.tsx`, `StudioPreviewPanels.tsx`, `StudioDeleteModal.tsx`).
  - [`web/src/pages/ProfilePage.tsx`](../web/src/pages/ProfilePage.tsx), [`web/src/pages/SettingsPage.tsx`](../web/src/pages/SettingsPage.tsx), [`web/src/components/StudentProfileModal.tsx`](../web/src/components/StudentProfileModal.tsx), [`web/src/components/Sidebar.tsx`](../web/src/components/Sidebar.tsx), [`web/src/services/userService.ts`](../web/src/services/userService.ts), [`web/src/components/ErrorBoundary.tsx`](../web/src/components/ErrorBoundary.tsx).
- **Backend Infrastructure:** [`api/core/upstash.py`](../api/core/upstash.py) & [`api/core/rate_limiter.py`](../api/core/rate_limiter.py) (atomic Upstash Lua `EVAL` script with thread-safe in-memory dev fallback).

---

### Phase 5: Read the Tests as Executable Specifications
1. [`tests/conftest.py`](../tests/conftest.py) — Ephemeral RS256 keys and `InMemoryStore` test isolation (opt into live DB via `RUN_LIVE_DB_TESTS`).
2. [`tests/test_architecture_improvements.py`](../tests/test_architecture_improvements.py) — Dynamic curriculum bounds, schema normalization, moderation pipeline, fail-closed prod invariants (`lifespan` / `get_db_or_fail`), atomic Lua `EVAL` rate limiter.
3. [`tests/test_api_auth_bookmarks.py`](../tests/test_api_auth_bookmarks.py) — OAuth nonce enforcement & replay protection, atomic concurrent refresh rotation, account deletion/anonymization, CSRF, Redis fail-closed `503`.
4. [`tests/test_notes_api.py`](../tests/test_notes_api.py), [`tests/test_comments.py`](../tests/test_comments.py), [`tests/test_scratchpad.py`](../tests/test_scratchpad.py) — Note gating across all endpoints, server-side quiz grading, cross-note reply rejection, scratchpad CSRF.
5. [`web/src/test/components.test.tsx`](../web/src/test/components.test.tsx), [`web/src/test/quizSectionMath.test.tsx`](../web/src/test/quizSectionMath.test.tsx), [`web/src/test/quizMarkdown.test.tsx`](../web/src/test/quizMarkdown.test.tsx) — Frontend Vitest suite.

```bash
npm run test:api   # Backend pytest suite (62 tests)
npm run test:web   # Frontend Vitest suite (17 tests)
```

---

## 3. Three Hands-On Walkthroughs to Cement Understanding

1. **Trace Silent Session Restore & Nonce Login:**
   - Sign in on `/login`. In DevTools **Network**, watch `AuthContext` restore sessions via `POST /api/auth/refresh` on hard reload (obtaining a fresh `csrf_token` for `apiClient.ts`), and inspect `GET /api/auth/nonce` when initializing Google Sign-In.
2. **Test Server-Side Term Access Gating:**
   - Compare a Year 1 student email vs. Year 2 email across `/api/notes`, `/api/notes/{id}/comments`, `/api/notes/{id}/quiz/attempt`, `/api/notes/{id}/scratchpad`, and `/api/bookmarks/{id}` via [`api/core/dependencies.py`](../api/core/dependencies.py).
3. **Trace Comment Quarantine -> Moderation -> Notification:**
   - Post a comment triggering `SpamHeuristicProvider` (`api/core/moderation_providers.py`), resolve it in `/moderation` (`ModerationPage.tsx`), and inspect the resulting update in `NotificationsDropdown.tsx`.

---

## 4. Quick "Where Is X?" Reference

| Feature / Concern | Frontend (`web/src/`) | Backend (`api/`) |
| :--- | :--- | :--- |
| Routes & global search | `App.tsx`, `components/ErrorBoundary.tsx` | `index.py` |
| Login, GIS nonce, JWT, CSRF, batch math | `components/GoogleSignInButton.tsx`, `context/AuthContext.tsx`, `services/apiClient.ts` | `routes/auth.py`, `core/security.py`, `core/dependencies.py` |
| Note gating & curriculum config | `services/curriculumService.ts`, `pages/TermsPage.tsx` | `core/config.py`, `core/dependencies.py` (`require_note_access`), `index.py` |
| Notes, Markdown, quizzes & bookmarks | `pages/ReaderPage.tsx`, `components/QuizSection.tsx`, `components/quiz/*`, `context/BookmarkContext.tsx` | `routes/notes.py`, `routes/quizzes.py` (`_grade_quiz_attempt`), `schemas/note.py` |
| Scratchpad & Note Studio | `components/Scratchpad.tsx`, `pages/NoteStudioPage.tsx`, `components/studio/*` | `routes/scratchpad.py`, `routes/notes.py` |
| Comments, moderation & notifications | `components/CommentSection.tsx`, `components/comments/*`, `pages/ModerationPage.tsx` | `routes/comments.py`, `routes/moderation.py`, `routes/notifications.py`, `core/moderation_providers.py` |
| Storage, seeding & rate limiting | — | `repositories/mongo/*`, `repositories/memory.py`, `core/in_memory_store.py`, `core/seeder.py`, `core/rate_limiter.py`, `core/upstash.py` |
