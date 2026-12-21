# SST Study Platform — Refactor Architecture & Audit Blueprint

**Branch:** `refactor/platform-v2` (branched from `main` at `13129a6`)  
**Status:** Phase 1 — Audit and Architecture (Baseline)  
**Pilot Lecture Selected:** `cn-t5-l06` (*Shortest Path Routing — Dijkstra, Bellman-Ford & Minimum Spanning Tree*)

This document captures the verified repository audit, shared-module dependency map, Scratchpad removal blueprint, and target architecture for transforming SST Study Platform into an HTML-first interactive learning platform with a W3C-inspired annotation system and searchable Library—without AI placeholders and with strict incremental lecture migration.

---

## 1. Current Repository Audit & Dependency Map

### 1.1 Backend Architecture (`api/`)

- **Entrypoint:** `api/index.py`
  - **Lifespan:** Validates `settings.validate_production_invariants()`. In production, verifies MongoDB connectivity (fails closed) and skips runtime index DDL/seeding. In development, runs `_init_dev_startup()` (indexes + fixture seeding or in-memory seeding).
  - **Middleware:** `EnvironmentAwareCORSMiddleware` (strict `APP_ORIGIN` in production; localhost ports in dev) and `request_context_logging_middleware` (`X-Request-ID`, conditional `Server-Timing` via `api/core/timing.py`, zero-PII structured JSON access log).
  - **Root Endpoints:** `GET /api/health`, `GET /api/health/ready` (MongoDB + approved catalogue + Upstash Redis), `GET /api/curriculum/config`, plus legacy shims `GET /data/notes-index.json` and `GET /data/notes/{note_id}.json`.
  - **Mounted Routers:** `auth_router`, `notes_router` (`/api/notes`), `comments_router`, `quizzes_router`, `scratchpad_router`, `moderation_router` (`/api/moderation`), `notifications_router` (`/api/notifications`).
- **Core (`api/core/`):** `collections.py`, `config.py`, `database.py`, `dependencies.py`, `in_memory_store.py`, `moderation_providers.py`, `rate_limiter.py`, `security.py`, `seeder.py`, `timing.py`, `upstash.py`.
- **Repositories (`api/repositories/`):**
  - Protocols & `RepositoryBundle` in `api/repositories/base.py`: `users`, `bookmarks`, `notes`, `comments`, `notifications`, `quizzes`, `scratchpads`.
  - Factory `get_repositories()` in `api/repositories/__init__.py` delegates to `build_mongo_repositories(db)` (`api/repositories/mongo/__init__.py`) or `build_in_memory_repositories(in_memory_store)` (`api/repositories/memory.py`).
  - Mongo implementations: `mongo/common.py`, `mongo/community.py`, `mongo/content.py`, `mongo/users.py`, `mongo/workspace.py`.
- **Routes (`api/routes/`) & Schemas (`api/schemas/`):** `auth`, `comments`, `moderation`, `notes`, `notifications`, `quizzes`, `scratchpad`.

#### Security & Observability Invariants to Preserve

1. **Authentication:** Google OAuth + one-time 48-hex nonce (`GET /api/auth/nonce` -> `POST /api/auth/google`), RS256 access JWT (`15m`, HttpOnly `access_token` cookie or `Authorization: Bearer`) + rotating 64-hex refresh token (`7d`, SHA-256 hashed in `sessions`). Dev mock login (`mock:<email>`) is strictly gated by `is_dev_mock_login_allowed()`.
2. **CSRF:** Session-bound synchronizer token (`X-CSRF-Token` + `Origin` check + mandatory `token_sub == caller_sub`) on every mutating route.
3. **RBAC & Term Access:** `get_current_student` reads live `users` doc for `status` and `role` (`SPECIAL_EMAILS` forced to `admin`). `require_note_access` and concurrent `authenticate_and_require_note_access` (using `_DB_READ_EXECUTOR`) enforce `404` missing note, `403` `term_number > max_allowed_term`, and `403` `approval_status != "approved"` for non-staff.
4. **Rate Limiting:** Atomic Redis Lua ZSET sliding-window via Upstash REST (in-memory fallback in dev; fail-closed `503` in prod).
5. **Server-Timing:** Thread-safe granular timings (`db_user`, `db_note`, `db_wait`, `auth_work`, `ser`, `app`, `total`), gated in production via `ENABLE_SERVER_TIMING` / `SERVER_TIMING_DEBUG_TOKEN` (`hmac.compare_digest`).

#### MongoDB Collections & Indexes (`api/core/collections.py`, `api/core/database.py`)

| Collection | Indexes in `ensure_mongo_indexes` | Notes |
|---|---|---|
| `users` | `google_sub_id` (unique), `username` (unique, sparse) | User profiles, roles, batch metadata |
| `sessions` | `refresh_token_hash` (unique), `expires_at` (TTL `0`) | Refresh token rotation |
| `bookmarks` | `(user_id, note_id)` (unique), `(user_id, created_at desc)` | User bookmarks |
| `comments` | `(note_id, created_at desc)`, `(note_id, score desc, created_at desc)`, `(note_id, parent_id, score desc, created_at desc, _id desc)`, `(note_id, parent_id, created_at desc, _id desc)`, `(user_id, status, created_at desc)` | Threaded Q&A + moderation state |
| `scratchpads` | `(user_id, note_id)` (unique) | **To be removed in Phase 2** |
| `quiz_attempts` | `(user_id, note_id)` (unique) | Per-user server-graded attempts |
| `notes` | `note_id` (unique), `(approval_status, term_number, subject_code)` | Lecture metadata + legacy JSON / HTML package pointer |
| `notifications` | *(none explicit)* | Reply, quarantine, and moderation resolution alerts |
| `moderation_logs` | *(none explicit)* | Moderation resolutions + Note Studio CRUD audit logs |
| `nonces` | `nonce` (unique), `created_at` (TTL `300`) | OAuth login nonces |
| `csrf_tokens` | `token` (unique), `expires_at` (TTL `0`) | Session-bound CSRF tokens |

---

### 1.2 Frontend Architecture (`web/`)

- **Toolchain:** Vite `^6.1.0`, React `^19.0.0`, TypeScript `^5.7.3` (`strict: true`), Tailwind CSS `^3.4.19` (`darkMode: ['class']`), Vitest `^5.0.3` + Testing Library, Playwright `^1.65.2`, npm lockfile (`web/package-lock.json`). CI runs on Node 22.
- **Entrypoint & Providers (`web/src/main.tsx`):** `StrictMode` -> `BrowserRouter` -> `ThemeProvider` -> `AuthProvider` -> `BookmarkProvider` -> `App` + Sonner `<Toaster>`.
- **Routes (`web/src/App.tsx`):** Lazy-loaded `LoginPage`, `TermsPage` (`/terms`, currently serving as landing hub), `ReaderPage` (`/term/:termId/:subjectCode/:noteId`), `NoteRedirector` (`/read/:noteId`), `BookmarksPage`, `SettingsPage`, `ProfilePage`, `ModerationPage`, `NoteStudioPage`.
- **Services (`web/src/services/`):** `apiClient.ts` (CSRF + 401/403 refresh retry), `curriculumService.ts`, `notesService.ts` (principal-scoped 60s cache), `userService.ts` (60s cache), `workspaceService.ts` (Scratchpad cache/CRUD + Notifications API).
- **Theming & Visual Debt Found:**
  - `web/src/types/note.ts` exports an unused legacy `Theme` union (`'oled-slate' | 'minimalist-midnight' | 'clean-light'`) conflicting with `ThemeContext` (`'dark' | 'light' | 'system'`).
  - `MarkdownViewer.tsx` and `CommentMedia.tsx` hardcode dark code blocks (`bg-[#0f172a]` + `vscDarkPlus`) in light mode.
  - Dark-only utility classes lacking light-mode pairs exist in `NoteSkeleton.tsx` (`bg-white/10`), `QuizMarkdown.tsx` (`bg-white/[0.06] text-amber-300`), `ReaderPage.tsx` (`text-zinc-100` on error/empty headings), and `GoogleSignInButton.tsx` (`var(--accent-rose)`, undefined in `index.css`).
  - `web/index.html` loads KaTeX CSS from `cdn.jsdelivr.net` and Google Fonts from `fonts.googleapis.com`; `web/public/` is empty despite `/vite.svg` reference.
- **AI References Confirmed:**
  - Zero student-facing AI placeholders, tabs, or "Ask AI" controls exist.
  - `OpenAIModerationProvider` (`api/core/moderation_providers.py`) is an active comment toxicity filter; in `ModerationPage.tsx`, UI labels currently say `"AI Quarantined"` and will be relabeled to `"Auto-Quarantined"` in the UI refactor while keeping the backend moderation pipeline intact.
  - `Scratchpad.tsx` contains copy referencing pasting AI explanations from Gemini/ChatGPT—removed alongside Scratchpad in Phase 2.

---

### 1.3 Critical Shared-Module Dependency Map

Before removing or refactoring any module, the following cross-feature couplings must be respected:

```text
api/repositories/mongo/workspace.py
  ├── _MongoQuizzesRepo         <-- PRESERVE (Quizzes + Profile stats)
  └── _MongoScratchpadsRepo     <-- REMOVE in Phase 2

web/src/services/workspaceService.ts
  ├── fetchNotifications / markNotificationRead / markAllNotificationsRead
  │                             <-- PRESERVE (extract to notificationsService.ts)
  └── fetchScratchpad* / saveScratchpad / setWorkspaceCacheScope
                                <-- REMOVE in Phase 2

api/repositories/mongo/users.py (delete_cascade) & api/core/in_memory_store.py (delete_user)
  ├── bookmarks, quiz_attempts, notifications, sessions, comments, moderation_logs <-- PRESERVE
  └── scratchpads deletion      <-- REMOVE in Phase 2

api/routes/notes.py (Note Studio CRUD)
  └── calls repos.comments.add_audit_log(...) -> moderation_logs (shared with ModerationPage)

api/routes/auth.py
  ├── /api/users/me, /api/users/{username}/profile (aggregates comments + quiz_attempts)
  └── /api/bookmarks/* (uses mongo/content.py & require_note_access)
```

---

## 2. Exhaustive Scratchpad Removal Map & Data Cleanup Plan (Phase 2 Blueprint)

### 2.1 Backend Removal Checklist

- **Delete files:**
  - `api/routes/scratchpad.py`
  - `api/schemas/scratchpad.py`
  - `tests/test_scratchpad.py`
- **Edit shared files (preserving all unrelated features):**
  - `api/index.py`: remove `scratchpad_router` import and `app.include_router(scratchpad_router)`.
  - `api/routes/__init__.py`: remove `scratchpad_router` export.
  - `api/schemas/__init__.py`: remove `UpdateScratchpadRequest`, `PrivateNoteDocument`, `ScratchpadResponse`, `ScratchpadSummaryResponse`.
  - `api/core/collections.py`: remove `SCRATCHPADS = "scratchpads"`.
  - `api/core/database.py`: remove `db[Collections.SCRATCHPADS].create_index(...)`.
  - `api/core/in_memory_store.py`: remove `self.scratchpads`, `delete_user` scratchpad cleanup, and `get_scratchpad` / `save_scratchpad` / `get_scratchpad_summary` (preserve `notifications` and `quiz_attempts`).
  - `api/repositories/base.py`: remove `ScratchpadsRepository` protocol and `RepositoryBundle.scratchpads` field; update `delete_cascade` docstring.
  - `api/repositories/memory.py`: remove `_InMemoryScratchpadsRepo` and `scratchpads=...` wiring in `build_in_memory_repositories`.
  - `api/repositories/mongo/workspace.py`: remove `_MongoScratchpadsRepo` ONLY; keep `_MongoQuizzesRepo` intact (or rename module cleanly in a later pass if desired, keeping imports consistent).
  - `api/repositories/mongo/__init__.py`: remove `_MongoScratchpadsRepo` import/wiring/export; keep `_MongoQuizzesRepo`.
  - `api/repositories/mongo/users.py`: remove `self._db[Collections.SCRATCHPADS].delete_many(...)` from `delete_cascade`.
- **Update shared tests & scripts:**
  - `tests/test_api_auth_bookmarks.py`: remove scratchpad setup/assertions from account-deletion cascade test while keeping bookmarks, quiz attempts, notifications, and comments cascade assertions.
  - `tests/test_architecture_improvements.py`: remove `save_scratchpad` async check and `scratchpads=...` arg from `RepositoryBundle(...)`.
  - `tests/test_notes_api.py`: remove `scratchpads=...` arg and migrate metadata-only / concurrent auth test probes to `GET /api/notes/{note_id}/quiz/attempt` or `PUT /api/bookmarks/{note_id}` (or a dedicated lightweight endpoint).
  - `tests/test_server_timing.py`: probe `GET /api/notes/cn-t5-l02` / `GET /api/notes/cn-t5-l02/comments` / `GET /api/notes/cn-t5-l02/quiz/attempt` instead of `/scratchpad`.
  - `tests/integration/test_mongo_integration.py`: remove `repos.scratchpads` calls from `test_mongo_notes_workspace_and_profile_stats_persistence`, keeping bookmarks, quiz attempts, and profile stats.
  - `scripts/smoke_prod.py`: remove the `/scratchpad` smoke step.

### 2.2 Frontend Removal Checklist

- **Delete files:**
  - `web/src/components/Scratchpad.tsx`
  - `web/src/types/scratchpad.ts`
- **Refactor / edit shared files:**
  - `web/src/services/notificationsService.ts` (new): extract `fetchNotifications`, `markNotificationRead`, `markAllNotificationsRead` from `workspaceService.ts`, then delete `web/src/services/workspaceService.ts`.
  - `web/src/components/NotificationsDropdown.tsx`: import from `@/services/notificationsService`.
  - `web/src/context/AuthContext.tsx`: remove `setWorkspaceCacheScope` import and call.
  - `web/src/components/RightSidebar.tsx`: remove `Scratchpad`, `fetchScratchpadSummary`, `PenLine`, `My Notes` tab, expand width logic, and dot indicator; retain clean TOC panel (ready for Phase 7 Highlights/Annotations tab).
  - `web/src/components/Sidebar.tsx`: remove `fetchScratchpadSummary`, `scratchpadNoteIds`, and `PenLine` badge; retain term switcher, search filter, and bookmark icons.
  - `web/src/pages/ReaderPage.tsx` & `web/src/App.tsx`: update comments mentioning Scratchpad.
  - `web/src/test/reliabilityFixes.test.tsx`: remove Scratchpad-specific tests and `workspaceService` mocks while preserving Reader, Comment, and Quiz reliability tests.
  - `web/e2e/app.spec.ts`: remove test #4 (`Scratchpad autosave, navigate away, and recovery`) while keeping all other E2E tests.

### 2.3 One-Time MongoDB Cleanup Script (`scripts/cleanup_scratchpads.py`)

- **Default mode (`--dry-run` implicit):** Connects via `MONGODB_URI`, counts documents in `scratchpads`, prints backup command (`mongodump --uri="$MONGODB_URI" --collection=scratchpads --out=./backup-scratchpads`), and exits `0` without mutating anything.
- **Destructive execution:** Requires explicit `--confirm-drop` (drops `scratchpads` collection) or `--confirm-delete-docs` (deletes documents only). Never imported or invoked by `api/index.py` or `scripts/seed_db.py`.

---

## 3. Legacy Lecture Inventory & Dual-Format Compatibility Model

### 3.1 Verified Fixture Inventory (`content/fixtures/`)

- **Total:** 31 JSON fixtures (`schema_version: 1`, `approval_status: "approved"`), 0 DSA fixtures, 0 standalone quiz files (quizzes are embedded inside each note's `"quiz"` field).
- **Term 3 (3 stub lectures, 0 quiz Qs):** `cml-lecture-01-linear-regression` (137w), `cn-lecture-01-introduction` (320w), `cn-lecture-02-packet-switching` (182w).
- **Term 5 — CML (15 lectures, 25 quiz Qs each = 375 Qs):** `cml-t5-l01` through `cml-t5-l15` (2,889–5,011w each).
- **Term 5 — CN (13 lectures, 25 quiz Qs each = 325 Qs):** `cn-t5-l01` through `cn-t5-l13` (2,932–5,181w each).

### 3.2 Dual-Format `notes` Metadata Model

Existing JSON/Markdown lectures continue functioning via `MarkdownViewer` until individually migrated and approved. MongoDB `notes` documents support an explicit discriminator:

```json
{
  "schema_version": 2,
  "note_id": "cn-t5-l06",
  "term": "Term 5",
  "term_number": 5,
  "subject_code": "CN",
  "topic_title": "Shortest Path Routing - Dijkstra, Bellman-Ford & Minimum Spanning Tree (MST)",
  "tags": ["Routing", "Dijkstra", "Bellman-Ford", "MST"],
  "approval_status": "approved",
  "content_format": "html_package",
  "html_package": {
    "current_version": 1,
    "storage_prefix": "lectures/cn-t5-l06/versions/1",
    "entry_file": "index.html",
    "content_checksum": "sha256:...",
    "bridge_protocol_version": 1,
    "published_at": "2026-12-03T00:00:00Z",
    "published_by": "admin@sst.scaler.com",
    "versions": [
      {
        "version": 1,
        "checksum": "sha256:...",
        "storage_prefix": "lectures/cn-t5-l06/versions/1",
        "bridge_protocol_version": 1,
        "status": "published",
        "created_at": "2026-12-03T00:00:00Z",
        "created_by": "admin@sst.scaler.com"
      }
    ]
  },
  "quiz": { "...": "preserved server-side graded quiz schema" },
  "last_updated": "2026-12-03T00:00:00Z"
}
```

- **Backward compatibility:** Documents without `content_format` default to `"legacy_json"` in schema normalization.
- **No large HTML in MongoDB:** Only metadata, version history, checksums, and storage pointers live in `notes`.
- **Reader dispatch:** `ReaderPage` checks `note.content_format === "html_package"`; if so, requests a short-lived capability URL and renders `<IsolatedLectureFrame />`; otherwise renders the legacy `MarkdownViewer`.

---

## 4. Reproducible HTML-First Local Authoring Toolchain (Phase 4 Blueprint)

### 4.1 Directory Layout

```text
content/
├── templates/
│   ├── basic/
│   └── interactive/
├── lectures/
│   └── cn-t5-l06/
│       ├── lecture.json         # metadata: note_id, title, subject_code, term, tags, bridge_version
│       ├── index.html           # semantic HTML contract root
│       ├── src/
│       │   ├── main.ts
│       │   └── styles.css
│       ├── public/
│       │   └── assets/
│       └── README.md
└── fixtures/                    # preserved legacy JSON fixtures (31 files)

packages/
└── lecture-bridge/              # platform-maintained, versioned bridge client & protocol types

scripts/
└── lectures/                    # CLI: new, dev, validate, build, preview, publish

docs/
└── lectures/                    # README, LOCAL_DEVELOPMENT, AUTHORING_GUIDELINES, HTML_CONTRACT,
                                 # LECTURE_BRIDGE, ANNOTATIONS, BUILD_AND_PUBLISH, EXAMPLES
```

### 4.2 Shared Toolchain & Commands

- **Single shared dependency tree:** Pin Node (`>=22` in root `package.json` `engines`) and use the repository's `npm` lockfile (`web/package-lock.json` or root workspace lockfile if hoisted) so individual lectures never maintain separate `node_modules` or unpinned versions.
- **Root `package.json` commands:**
  - `npm run lecture:new -- --id <note_id> [--template basic|interactive]`
  - `npm run lecture:dev -- --id <note_id>` (serves on isolated local origin, e.g., `http://127.0.0.1:4173`, with HMR)
  - `npm run lecture:validate -- --id <note_id>` (verifies `lecture.json`, `data-sst-lecture-root`, unique `data-sst-section-id` and `data-sst-block-id`, relative asset paths, zero external unversioned CDN links, bridge import, and no forbidden patterns)
  - `npm run lecture:build -- --id <note_id>` (Vite library/MPA build with `base: './'`, deterministic filenames/manifest, SHA-256 checksums, zero random IDs or current timestamps in output)
  - `npm run lecture:preview -- --id <note_id>` (serves built `dist/` through the local isolated content-origin gateway)
  - `npm run lecture:publish -- --id <note_id> [--version N]` (builds, validates, uploads immutable version to configured storage adapter, and registers version in MongoDB via CLI/API)

---

## 5. Versioned Object Storage & Protected Content Delivery (Phase 5 Blueprint)

### 5.1 Storage Abstraction (`api/storage/`)

- **`ContentStorageAdapter` protocol:** `put_object`, `get_object`, `head_object`, `list_prefix`, `exists`.
- **`LocalFilesystemStorage`:** Default in dev/tests (`LECTURE_STORAGE_LOCAL_DIR`, default `.local_storage/lectures`). Rejects path traversal (`..`, absolute paths, null bytes). No cloud credentials needed locally.
- **`S3CompatibleStorage`:** Optional S3/R2 adapter (`LECTURE_STORAGE_BACKEND=s3`) using a pooled `requests.Session` (`pool_connections=10`, `pool_maxsize=20`), explicit per-attempt re-signed retries on `GET`/`HEAD` for transient `429`/`5xx`, split connect/read timeouts, `allow_redirects=False`, and `list_prefix` pagination token-cycle protection. *(Default production lecture storage is Cloudflare Workers Static Assets `env.ASSETS`, requiring zero R2/S3 credentials.)*
- **Immutable Version Layout:**
  ```text
  lectures/{note_id}/versions/{version}/
    ├── index.html
    ├── manifest.json    # file list + per-file SHA-256 + total bundle checksum
    └── assets/...
  ```
  Publishing increments `version` monotonically (`1, 2, 3...`) and never overwrites prior versions. Rollback updates `html_package.current_version` in MongoDB without deleting any stored artifacts.

### 5.2 Protected Delivery & Prefix-Scoped Capability

Because `<iframe sandbox="allow-scripts">` (without `allow-same-origin`) has an opaque `"null"` origin, browser cookies and `Authorization` headers cannot be relied upon inside the iframe for subresource requests (`./styles.css`, `./main.js`, `./assets/...`). Therefore, capability authorization is **path-embedded**:

1. Student opens an HTML lecture in the SST Reader.
2. React calls `POST /api/notes/{note_id}/content-session` (with normal app auth cookie + CSRF).
3. FastAPI verifies user status, `max_allowed_term`, and `approval_status` (or staff role), then mints a short-lived HMAC-SHA256 signed capability token (`exp`, `note_id`, `version`—no JWT, no cookies, no user PII) using `CONTENT_CAPABILITY_SECRET`.
4. FastAPI returns `{ entry_url: "{CONTENT_ORIGIN}/c/{token}/lectures/{note_id}/versions/{v}/index.html", expires_at, version }`.
5. The separate **content-origin gateway** (local Python/ASGI dev server on `http://127.0.0.1:8001` in dev; Cloudflare Worker with private R2 binding in production) receives requests to `/c/{token}/lectures/{note_id}/versions/{v}/{asset_path}`:
   - Verifies HMAC signature and `exp > now`.
   - Enforces `token.note_id == path.note_id` and `token.version == path.version`.
   - Canonicalizes `{asset_path}` and rejects traversal (`..`, `\`, control chars).
   - Serves `index.html` and all relative assets directly from private storage—zero FastAPI proxying and zero 403s on relative `./assets/...`.
6. **Gateway Response Headers:**
   - `Cache-Control: private, max-age=min(300, exp - nowSec)` on `200` (and `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` on all `403`/`404`/`405`/`500` error responses, plus `Allow: GET, HEAD, OPTIONS` on `405`).
   - `X-Content-Type-Options: nosniff`
   - `Referrer-Policy: no-referrer`
   - Prefix-scoped CSP with `new URL(APP_ORIGIN)` validation before embedding `frame-ancestors`:
     `default-src {CONTENT_ORIGIN}/c/{token}/lectures/{note_id}/versions/{v}/; script-src {CONTENT_ORIGIN}/c/{token}/lectures/{note_id}/versions/{v}/; style-src {CONTENT_ORIGIN}/c/{token}/lectures/{note_id}/versions/{v}/ 'unsafe-inline'; img-src {CONTENT_ORIGIN}/c/{token}/lectures/{note_id}/versions/{v}/ data: blob:; font-src {CONTENT_ORIGIN}/c/{token}/lectures/{note_id}/versions/{v}/ data:; connect-src 'none'; object-src 'none'; base-uri 'self'; form-action 'none'; frame-ancestors {APP_ORIGIN};`

---

## 6. Sandbox Isolation & Lecture Bridge Protocol v1

- **Iframe Sandbox:** `<iframe sandbox="allow-scripts" referrerpolicy="no-referrer" src={entryUrl} />` hosted on `CONTENT_ORIGIN` (different origin from `APP_ORIGIN`).
  - Explicitly withheld: `allow-same-origin`, `allow-top-navigation`, `allow-popups`, `allow-forms`, `allow-downloads`, `allow-modals`.
- **Handshake:** Parent sends `{ type: 'sst:bridge:init', protocolVersion: 1, theme, settings }` with a transferred `MessageChannel` `port2` after verifying `event.source === iframeRef.current?.contentWindow` (with a 15-second ready timeout and `visibilitychange` expiration recovery). Subsequent communication flows exclusively over the private `MessageChannel` port, with highlight restoration chunked into `<= 24 KB` `append` batches.
- **Validation:** Every incoming message checks schema, allowed `type`, `protocolVersion === 1`, and payload byte/length caps (`<= 32 KB`). Bridge messages never carry auth tokens or grant backend mutation privileges.
- **Message Types:**
  - **Lecture -> Parent:** `ready`, `toc`, `selection` (`selectedText`, `prefix`, `suffix`, `sectionId`, `blockId`, `startOffset`, `endOffset`, `rect`), `highlight_click` (`annotationId`, `rect`), `highlight_hover`, `highlight_hover_end`, `reading_position` (`sectionId`, `scrollRatio`), `scroll_request`, `interaction` (UI telemetry/state), `highlights_restored`, `error`, `resize`.
  - **Parent -> Lecture:** `init`, `restore_highlights` (`highlights[]`, `append?`), `navigate_section` (`sectionId`), `jump_annotation` (`annotationId`), `request_outline`, `set_theme` (`light|dark`), `set_reader_settings` (`fontScale`, `reducedMotion`).

---

## 7. Annotation & Global Library Design (Phases 7–8 Blueprint)

- **Collections (`api/core/collections.py`):**
  - `annotations`: indexed on `(user_id, lecture_id, created_at desc)`, `(user_id, created_at desc)`, `(user_id, collection_id, created_at desc)`, `(user_id, lecture_id, status)`.
  - `annotation_collections`: indexed on `(user_id, name)` (unique).
- **W3C-Inspired Anchoring:** Stores `section_id`, `block_id`, `selected_text`, `prefix` (up to 64 chars), `suffix` (up to 64 chars), `start_offset`, `end_offset`, `content_version`, `source_type` (`"html_package"` | `"legacy_json"`), `color` (`yellow` | `blue` | `green` | `pink`), `note`, `tags[]`, `collection_id`, `status` (`"anchored"` | `"detached"`).
- **Conservative Restoration:** Matches by `block_id` + exact `selected_text` + `prefix`/`suffix` disambiguation. If content changed and no unambiguous match exists, marks annotation `detached` without ever attaching to unrelated text.
- **Security:** `user_id` derived strictly server-side; CSRF required on all mutations; lecture access checked via `require_note_access(..., metadata_only=True)`; rate-limited; paginated `GET /api/annotations` with search/filter by term, subject, lecture, color, tag, collection, and status.
- **Account Deletion:** `delete_cascade` updated in Phase 7 to purge `annotations` and `annotation_collections` for the deleted user.

---

## 8. Frontend Architecture, Design System & Navigation (Phases 3 & 9 Blueprint)

- **Design System:** Neutral warm light theme + graphite dark theme, restrained blue accent, `Inter` + `JetBrains Mono`, subtle 1px borders, minimal shadows, `prefers-reduced-motion` support. Fix all light-mode contrast debt (`NoteSkeleton`, `QuizMarkdown`, `ReaderPage`, code blocks).
- **State Management:** Adopt **TanStack Query v5** for server state (`notesIndex`, `noteDetail`, `annotations`, `collections`, `bookmarks`, `notifications`, `moderationQueue`, `publicProfile`) with principal-scoped query keys (`[scopeKey, ...]`) cleared atomically on logout/account switch. Keep React Context for `ThemeContext` and `AuthContext`, and local state for Reader UI & `MessageChannel` bridge state. No Redux/Zustand.
- **Global Navigation:**
  - **Main:** `Home` (`/`), `Courses` (`/courses`), `Practice` (`/practice`), `Library` (`/library`), `Discussions` (`/discussions`).
  - **Secondary:** `Profile` (`/profile/:username`), `Settings` (`/settings`).
  - **Role-Protected (`moderator`/`admin`):** `Note Studio` (`/studio`), `Moderation` (`/moderation`, relabeling `"AI Quarantined"` -> `"Auto-Quarantined"`).
- **Reader Three-Panel Layout:** Collapsible Left Panel (course/term/lecture tree + search), Center Panel (metadata header, Prev/Next, Bookmark, Focus mode, isolated HTML lecture iframe or legacy fallback), Collapsible Right Panel (`Outline` | `Highlights` | selected annotation editor).

---

## 9. Single Pilot Lecture (`cn-t5-l06`) & Strict Migration Gate

- **Selected Pilot:** `cn-t5-l06` (*Shortest Path Routing - Dijkstra, Bellman-Ford & Minimum Spanning Tree*).
- **Why `cn-t5-l06`:** 3,476 words and 7 cohesive sections (shortest among rich Term 5 candidates), heavy reliance on static ASCII traces in the legacy JSON, and a high-leverage interactive **Graph Routing & Shortest Path Lab** (step-by-step MinHeap Dijkstra trace, Bellman-Ford negative-edge comparison, negative cycle detection, and Prim's MST) illuminating 5 of 7 sections.
- **Strict Gate:** All other 30 legacy fixtures remain untouched and functional via the legacy Reader. After Phase 6 validates `cn-t5-l06` end-to-end, all lecture conversions stop until explicit user approval.

---

## 10. Phased Execution Roadmap

| Phase | Scope | Key Verification Gate |
|---|---|---|
| **1. Audit & Architecture** | `refactor/platform-v2` branch, audit, `REFACTOR_ARCHITECTURE.md` | Baseline `ruff`, `pytest`, `tsc`, `vitest`, `vite build` |
| **2. Scratchpad Removal** | Remove Scratchpad backend/frontend/tests + add `scripts/cleanup_scratchpads.py` | Full backend/frontend tests pass; zero Scratchpad refs in app code; Notifications & Quizzes pass |
| **3. Design System & App Shell** | Tokens, light/dark themes, new navigation (`Home`, `Courses`, `Practice`, `Library`, `Discussions`), TanStack Query setup | `tsc`, Vitest, theme & responsive checks, build |
| **4. Lecture Toolchain** | `content/templates/{basic,interactive}`, `packages/lecture-bridge`, `scripts/lectures/*`, `docs/lectures/*` | Fresh scaffold, validate, deterministic build, preview tests |
| **5. Storage, Sandbox & Bridge** | `ContentStorageAdapter` (`local` + `s3`), versioning, signed capability gateway, `IsolatedLectureFrame`, Bridge v1, Studio publishing/rollback | Storage/traversal/capability tests, iframe sandbox isolation tests, bridge protocol tests |
| **6. Single Pilot Lecture** | Convert `cn-t5-l06` with interactive Graph Routing Lab; verify in local Reader | Full tests, local build/preview, end-to-end Reader + Bridge verification -> **HARD STOP FOR REVIEW** |
| **7. Annotation System** | `annotations` backend + indexes + selection toolbar + W3C-style anchoring + restoration + detached handling | Anchoring, ambiguity, version-change, user-isolation, CSRF, pagination tests |
| **8. Global Library** | Searchable Library (`Highlights`, `Notes`, `Bookmarks`, `Collections`), jump-to-passage, detached view | Frontend + API filter/pagination/collection tests |
| **9. Remaining App Redesign** | Redesign `Home`, `Courses`, `Practice`, `Discussions`, `Profile`, `Settings`, `Moderation`, `Note Studio` | Regression tests across Quiz, Discussions, Studio RBAC, Moderation, Account switching |
| **10. Production Readiness** | Security audit, performance benchmarks, accessibility, CI updates, full deployment docs (R2/S3, Worker, CORS, CSP, env vars, deploy order) | Full CI suite (`ruff`, `pytest`, Mongo/Redis integration, `tsc`, Vitest, `vite build`, Playwright E2E) |
| **11. Incremental Migrations** | Individual lectures only upon explicit user request | Per-lecture validation & Reader check |
