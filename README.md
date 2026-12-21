<div align="center">

<img src="docs/readme/hero.svg" alt="SST Study Platform — Structured CS and ML curriculum portal for Scaler School of Technology featuring 16-term gating, 31 tracked seed lectures, 700 quiz questions, interactive HTML lectures, Note Studio, and RS256 SSO." width="100%" />

[![CI - Build & Test Suite](https://github.com/its-shadow7/SST-Study-Platform/actions/workflows/ci.yml/badge.svg)](https://github.com/its-shadow7/SST-Study-Platform/actions/workflows/ci.yml)

Academic Study Portal for **Scaler School of Technology (SST)** · **React 19 + FastAPI + MongoDB Atlas**

[**Live Flow**](#one-study-session-live) · [**Product Tour**](#product-tour) · [**Modules**](#five-integrated-modules-one-curriculum-model) · [**Curriculum**](#current-curriculum--fixtures) · [**Architecture**](#system-architecture) · [**Security**](#rs256-authentication--term-gating) · [**API**](#data-model--rest-api-reference) · [**Quick Start**](#quick-start--configuration)

</div>

---

> **One verified workspace for every SST course, lecture note, practice quiz, and peer discussion.**
> Built for undergraduate computer science students at **Scaler School of Technology** — combining Google Workspace SSO, academic seniority term gating, a 3-panel Markdown/KaTeX & isolated interactive HTML lecture reader, personal highlights & annotation collections, server-graded topic quizzes, moderated threaded Q&A, and a live instructor **Note Studio**.

<p align="center">
  <img src="docs/images/platform-showcase.png" alt="3D showcase of SST Study Platform live views: Academic Terms Hub, 3-Panel Reader, Topic Quiz, and Note Studio Split Editor" width="100%" />
</p>

Instead of scattering lecture notes, formulas, code snippets, and practice problems across separate docs and drives, course instructors and admins publish structured, schema-validated lectures directly through **Note Studio** (or the HTML lecture release pipeline), while students browse unlocked terms tailored to their admission batch, highlight passages and organize personal annotations in **Library**, test themselves with server-graded quizzes, and discuss concepts in moderated threads.

---

## One Study Session, Live

<p align="center">
  <img src="docs/readme/study-flow.svg" alt="Animated walkthrough of a student study session: signing in with an @sst.scaler.com email unlocks Terms 1-8 for Year 2, reading Markdown/KaTeX or isolated HTML lectures with personal highlights and annotations, checking a server-graded Topic Quiz answer, and posting to a safety-screened discussion thread." width="100%" />
</p>

Every student action passes through server-side access verification: notes beyond a student's academic year or marked as `draft` are blocked (`403 Forbidden`), quiz answer keys are stripped from note payloads until checked, and every state-changing request is verified with RS256 JWTs, session-bound synchronizer CSRF tokens, and sliding-window rate limits.

---

## Product Tour

All screenshots below were captured from the **v1 build** running FastAPI + React 19 + Vite and are retained as legacy visual previews pending v2 UI recapture.

### Student Onboarding, Term Gating & 3-Panel Reading Workspace

| Institutional SSO Wall (`/login`) | Curriculum Hub (`/terms`) | 3-Panel Lecture Reader (`/term/...`) |
| :---: | :---: | :---: |
| <img src="docs/images/screen-login.png" alt="SST Study Platform Login Page with Google Workspace sign-in restricted to @sst.scaler.com and local dev bypass buttons" width="320" /> | <img src="docs/images/screen-terms.png" alt="Academic Terms Curriculum Hub showing Year 2 Batch '25 access for Terms 1-8 unlocked and Terms 9-16 locked" width="320" /> | <img src="docs/images/screen-reader.png" alt="3-Panel Reader with left subject tree, center Markdown and table lecture content, density toggle, and right On This Page outline" width="320" /> |
| Google Identity Services restricted to `@sst.scaler.com` (plus `SPECIAL_EMAILS` bypasses and local dev mock buttons). | Dynamic 16-term grid across 4 academic years; Year 2 (`Batch '25`) unlocks **Terms 1–8** and locks future terms. | Collapsible left course tree (`Zen Mode`), compact/comfortable spacing, KaTeX math, Prism code blocks, `Ctrl+K` search, and scrollspy TOC. |

### Practice Quizzes, Highlights & Profiles

| Server-Graded Topic Quiz (`?tab=quiz`) | Personal Annotations & Library (`/library`) | Public Student Profile (`/profile/:username`) |
| :---: | :---: | :---: |
| <img src="docs/images/screen-quiz.png" alt="Interactive Topic Quiz showing 1/1 Correct 100% progress ring, question grid 1-25, checked green option, and unlocked explanation" width="320" /> | *(Interactive HTML lecture highlighting, color-coded notes, tags, and collections)* | <img src="docs/images/screen-profile.png" alt="Public Student Profile displaying handle, Batch 2025, upvotes, Topic Quiz Mastery card, Academic Peer badge, and recent discussions" width="320" /> |
| Answer keys stay server-side; `PUT /quiz/attempt` grades checked items, unlocks explanations, and persists progress. | W3C-inspired passage anchoring over `@sst/lecture-bridge`, color-coded highlights, personal notes, tags, and user-owned collections. | Aggregates viewer-scoped discussion stats, earned reputation badges (`Academic Peer` → `Master Scholar`), and quiz accuracy. |

### Instructor Authoring & Moderation Workflows

| Note Studio Split Editor (`/studio/:noteId`) | Community Moderation Queue (`/moderation`) |
| :---: | :---: |
| <img src="docs/images/screen-studio.png" alt="Note Studio Split Editor showing lecture metadata and Markdown section editor on the left with live rendered preview on the right" width="460" /> | <img src="docs/images/screen-moderation.png" alt="Community Moderation Queue showing an Auto-Quarantined spam comment with flagged categories and Approve or Delete actions" width="460" /> |
| Staff (`moderator` / `admin`) workspace with **Split Editor**, **Full Preview**, raw **JSON** import/export, section reordering, quiz builder, **Save Draft**, and **Publish**. | Reviews automated spam/Auto-Quarantined and community-reported comments (`Approve & Publish` / `Delete & Redact`) with a chronological audit trail and user notifications. |

---

## Five Integrated Modules, One Curriculum Model

<p align="center">
  <img src="docs/readme/modules.svg" alt="Animated diagram showing one validated NoteDocument driving Curriculum Hub, 3-Panel Reader, Topic Quiz, Q&A & Mod Queue, and Note Studio, backed by MongoDB Atlas and InMemoryStore." width="100%" />
</p>

| Module | Frontend Routes & Views | Backend Routers & Core Capabilities |
| :--- | :--- | :--- |
| **Home & Curriculum Hub** | [`/`](web/src/features/dashboard/HomePage.tsx), [`/courses`](web/src/pages/TermsPage.tsx), [`/terms`](web/src/pages/TermsPage.tsx), [`/library`](web/src/features/library/LibraryPage.tsx), [`/bookmarks`](web/src/pages/BookmarksPage.tsx) | [`api/routes/notes.py`](api/routes/notes.py), [`api/routes/auth.py`](api/routes/auth.py), [`api/routes/annotations.py`](api/routes/annotations.py) — Dashboard shortcuts, dynamic 16-term grid, year/unlocked filters, optimistic bookmarking, personal annotations & collections library, and `Ctrl+K` spotlight search ([`SearchModal.tsx`](web/src/components/SearchModal.tsx)). |
| **3-Panel Reader & HTML Sandbox** | [`/term/:termId/:subjectCode/:noteId`](web/src/pages/ReaderPage.tsx), [`IsolatedLectureFrame.tsx`](web/src/features/lecture-bridge/IsolatedLectureFrame.tsx), [`/read/:noteId`](web/src/components/NoteRedirector.tsx) | [`api/routes/notes.py`](api/routes/notes.py), [`api/routes/content_delivery.py`](api/routes/content_delivery.py), [`api/routes/annotations.py`](api/routes/annotations.py) — Subject accordion, Zen Mode, Markdown + GFM + KaTeX + Prism highlighting, isolated `<iframe sandbox="allow-scripts">` HTML lectures delivered via capability-signed Cloudflare Workers Static Assets, and `@sst/lecture-bridge` passage highlighting. |
| **Topic Quiz Engine** | [`/practice`](web/src/features/practice/PracticePage.tsx), [`?tab=quiz`](web/src/components/QuizSection.tsx) | [`api/routes/quizzes.py`](api/routes/quizzes.py) — Strips `correctOptionIds`, `is_correct`, and `explanation` from student note reads (`StudentNoteResponse`); validates IDs and grades attempts server-side (`422` on tampering); tracks global quiz mastery stats. |
| **Discussions, Moderation & Alerts** | [`/discussions`](web/src/features/discussions/DiscussionsPage.tsx), [`CommentSection.tsx`](web/src/components/CommentSection.tsx), [`/moderation`](web/src/pages/ModerationPage.tsx), [`NotificationsDropdown.tsx`](web/src/components/NotificationsDropdown.tsx) | [`api/routes/comments.py`](api/routes/comments.py), [`api/routes/moderation.py`](api/routes/moderation.py), [`api/routes/notifications.py`](api/routes/notifications.py) — Cursor-paginated threads & bounded replies, viewer-scoped `PublicCommentResponse` (`user_vote`), `ModerationCommentResponse` for staff, XSS sanitization (with `<img>` tags stripped), spam heuristics + optional OpenAI Moderation (`OPENAI_MODERATION_ENABLED`, `MODERATION_UNAVAILABLE_POLICY` = `quarantine` \| `allow_heuristics_only`), velocity auto-quarantine (`5` reports / `2h`), audit logs, and alerts. |
| **Note Studio & Profiles** | [`/studio`](web/src/pages/NoteStudioPage.tsx), [`/profile/:username`](web/src/pages/ProfilePage.tsx), [`/settings`](web/src/pages/SettingsPage.tsx) | [`api/routes/notes.py`](api/routes/notes.py), [`api/routes/auth.py`](api/routes/auth.py) — Split Markdown/LaTeX/Quiz editor (`learning_objectives`, `key_takeaways`, quiz `type`/`difficulty`/`subtopic`), draft/publish lifecycle, JSON import/export, theme switcher (`Light` / `Dark` / `System`), reputation badges, and staged cascade account deletion with `recover-pending-deletions` cron reconciliation. |

---

## Current Curriculum & Fixtures

Courses are grouped dynamically from validated **Schema v1 / v2** [`NoteDocument`](api/schemas/note.py) records using `term`, `term_number`, `subject_code`, and `approval_status` (`"approved"` or `"draft"`). While the platform curriculum grid supports **16 terms across 4 academic years**, the tracked JSON fixtures in [`content/fixtures/`](content/fixtures/) currently populate **2 of 16 terms** (**Term 3**: 3 stub lectures with 0 quiz questions; **Term 5**: 28 full lectures with **700** quiz questions; **14 terms have no tracked fixtures**). Interactive HTML lecture packages are maintained separately in private, gitignored content storage (`content/lectures/`, `content/published/`) and served via Cloudflare Workers Static Assets:

| Term | Subject Code | Lectures Seeded | Practice Quiz Questions | Topics Covered |
| :--- | :--- | :---: | :---: | :--- |
| **Term 3** | `CML` | 1 | — | Linear Regression & Gradient Descent Optimization |
| **Term 3** | `CN` | 2 | — | Introduction to Computer Networks & Network Core; Packet Switching & Layered Architecture (OSI / TCP/IP) |
| **Term 5** | `CML` | 15 | 375 (`25` / lecture) | Classical ML Foundations, Feature Pipelines, OLS & Normal Equations, Residual Diagnostics, Gradient Descent, Polynomial Regression & Bias-Variance, Regularization & CV, Logistic Regression, k-NN, Decision Trees & Pruning, Bagging/Random Forests, Boosting/XGBoost, K-Means & Hierarchical Clustering, PCA |
| **Term 5** | `CN` | 13 | 325 (`25` / lecture) | Network Core & Delays, Data Link & Packets, IPv4 Subnetting & CIDR, VLSM & IPv6, Graph Theory (BFS/DFS), Dijkstra/Bellman-Ford/MST, Routing vs Forwarding & LPM, RIP/OSPF/BGP, DNS & HTTP, TCP Reliability & Sockets, NAT/PAT & DHCP, 7-Layer Diagnostics, End-to-End Web Journey |
| **Total** | **2 Subjects** | **31 Lectures** | **700 Questions** | Extensible anytime at runtime via **Note Studio** (`/studio`) or `scripts/seed_db.py` |

---

## System Architecture

The backend enforces four core architectural invariants:
1. **Repository Protocol Abstraction ([`api/repositories/base.py`](api/repositories/base.py)):** Route handlers never query PyMongo or `InMemoryStore` directly—all data access passes through `RepositoryBundle` (backed by [`api/repositories/mongo/`](api/repositories/mongo/) in production or [`api/repositories/memory.py`](api/repositories/memory.py) for local dev/testing).
2. **Fail-Closed Production Invariants & Readiness ([`api/core/config.py`](api/core/config.py), [`api/index.py`](api/index.py), [`api/core/seeder.py`](api/core/seeder.py)):** In deployed/production environments (`ENVIRONMENT=production` or `VERCEL_ENV=production`), startup aborts (`RuntimeError`) if RSA-2048 keys, `MONGODB_URI`, HTTPS `UPSTASH_REDIS_REST_URL`, `UPSTASH_REDIS_REST_TOKEN`, `GOOGLE_CLIENT_ID`, `COOKIE_SECURE=true`, `ALLOW_DEV_MOCK_LOGIN=false`, non-localhost `https://` `APP_ORIGIN`, `LECTURE_STORAGE_BACKEND` (non-`local`), separate `https://` `CONTENT_ORIGIN`, `CONTENT_CAPABILITY_SECRET` (`>= 32` chars), `OPENAI_API_KEY` (when `OPENAI_MODERATION_ENABLED=true`), `SMOKE_CLIENT_SECRET` (`>= 32` chars when set), or `SERVER_TIMING_DEBUG_TOKEN` (`>= 24` chars when set) are missing or invalid, and [`get_db_or_fail()`](api/core/database.py) returns HTTP `503` instead of falling back to memory. [`scripts/seed_db.py`](scripts/seed_db.py) fails loudly on empty/invalid fixtures, and `/api/health/ready` checks `mongodb`, `redis`, and approved `catalogue` presence (`503` if any is degraded/empty).
3. **Single-Authority Access & Grading Gates:** [`require_note_access()`](api/core/dependencies.py) enforces note existence (`404`), term eligibility (`403`), and publication status (`403`) uniformly across notes, comments, quizzes, annotations, bookmarks, content capability sessions, and `/data/*` legacy shims, while [`_grade_quiz_attempt()`](api/routes/quizzes.py) computes all scores server-side.
4. **Stored XSS Prevention & SPA CSP:** [`MarkdownViewer.tsx`](web/src/components/MarkdownViewer.tsx) disables raw HTML parsing (`skipHtml={true}` via `react-markdown`, without `rehype-raw`) and blocks unsafe/protocol-relative URLs, [`QuizMarkdown.tsx`](web/src/components/QuizMarkdown.tsx) renders trusted author Markdown/KaTeX (`trust: false`), [`sanitize_comment_content()`](api/routes/comments.py) strips null bytes while preserving Markdown/code, [`commentSanitize.ts`](web/src/components/comments/commentSanitize.ts) enforces `rehype-sanitize` (without `rehypeRaw`, `<img>` stripped) and safe URL protocols on student comments, KaTeX CSS is loaded lazily by components that render math, and [`vercel.json`](vercel.json) enforces a strict SPA `Content-Security-Policy`.

### End-to-End Request & Persistence Flow

<p align="center">
  <img src="docs/readme/architecture.svg" alt="Animated 5-stage system architecture: React 19 client, Edge/Vite proxy, Security & Term Gates, 8 FastAPI routers, and MongoDB Atlas / InMemoryStore / Upstash Redis / Cloudflare Workers." width="100%" />
</p>

<details>
<summary><b>Same architecture as a Mermaid diagram</b> (searchable & editable)</summary>

```mermaid
flowchart TD
    Client["React 19 + TypeScript + Vite SPA"] -->|"fetch with credentials + x-csrf-token"| ClientApi["apiClient.ts (auto refresh on 401/403)"]
    ClientApi -->|"Vite Proxy (:5173 -> :8000) or vercel.json"| Entry["FastAPI Entry (api/index.py)"]

    Entry -->|"Lifespan Invariants + Seed"| AuthGate["Security & Dependencies (RS256 kid JWT, CSRF, Origin)"]
    AuthGate -->|"Shared Gate"| NoteGate["require_note_access() + require_roles()"]
    AuthGate -->|"Sliding Window Lua EVAL"| Limiter["Rate Limiter (Upstash Redis / InMemory Fallback)"]

    NoteGate --> Routers["8 Domain Routers: auth, notes, quizzes, annotations, comments, moderation, notifications, content_delivery"]
    Routers -->|"RepositoryBundle Protocols"| RepoFactory["get_repositories()"]

    RepoFactory -->|"MONGODB_URI Active"| Mongo[("MongoDB Atlas (14 Collections)")]
    RepoFactory -->|"Local Dev / Tests"| Memory[("Thread-Safe InMemoryStore")]
    Routers -->|"Optional Content Safety"| Safety["CompositeModerationPipeline (checked / disabled / unavailable)"]
    AuthGate -.->|"JWKS Token Verify"| Google["Google OAuth 2.0 (GIS)"]
```

</details>

---

## RS256 Authentication & Term Gating

<p align="center">
  <img src="docs/readme/security.svg" alt="Animated two-lane diagram: Lane 1 shows Google OAuth nonce verification, RS256 kid JWT minting, and SHA-256 refresh token rotation; Lane 2 shows batch year regex parsing into term access bounds and StudentNoteResponse stripping quiz answer keys." width="100%" />
</p>

### How Batch Seniority Gating Works ([`api/core/security.py`](api/core/security.py))
Students sign in with institutional emails formatted like `firstname.YYprogramroll@sst.scaler.com` (e.g., `surya.25bcs10632@sst.scaler.com`):

1. `extract_batch_info()` parses the two-digit admission year (`25` → `2025`).
2. Using `CURRICULUM_START_MONTH=7` (July), `CURRICULUM_TERMS_PER_YEAR=4`, and `CURRICULUM_TOTAL_TERMS=16`:
   - **Year 1:** Terms `1 – 4`
   - **Year 2:** Terms `1 – 8`
   - **Year 3:** Terms `1 – 12`
   - **Year 4:** Terms `1 – 16`
3. Users with `role` in `("moderator", "admin")` or emails in `SPECIAL_EMAILS` bypass the student regex and unlock all `16` terms plus `draft` notes and Note Studio/Moderation endpoints.

<details>
<summary><b>Same auth &amp; gating flow as a Mermaid sequence diagram</b></summary>

```mermaid
sequenceDiagram
    participant B as Student Browser (GIS)
    participant API as FastAPI Backend
    participant Store as Upstash / MongoDB / Memory

    B->>API: GET /api/auth/nonce
    API->>Store: Store single-use 24B nonce (300s TTL)
    API-->>B: { nonce }

    B->>API: POST /api/auth/google { id_token, nonce }
    API->>API: Verify Google JWKS, @sst.scaler.com HD, Origin & Batch Regex
    API->>Store: Atomically consume nonce (anti-replay)
    API->>Store: Upsert user & store SHA-256(refresh_token) session (7d)
    API-->>B: Set HttpOnly SameSite=Strict cookies (access_token 15m RS256 + refresh_token) + { user, csrf_token }

    B->>API: GET /api/notes/cml-t5-l01
    API->>API: Decode RS256 JWT + live user check + require_note_access()
    API-->>B: StudentNoteResponse (quiz correctOptionIds & explanation stripped)
```

</details>

---

## Data Model & REST API Reference

### MongoDB Atlas Collections ([`api/core/collections.py`](api/core/collections.py))
| Collection | Key Indexes & Purpose |
| :--- | :--- |
| `users` | `google_sub_id` (unique), `username` (unique, sparse), `(status, deletion_started_at)`; role (`student`/`moderator`/`admin`), `active_term`, `batch_year`, `max_allowed_term` |
| `sessions` | `refresh_token_hash` (unique), `previous_refresh_token_hash` (sparse), `rotated_token_hashes` (sparse), `family_id` (sparse), `user_id`, TTL on `expires_at`; supports atomic refresh rotation & concurrency grace |
| `refresh_token_history` | `token_hash` (unique), `session_id`, `family_id`, `user_id`, TTL on `expires_at`; durable consumed-token replay ledger beyond 20 rotations |
| `notes` | `note_id` (unique), compound index `(approval_status, term_number, subject_code)`; Schema v1 Markdown & Schema v2 `html_package` metadata + immutable version list |
| `bookmarks` | Compound unique `(user_id, note_id)`, sorted by `(user_id, created_at)` |
| `annotations` | Compound keyset indexes `(user_id, lecture_id, created_at, _id)` & `(user_id, created_at, _id)`; W3C-style passage highlights, notes, tags, and `collection_id` |
| `annotation_collections` | Compound unique `(user_id, name)`; personal highlight organization folders |
| `annotation_quotas` | Atomic per-user and per-lecture annotation quota counters |
| `quiz_attempts` | Compound unique `(user_id, note_id)`; server-graded `selected_answers`, `checked_questions`, `score`, `percentage`, `revision` |
| `comments` | Compound cursor indexes `(note_id, parent_id, score, created_at, _id)`, `(note_id, parent_id, created_at, _id)`, `(status, updated_at, created_at, _id)`, `(parent_id, status)`, plus `user_id` |
| `moderation_logs` | Indexed by `(created_at, _id)`; audit trail for note CRUD, lecture publish/rollback, manual `approved`/`deleted` resolutions, and `auto_quarantined` events |
| `notifications` | Indexed by `(user_id, created_at desc)` & `(user_id, read)`; user inbox for `reply`, `comment_status`, and `report_resolved` events |
| `nonces` | Indexed by `nonce` (unique) & TTL on `created_at` (`300s`); single-use login nonces |
| `csrf_tokens` | Indexed by `token` (unique), `sub`, & TTL on `expires_at`; session-bound synchronizer CSRF tokens |

### REST API Endpoints
Protected routes accept the `access_token` `HttpOnly` cookie or `Authorization: Bearer <jwt>`. Mutating requests (`POST`, `PUT`, `PATCH`, `DELETE`) require the `x-csrf-token` header and matching `Origin`.

<details>
<summary><b>Complete endpoint matrix across all 8 FastAPI routers</b></summary>

| Router / Area | Method & Path | Auth / Role | Rate Limit | Purpose |
| :--- | :--- | :--- | :---: | :--- |
| **System** | `GET /api/health` · `GET /api/health/ready` · `GET /api/curriculum/config` | Public | — | Liveness check, deep readiness (`mongodb`, `redis`, `catalogue`), & curriculum bounds |
| **Auth** | `GET /api/auth/nonce` · `POST /api/auth/google` · `POST /api/auth/smoke-token` | Public / Shared Secret | `60/m` · `15/m` · `—` | Single-use login nonce, Google OAuth / dev-mock SSO, & short-lived read-only smoke JWT exchange (`SMOKE_CLIENT_SECRET`) |
| **Session** | `POST /api/auth/refresh` · `POST /api/auth/logout` | Cookie | `30/m` · — | Atomic refresh token rotation & session revocation (CSRF on logout) |
| **Users** | `GET / PATCH / DELETE /api/users/me` | Student+ | `—` · `15/m` · `—` | Fetch/edit profile, or 3-phase cascade-delete account & anonymize threaded replies |
| **Profiles** | `GET /api/users/{username}/profile` · `GET /api/users/me/quiz-stats` | Student+ | — | Public profile (viewer-scoped recent comments & badges) and aggregated quiz stats |
| **Bookmarks** | `GET /api/bookmarks` · `PUT / DELETE /api/bookmarks/{note_id}` | Student+ | — | List, add (note-gated), and remove saved note bookmarks |
| **Notes** | `GET /api/notes` · `GET /api/notes/{note_id}` | Student+ | — | Term-gated catalogue & student-safe lecture/quiz read |
| **Content Delivery** | `POST /api/notes/{note_id}/content-session` · `POST /api/notes/{note_id}/versions/{version}/rollback` | Student+ / Mod+ | — | Mint short-lived HMAC capability URL for isolated HTML lectures; atomic version rollback |
| **Studio** | `POST /api/notes` · `PUT / DELETE /api/notes/{note_id}` | Moderator/Admin | — | Create, upsert, publish/draft, and delete lecture notes (preserving `html_package` metadata) |
| **Quizzes** | `GET / PUT / DELETE /api/notes/{note_id}/quiz/attempt` | Student+ | `—` · `60/m` · `15/m` | Load progress, submit answers for server-side grading, or reset attempt |
| **Annotations** | `GET / POST /api/annotations` · `GET /api/notes/{note_id}/annotations` · `PATCH / DELETE /api/annotations/{id}` | Student+ | `—` · `60/m` | Cursor-paginated personal highlights/notes with per-user & per-lecture atomic quotas |
| **Collections** | `GET / POST /api/annotation-collections` · `DELETE /api/annotation-collections/{id}` | Student+ | `—` · `20/m` | Manage personal annotation folders with ownership validation |
| **Comments** | `GET / POST /api/notes/{note_id}/comments` · `GET /api/notes/{note_id}/comments/{parent_id}/replies` | Student+ | `—` · `10/m` | Cursor-paginated comments (`limit`, `cursor`, `comment_id`, `next_cursor`, `has_more`) & bounded replies returning `PublicCommentResponse` (`user_vote`, zero voter/moderation leaks) |
| **Interactions** | `POST /api/comments/{id}/vote` · `DELETE /api/comments/{id}` · `POST /api/comments/{id}/report` | Student+ | `60/m` · `—` · `10/m` | 3-state vote, delete/redact thread parent, or report (auto-quarantine at `5` reports / `2h`) |
| **Moderation** | `GET /api/moderation/queue` · `POST /api/moderation/queue/{id}/resolve` · `GET /api/moderation/audit-log` | Moderator/Admin | — | Cursor-paginated flagged queue (`status`, `limit`, `cursor`), approve or delete/redact, and paginated audit logs |
| **Alerts** | `GET /api/notifications` · `PATCH /api/notifications/{id}/read` · `POST /api/notifications/mark-all-read` | Student+ | — | Retrieve latest 20 notifications with unread count and mark read |
| **Legacy Shims** | `GET /data/notes-index.json` · `GET /data/notes/{note_id}.json` | Student+ | — | Term-gated, student-safe compatibility routes |

</details>

---

## Repository Structure

```text
SST-Study-Platform/
├── api/
│   ├── core/                    # Config invariants, MongoDB lifecycle, seeder, InMemoryStore, security, Upstash, Lua rate limiter, moderation providers
│   ├── repositories/            # RepositoryBundle Protocol contracts + Memory & modular MongoDB adapters (common, users, content, community, annotations)
│   ├── routes/                  # 8 FastAPI routers: annotations, auth, comments, content_delivery, moderation, notes, notifications, quizzes
│   ├── schemas/                 # Pydantic v2 models & StudentNoteResponse quiz-key stripping
│   ├── storage/                 # Content storage adapters (local, S3) & bundle manifest verification
│   ├── index.py                 # FastAPI app, fail-closed lifespan, CORS, unified error handlers & legacy /data shims
│   ├── content_gateway.py       # Local dev HMAC-signed static content gateway
│   └── requirements.txt         # Pinned Python runtime dependencies
├── content/
│   ├── fixtures/                # 31 tracked lecture JSON files (Term 3 CML/CN & Term 5 CML/CN)
│   └── templates/               # Interactive & basic HTML lecture starter templates
├── infra/cloudflare-worker/     # Cloudflare Worker Static Assets HMAC gateway & wrangler.toml
├── packages/
│   ├── lecture-bridge/          # Runtime-validated MessageChannel bridge (@sst/lecture-bridge)
│   └── lecture-theme/           # Shared CSS tokens & interactive lecture theme (@sst/lecture-theme)
├── docs/
│   ├── images/                  # Application screenshots & 3D showcase banner
│   ├── readme/                  # Animated SVGs embedded in this README
│   ├── lectures/                # HTML lecture authoring, deployment & content quality guides
│   ├── DEPLOYMENT_GATES.md      # GitHub main branch ruleset & environment protection checklist
│   └── PRODUCTION_READINESS_REPORT.md # Final engineering readiness assessment & test evidence
├── scripts/
│   ├── lectures/                # Lecture CLI (validate, build, release, verify-published, worker-assets)
│   ├── dev.js                   # Launches Uvicorn (:8000) & Vite (:5173) concurrently
│   ├── generate_keys.py         # Generates Base64 RSA-2048 keypair for RS256 JWTs
│   ├── publish_lecture.py       # Atomic CAS MongoDB lecture activation & live Worker verification
│   ├── seed_db.py               # Validates fixtures (fails loudly on empty/invalid), creates indexes & seeds MongoDB Atlas
│   ├── smoke_prod.py            # Read-only production HTTP smoke check script
│   ├── set_role.py              # CLI to list users or set student / moderator / admin role
│   └── clean_db.py              # Database cleanup helper preserving SPECIAL_EMAILS
├── tests/                       # Unit/API Pytest specs (InMemory) + 18 MongoDB 7 + 4 Redis 7 integration tests
├── web/                         # React 19 + TypeScript + Vite + Tailwind + self-hosted KaTeX + Vitest + Playwright E2E
├── .github/workflows/           # SHA-pinned ci.yml, lecture-release.yml, production-smoke.yml, scheduled-backup.yml & recover-pending-deletions.yml
├── pyproject.toml               # Ruff Python static analysis configuration
├── requirements-dev.txt         # Pinned development & CI Python dependencies
├── .env.example
├── package.json
└── vercel.json
```

---

## Quick Start & Configuration

### Prerequisites
- **Node.js**: `v22+` (`v22` used in CI and `engines`) and `npm`
- **Python**: `3.12+` and `pip`

### 1. Clone, Configure & Generate Keys

```bash
git clone https://github.com/its-shadow7/SST-Study-Platform.git
cd SST-Study-Platform
cp .env.example .env
python scripts/generate_keys.py
```

Paste the generated `JWT_PRIVATE_KEY_B64` and `JWT_PUBLIC_KEY_B64` into `.env`. For **zero-dependency local development**, keep `MONGODB_URI` and `UPSTASH_REDIS_REST_URL` empty and set:

```env
ENVIRONMENT=development
ALLOW_DEV_MOCK_LOGIN=true
GOOGLE_ALLOWED_HD=sst.scaler.com
SPECIAL_EMAILS=admin@sst.scaler.com
APP_ORIGIN=http://localhost:5173
COOKIE_SECURE=false
```

### 2. Install & Launch Both Servers

```bash
pip install -r api/requirements.txt -r requirements-dev.txt
npm --prefix web ci
npm run dev
```

- **Frontend App:** `http://localhost:5173` (Vite proxies `/api/*` to port `8000`)
- **Backend API Health:** `http://localhost:8000/api/health`
- **Local Content Gateway:** `http://127.0.0.1:8001/health` (HMAC-signed isolated HTML lecture server)
- **OpenAPI / Swagger Docs:** `http://localhost:8000/api/docs` (disabled in deployed/production environments)

### 3. Database Seeding & Role CLI

```bash
npm run bootstrap                                         # Ensure MongoDB indexes & seed content/fixtures/
npm run seed                                              # Seed content/fixtures/ into MongoDB (--force to overwrite)
python scripts/set_role.py --list                         # List registered users and roles
python scripts/set_role.py user@sst.scaler.com moderator  # Promote a user to moderator or admin
npm run clean:db                                          # Clean test records while preserving SPECIAL_EMAILS (--dry-run supported)
```

---

## Automated Testing, CI & Deployment

GitHub Actions ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs Ruff lint + fixture schema checks, backend unit/API Pytest specs, **18** live MongoDB 7 integration tests, **4** live Redis 7 Lua & nonce integration tests, TypeScript checks, Vitest tests, Playwright Chromium E2E tests, the Vite production build, and a synthetic lecture CLI roundtrip (`ci-gate`) on every push and pull request to `main`. Additional SHA-pinned workflows handle protected private lecture releases ([`.github/workflows/lecture-release.yml`](.github/workflows/lecture-release.yml)), read-only live verification ([`.github/workflows/production-smoke.yml`](.github/workflows/production-smoke.yml)), and daily pending-deletion recovery ([`.github/workflows/recover-pending-deletions.yml`](.github/workflows/recover-pending-deletions.yml)):

```bash
# Backend unit & API tests (InMemoryStore by default)
pytest tests/ --ignore=tests/integration -v

# Live MongoDB & Redis integration tests (requires running MongoDB / Redis instances)
RUN_LIVE_DB_TESTS=1 MONGODB_URI="mongodb://127.0.0.1:27017" pytest tests/integration/test_mongo_integration.py -v
RUN_LIVE_DB_TESTS=1 REDIS_URL="redis://127.0.0.1:6379/0" pytest tests/integration/test_redis_integration.py -v

# Frontend type-check, Vitest suite & production bundle
npm --prefix web test
npm --prefix web run build

# Browser E2E suite (Playwright + Chromium)
cd web && npx playwright test

# Manual read-only production smoke check
SMOKE_BASE_URL="https://your-deployment.vercel.app" python scripts/smoke_prod.py
```

For production on **Vercel** ([`vercel.json`](vercel.json)), configure all required production variables (`ENVIRONMENT=production`, `ALLOW_DEV_MOCK_LOGIN=false`, `COOKIE_SECURE=true`, HTTPS `APP_ORIGIN`, `JWT_*`, `MONGODB_URI`, `UPSTASH_REDIS_REST_*`, `GOOGLE_CLIENT_ID` / `VITE_GOOGLE_CLIENT_ID`, and moderation policy `OPENAI_MODERATION_ENABLED` / `MODERATION_UNAVAILABLE_POLICY`) in the Vercel Dashboard, run `python scripts/seed_db.py` (or `npm run bootstrap`) to apply database indexes and fixtures, and deploy from `main`.

### Further Reading
- **Production Readiness Report:** [`docs/PRODUCTION_READINESS_REPORT.md`](docs/PRODUCTION_READINESS_REPORT.md)
- **Backup & Disaster Recovery:** [`docs/BACKUP_AND_RECOVERY.md`](docs/BACKUP_AND_RECOVERY.md)
- **Operational Troubleshooting:** [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md)
- **Security Audit Report:** [`docs/SECURITY_AUDIT_REPORT.md`](docs/SECURITY_AUDIT_REPORT.md)
- **Deployment Gates:** [`docs/DEPLOYMENT_GATES.md`](docs/DEPLOYMENT_GATES.md)

---

## License

No `LICENSE` file is currently committed in this repository; licensing terms remain unspecified pending repository owner decision. Currently designated for internal academic use by students and faculty of Scaler School of Technology (all rights reserved unless an explicit license is added by the owner).
