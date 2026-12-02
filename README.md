<div align="center">

<img src="docs/readme/hero.svg" alt="SST Study Platform — Structured CS and ML curriculum portal for Scaler School of Technology featuring 16 terms, 31 seed lectures, 700 quiz questions, Note Studio, and RS256 SSO." width="100%" />

[![CI - Build & Test Suite](https://github.com/its-shadow7/SST-Study-Platform/actions/workflows/ci.yml/badge.svg)](https://github.com/its-shadow7/SST-Study-Platform/actions/workflows/ci.yml)

Academic Study Portal for **Scaler School of Technology (SST)** · **React 19 + FastAPI + MongoDB Atlas**

[**Live Flow**](#one-study-session-live) · [**Product Tour**](#product-tour) · [**Modules**](#five-integrated-modules-one-curriculum-model) · [**Curriculum**](#current-curriculum--fixtures) · [**Architecture**](#system-architecture) · [**Security**](#zero-trust-authentication--term-gating) · [**API**](#data-model--rest-api-reference) · [**Quick Start**](#quick-start--configuration)

</div>

---

> **One verified workspace for every SST course, lecture note, practice quiz, and peer discussion.**
> Built for undergraduate computer science students at **Scaler School of Technology** — combining Google Workspace SSO, academic seniority term gating, a 3-panel Markdown/KaTeX reader, server-graded topic quizzes, auto-saving private scratchpads, moderated threaded Q&A, and a live instructor **Note Studio**.

<p align="center">
  <img src="docs/images/platform-showcase.png" alt="3D showcase of SST Study Platform live views: Academic Terms Hub, 3-Panel Reader, Topic Quiz, and Note Studio Split Editor" width="100%" />
</p>

Instead of scattering lecture notes, formulas, code snippets, and practice problems across separate docs and drives, course instructors and admins publish structured, schema-validated lectures directly through **Note Studio** (or JSON fixtures), while students browse unlocked terms tailored to their admission batch, take personal Markdown/KaTeX notes alongside each lecture, test themselves with server-graded quizzes, and discuss concepts in moderated threads.

---

## One Study Session, Live

<p align="center">
  <img src="docs/readme/study-flow.svg" alt="Animated walkthrough of a student study session: signing in with an @sst.scaler.com email unlocks Terms 1-8 for Year 2, reading Markdown and KaTeX notes with an auto-saving personal scratchpad, checking a server-graded Topic Quiz answer, and posting to a safety-screened discussion thread." width="100%" />
</p>

Every student action passes through server-side access verification: notes beyond a student's academic year or marked as `draft` are blocked (`403 Forbidden`), quiz answer keys are stripped from note payloads until checked, and every state-changing request is verified with RS256 JWTs, double-submit CSRF tokens, and sliding-window rate limits.

---

## Product Tour

All screenshots below were captured directly from the live **SST Study Platform** build running FastAPI + React 19 + Vite.

### Student Onboarding, Term Gating & 3-Panel Reading Workspace

| Institutional SSO Wall (`/login`) | Curriculum Hub (`/terms`) | 3-Panel Lecture Reader (`/term/...`) |
| :---: | :---: | :---: |
| <img src="docs/images/screen-login.png" alt="SST Study Platform Login Page with Google Workspace sign-in restricted to @sst.scaler.com and local dev bypass buttons" width="320" /> | <img src="docs/images/screen-terms.png" alt="Academic Terms Curriculum Hub showing Year 2 Batch '25 access for Terms 1-8 unlocked and Terms 9-16 locked" width="320" /> | <img src="docs/images/screen-reader.png" alt="3-Panel Reader with left subject tree, center Markdown and table lecture content, density toggle, and right On This Page outline" width="320" /> |
| Google Identity Services restricted to `@sst.scaler.com` (plus `SPECIAL_EMAILS` bypasses and local dev mock buttons). | Dynamic 16-term grid across 4 academic years; Year 2 (`Batch '25`) unlocks **Terms 1–8** and locks future terms. | Collapsible left course tree (`Zen Mode`), compact/comfortable spacing, KaTeX math, Prism code blocks, `Ctrl+K` search, and scrollspy TOC. |

### Practice Quizzes, Scratchpads, Discussions & Profiles

| Server-Graded Topic Quiz (`?tab=quiz`) | Discussions & Auto-Save Scratchpad | Public Student Profile (`/profile/:username`) |
| :---: | :---: | :---: |
| <img src="docs/images/screen-quiz.png" alt="Interactive Topic Quiz showing 1/1 Correct 100% progress ring, question grid 1-25, checked green option, and unlocked explanation" width="320" /> | <img src="docs/images/screen-discussions-scratchpad.png" alt="Key Takeaways, threaded Markdown and KaTeX Discussion section with voting, and right-hand My Notes Scratchpad auto-saved" width="320" /> | <img src="docs/images/screen-profile.png" alt="Public Student Profile displaying handle, Batch 2025, upvotes, Topic Quiz Mastery card, Academic Peer badge, and recent discussions" width="320" /> |
| Answer keys stay server-side; `PUT /quiz/attempt` grades checked items, unlocks explanations, and persists progress. | Nested Markdown/KaTeX replies with 3-state voting beside a private **30,000-character** scratchpad (`1s` debounced auto-save). | Aggregates viewer-scoped discussion stats, earned reputation badges (`Academic Peer` → `Master Scholar`), and quiz accuracy. |

### Instructor Authoring & Moderation Workflows

| Note Studio Split Editor (`/studio/:noteId`) | Community Moderation Queue (`/moderation`) |
| :---: | :---: |
| <img src="docs/images/screen-studio.png" alt="Note Studio Split Editor showing lecture metadata and Markdown section editor on the left with live rendered preview on the right" width="460" /> | <img src="docs/images/screen-moderation.png" alt="Community Moderation Queue showing an AI-quarantined spam comment with flagged categories and Approve or Delete actions" width="460" /> |
| Staff (`moderator` / `admin`) workspace with **Split Editor**, **Full Preview**, raw **JSON** import/export, section reordering, quiz builder, **Save Draft**, and **Publish**. | Reviews automated spam/AI-quarantined and community-reported comments (`Approve & Publish` / `Delete & Redact`) with a chronological audit trail and user notifications. |

---

## Five Integrated Modules, One Curriculum Model

<p align="center">
  <img src="docs/readme/modules.svg" alt="Animated diagram showing one validated NoteDocument driving Curriculum Hub, 3-Panel Reader, Topic Quiz, Q&A & Mod Queue, and Note Studio, backed by MongoDB Atlas and InMemoryStore." width="100%" />
</p>

| Module | Frontend Routes & Views | Backend Routers & Core Capabilities |
| :--- | :--- | :--- |
| **Curriculum Hub** | [`/terms`](web/src/pages/TermsPage.tsx), [`/bookmarks`](web/src/pages/BookmarksPage.tsx) | [`api/routes/notes.py`](api/routes/notes.py), [`api/routes/auth.py`](api/routes/auth.py) — Dynamic 16-term grid, year/unlocked filters, sorting, optimistic bookmarking, and `Ctrl+K` spotlight search ([`SearchModal.tsx`](web/src/components/SearchModal.tsx)). |
| **3-Panel Reader & Scratchpad** | [`/term/:termId/:subjectCode/:noteId`](web/src/pages/ReaderPage.tsx), [`/read/:noteId`](web/src/components/NoteRedirector.tsx) | [`api/routes/notes.py`](api/routes/notes.py), [`api/routes/scratchpad.py`](api/routes/scratchpad.py) — Subject accordion, Zen Mode, Markdown + GFM + KaTeX + Prism highlighting, `IntersectionObserver` TOC, and private 30k-char scratchpad with `1s` debounced auto-save and `30/min` rate limit. |
| **Topic Quiz Engine** | [`?tab=quiz`](web/src/components/QuizSection.tsx) | [`api/routes/quizzes.py`](api/routes/quizzes.py) — Strips `correctOptionIds`, `is_correct`, and `explanation` from student note reads (`StudentNoteResponse`); validates IDs and grades attempts server-side (`422` on tampering); tracks global quiz mastery stats. |
| **Discussions, Moderation & Alerts** | [`CommentSection.tsx`](web/src/components/CommentSection.tsx), [`/moderation`](web/src/pages/ModerationPage.tsx), [`NotificationsDropdown.tsx`](web/src/components/NotificationsDropdown.tsx) | [`api/routes/comments.py`](api/routes/comments.py), [`api/routes/moderation.py`](api/routes/moderation.py), [`api/routes/notifications.py`](api/routes/notifications.py) — Nested replies, 3-state voting, XSS sanitization, pluggable spam heuristics + optional OpenAI Moderation, velocity auto-quarantine (`5` reports / `2h`), audit logs, and reply/status notifications. |
| **Note Studio & Profiles** | [`/studio`](web/src/pages/NoteStudioPage.tsx), [`/profile/:username`](web/src/pages/ProfilePage.tsx), [`/settings`](web/src/pages/SettingsPage.tsx) | [`api/routes/notes.py`](api/routes/notes.py), [`api/routes/auth.py`](api/routes/auth.py) — Split Markdown/LaTeX/Quiz editor, draft/publish lifecycle, JSON import/export, theme switcher (`Light` / `Dark` / `System`), reputation badges, and cascade account deletion with thread anonymization. |

---

## Current Curriculum & Fixtures

Courses are grouped dynamically from validated **Schema v1** [`NoteDocument`](api/schemas/note.py) records using `term`, `term_number`, `subject_code`, and `approval_status` (`"approved"` or `"draft"`). On startup, [`seed_initial_notes()`](api/core/seeder.py) loads **31 lecture note JSON fixtures** from [`content/fixtures/`](content/fixtures/) into `InMemoryStore` and performs non-destructive `$setOnInsert` upserts into MongoDB Atlas:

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
2. **Fail-Closed Production Invariants ([`api/core/config.py`](api/core/config.py), [`api/index.py`](api/index.py)):** In production (`ENVIRONMENT=production` or `VERCEL_ENV=production`), startup aborts (`RuntimeError`) if RSA-2048 keys, `MONGODB_URI`, `UPSTASH_REDIS_REST_*`, `GOOGLE_CLIENT_ID`, `COOKIE_SECURE=true`, `ALLOW_DEV_MOCK_LOGIN=false`, or a non-localhost `https://` `APP_ORIGIN` are missing or invalid, and [`get_db_or_fail()`](api/core/database.py) returns HTTP `503` instead of falling back to memory.
3. **Single-Authority Access & Grading Gates:** [`require_note_access()`](api/core/dependencies.py) enforces note existence (`404`), term eligibility (`403`), and publication status (`403`) uniformly across notes, comments, quizzes, scratchpads, bookmarks, and `/data/*` legacy shims, while [`_grade_quiz_attempt()`](api/routes/quizzes.py) computes all scores server-side.
4. **Stored XSS Prevention:** [`MarkdownViewer.tsx`](web/src/components/MarkdownViewer.tsx) disables raw HTML (`skipHtml={true}`) with `rehype-sanitize`, and [`sanitize_comment_content()`](api/routes/comments.py) strips tags and dangerous URI schemes before persistence.

### End-to-End Request & Persistence Flow

<p align="center">
  <img src="docs/readme/architecture.svg" alt="Animated 5-stage system architecture: React 19 client, Edge/Vite proxy, Security & Term Gates, 7 FastAPI routers, and MongoDB Atlas / InMemoryStore / Upstash Redis." width="100%" />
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

    NoteGate --> Routers["7 Domain Routers: auth, notes, quizzes, scratchpad, comments, moderation, notifications"]
    Routers -->|"RepositoryBundle Protocols"| RepoFactory["get_repositories()"]

    RepoFactory -->|"MONGODB_URI Active"| Mongo[("MongoDB Atlas (11 Collections)")]
    RepoFactory -->|"Local Dev / Tests"| Memory[("Thread-Safe InMemoryStore")]
    Routers -->|"Optional Content Safety"| Safety["CompositeModerationPipeline (Spam Heuristics + OpenAI)"]
    AuthGate -.->|"JWKS Token Verify"| Google["Google OAuth 2.0 (GIS)"]
```

</details>

---

## Zero-Trust Authentication & Term Gating

<p align="center">
  <img src="docs/readme/security.svg" alt="Animated two-lane diagram: Lane 1 shows Google OAuth nonce verification, RS256 kid JWT minting, and SHA-256 refresh token rotation; Lane 2 shows batch year regex parsing into term access bounds and StudentNoteResponse stripping quiz answer keys." width="100%" />
</p>

### How Batch Seniority Gating Works ([`api/core/security.py`](api/core/security.py))
Students sign in with institutional emails formatted like `firstname.YYprogramroll@sst.scaler.com` (e.g., `surya.25bcs10632@sst.scaler.com`):

1. `extract_batch_info()` parses the two-digit admission year (`25` → `2025`).
2. Using `ACADEMIC_START_MONTH=7` (July), `TERMS_PER_YEAR=4`, and `TOTAL_TERMS=16`:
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
| `users` | `google_sub_id` (unique), `username` (unique, sparse); role (`student`/`moderator`/`admin`), `active_term`, `batch_year`, `max_allowed_term` |
| `sessions` | `refresh_token_hash` (unique), TTL on `expires_at`; supports atomic refresh rotation & revocation |
| `notes` | `note_id` (unique), compound index `(approval_status, term_number, subject_code)`; Schema v1 lecture sections & quiz |
| `bookmarks` | Compound unique `(user_id, note_id)`, sorted by `(user_id, created_at)` |
| `scratchpads` | Compound unique `(user_id, note_id)`; private Markdown notes up to `30,000` chars |
| `quiz_attempts` | Compound unique `(user_id, note_id)`; server-graded `selected_answers`, `checked_questions`, `score`, `percentage` |
| `comments` | Indexed on `(note_id, created_at)` & `user_id`; nested `parent_id`, `upvoted_by`/`downvoted_by`, `report_history`, `status` |
| `moderation_logs` | Audit trail for note CRUD, manual `approved`/`deleted` resolutions, and `auto_quarantined` events |
| `notifications` | User inbox for comment `reply`, `comment_status`, and `report_resolved` events |
| `nonces` & `csrf_tokens` | Single-use login nonces (`300s` TTL) and session-bound CSRF tokens (`expires_at` TTL) |

### REST API Endpoints
Protected routes accept the `access_token` `HttpOnly` cookie or `Authorization: Bearer <jwt>`. Mutating requests (`POST`, `PUT`, `PATCH`, `DELETE`) require the `x-csrf-token` header and matching `Origin`.

<details>
<summary><b>Complete endpoint matrix across all 7 FastAPI routers</b></summary>

| Router / Area | Method & Path | Auth / Role | Rate Limit | Purpose |
| :--- | :--- | :--- | :---: | :--- |
| **System** | `GET /api/health` · `GET /api/curriculum/config` | Public | — | Health check & curriculum bounds (`total_terms`, `terms_per_year`, `allowed_domain`) |
| **Auth** | `GET /api/auth/nonce` · `POST /api/auth/google` | Public | `60/m` · `15/m` | Single-use login nonce & Google OAuth / dev-mock SSO |
| **Session** | `POST /api/auth/refresh` · `POST /api/auth/logout` | Cookie | `30/m` · — | Atomic refresh token rotation & session revocation (CSRF on logout) |
| **Users** | `GET / PATCH / DELETE /api/users/me` | Student+ | — | Fetch/edit profile, or cascade-delete account & anonymize threaded replies |
| **Profiles** | `GET /api/users/{username}/profile` · `GET /api/users/me/quiz-stats` | Student+ | — | Public profile (viewer-scoped recent comments & badges) and aggregated quiz stats |
| **Bookmarks** | `GET /api/bookmarks` · `PUT / DELETE /api/bookmarks/{note_id}` | Student+ | — | List, add (note-gated), and remove saved note bookmarks |
| **Notes** | `GET /api/notes` · `GET /api/notes/{note_id}` | Student+ | — | Term-gated catalogue & student-safe lecture/quiz read |
| **Studio** | `POST /api/notes` · `PUT / DELETE /api/notes/{note_id}` | Moderator/Admin | — | Create, upsert, publish/draft, and delete lecture notes (audit logged) |
| **Quizzes** | `GET / PUT / DELETE /api/notes/{note_id}/quiz/attempt` | Student+ | — | Load progress, submit answers for server-side grading, or reset attempt |
| **Scratchpad** | `GET /api/scratchpads/summary` · `GET / PUT /api/notes/{note_id}/scratchpad` | Student+ | `—` · `30/m` | List notes with scratchpads and auto-save private Markdown (`<= 30,000` chars) |
| **Comments** | `GET / POST /api/notes/{note_id}/comments` | Student+ | `—` · `10/m` | List threaded comments (`top`/`newest`), post sanitized replies, run safety pipeline |
| **Interactions** | `POST /api/comments/{id}/vote` · `DELETE /api/comments/{id}` · `POST /api/comments/{id}/report` | Student+ | — | 3-state vote, delete/redact thread parent, or report (auto-quarantine at `5` reports / `2h`) |
| **Moderation** | `GET /api/moderation/queue` · `POST /api/moderation/queue/{id}/resolve` · `GET /api/moderation/audit-log` | Moderator/Admin | — | Review flagged queue, approve or delete/redact, and view audit logs |
| **Alerts** | `GET /api/notifications` · `PATCH /api/notifications/{id}/read` · `POST /api/notifications/mark-all-read` | Student+ | — | Retrieve latest 20 notifications with unread count and mark read |
| **Legacy Shims** | `GET /data/notes-index.json` · `GET /data/notes/{note_id}.json` | Student+ | — | Term-gated, student-safe compatibility routes |

</details>

---

## Repository Structure

```text
SST-Study-Platform/
├── api/
│   ├── core/                    # Config invariants, MongoDB lifecycle, seeder, InMemoryStore, security, Upstash, Lua rate limiter, moderation providers
│   ├── repositories/            # RepositoryBundle Protocol contracts + Memory & modular MongoDB adapters (common, users, content, community, workspace)
│   ├── routes/                  # 7 FastAPI routers: auth, notes, quizzes, scratchpad, comments, moderation, notifications
│   ├── schemas/                 # Pydantic v2 models & StudentNoteResponse quiz-key stripping
│   ├── index.py                 # FastAPI app, fail-closed lifespan, CORS, unified error handlers & legacy /data shims
│   └── requirements.txt
├── content/
│   └── fixtures/                # 31 curated lecture JSON files (Term 3 CML/CN & Term 5 CML/CN)
├── docs/
│   ├── images/                  # Live application screenshots & 3D showcase banner
│   ├── readme/                  # Animated 3D SVGs embedded in this README
│   ├── LEARNING_GUIDE.md        # 5-phase walkthrough for onboarding engineers
│   ├── BACKEND_LINE_BY_LINE_GUIDE.md # Topological reading order across all 36 Python modules
│   ├── AI_PROJECT_CONTEXT.md    # Extended architecture specification
│   └── PROJECT_OVERVIEW.md      # Archived v1.0 snapshot
├── scripts/
│   ├── dev.js                   # Launches Uvicorn (:8000) & Vite (:5173) concurrently
│   ├── generate_keys.py         # Generates Base64 RSA-2048 keypair for RS256 JWTs
│   ├── seed_db.py               # Validates fixtures & seeds MongoDB Atlas (--force to overwrite)
│   ├── set_role.py              # CLI to list users or set student / moderator / admin role
│   └── clean_db.py              # Database cleanup helper preserving SPECIAL_EMAILS
├── tests/                       # 67 unit/API Pytest specs (InMemory) + 3 MongoDB 7 integration tests
├── web/                         # React 19 + TypeScript + Vite + Tailwind + KaTeX + Vitest (17 UI tests)
├── .github/workflows/ci.yml     # GitHub Actions CI: ruff, fixture validation, Pytest, MongoDB 7 integration, tsc, Vitest & Vite build
├── .env.example
├── package.json
└── vercel.json
```

---

## Quick Start & Configuration

### Prerequisites
- **Node.js**: `v20+` (`v22` used in CI) and `npm`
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
pip install -r api/requirements.txt
npm --prefix web install
npm run dev
```

- **Frontend App:** `http://localhost:5173` (Vite proxies `/api/*` to port `8000`)
- **Backend Health:** `http://localhost:8000/api/health`
- **OpenAPI / Swagger Docs:** `http://localhost:8000/api/docs`

### 3. Database Seeding & Role CLI

```bash
npm run seed                                              # Seed content/fixtures/ into MongoDB (--force to overwrite)
python scripts/set_role.py --list                         # List registered users and roles
python scripts/set_role.py user@sst.scaler.com moderator  # Promote a user to moderator or admin
npm run clean:db                                          # Clean test records while preserving SPECIAL_EMAILS (--dry-run supported)
```

---

## Automated Testing, CI & Deployment

GitHub Actions ([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) runs backend lint + fixture schema checks, 67 backend Pytest specs, 3 live MongoDB 7 container integration tests, TypeScript checks, 17 Vitest component tests, and the Vite production build on every push and pull request to `main`:

```bash
# Backend unit & API tests (InMemoryStore by default)
pytest tests/ --ignore=tests/integration -v

# Live MongoDB integration tests (requires running MongoDB instance)
RUN_LIVE_DB_TESTS=1 MONGODB_URI="mongodb://127.0.0.1:27017" pytest tests/integration -v

# Frontend type-check, Vitest suite & production bundle
npm --prefix web test
npm --prefix web run build
```

For production on **Vercel** ([`vercel.json`](vercel.json)), configure all required production variables (`ENVIRONMENT=production`, `ALLOW_DEV_MOCK_LOGIN=false`, `COOKIE_SECURE=true`, HTTPS `APP_ORIGIN`, `JWT_*`, `MONGODB_URI`, `UPSTASH_REDIS_REST_*`, and `GOOGLE_CLIENT_ID` / `VITE_GOOGLE_CLIENT_ID`) in the Vercel Dashboard and deploy from `main` or via `npx vercel --prod`.

### Further Reading
- **Onboarding Guide:** [`docs/LEARNING_GUIDE.md`](docs/LEARNING_GUIDE.md)
- **Topological Backend Walkthrough (All 36 Python Files):** [`docs/BACKEND_LINE_BY_LINE_GUIDE.md`](docs/BACKEND_LINE_BY_LINE_GUIDE.md)
- **Full Technical Specification:** [`docs/AI_PROJECT_CONTEXT.md`](docs/AI_PROJECT_CONTEXT.md)
- **Archived v1.0 Snapshot:** [`docs/PROJECT_OVERVIEW.md`](docs/PROJECT_OVERVIEW.md)

---

## License

Internal academic resource platform for students and faculty of Scaler School of Technology. All rights reserved.
