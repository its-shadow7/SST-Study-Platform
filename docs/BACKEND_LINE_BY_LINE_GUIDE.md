# Complete Backend Reading Guide (Topological Order)

This guide maps **all 36 Python files (5,629 total lines / 4,842 non-blank lines)** inside [`api/`](../api/) in **strict topological import order**.

Reading in topological order guarantees that **every top-level `from api... import ...` statement points only to files you have already read line by line**. You never have to jump back and forth guessing what a helper, model, schema, or repository interface does.

> **Prerequisite:** Keep [`api/requirements.txt`](../api/requirements.txt) (11 lines) open beside you so you know the third-party libraries (`fastapi`, `pydantic`, `pymongo`, `httpx`, `PyJWT`, etc.) before reading Layer 0.

---

## Dependency Architecture at a Glance

```mermaid
flowchart TD
    L0["Layer 0: Pure Leaves (collections, config, schemas/*, repositories/base.py)"]
    L1["Layer 1: Leaf Adapters (in_memory_store, upstash, moderation_providers, repositories/collections)"]
    L2["Layer 2: Core Infra (seeder, rate_limiter, database, security)"]
    L3["Layer 3: Storage Adapters (repositories/memory.py, repositories/mongo/{common,users,content,community,workspace}.py)"]
    L4["Layer 4: Repository Factory (repositories/mongo/__init__.py, repositories/__init__.py)"]
    L5["Layer 5: Auth & Note Access Dependencies (core/dependencies.py, core/__init__.py)"]
    L6["Layer 6: 7 Route Modules (notifications, scratchpad, moderation, notes, quizzes, comments, auth)"]
    L7["Layer 7: Router Barrel & App Entry (routes/__init__.py, api/index.py)"]

    L0 --> L1
    L0 --> L2
    L1 --> L2
    L2 --> L3
    L3 --> L4
    L4 --> L5
    L5 --> L6
    L6 --> L7
```

### Key Structural Insights Before You Read Line 1

1. **Zero top-level circular imports:** All 36 files form a clean Directed Acyclic Graph (DAG) at module import time.
2. **Two intentional deferred (function-body) import edges:**
   - **`api/core/database.py` <-> `api/core/security.py`:** `database.py` lazily imports `is_dev_mock_login_allowed` inside `get_db_or_fail()` so non-production `MONGODB_URI` errors can fail closed or fall back intentionally without creating a circular import, while `security.py` lazily imports `get_mongo_db()` inside its nonce and CSRF helpers (`generate_login_nonce`, `consume_login_nonce`, `generate_csrf_token`, `validate_csrf`, `invalidate_csrf_token`) to share durable token state in MongoDB.
   - **`api/routes/auth.py` -> `api/index.py`:** `auth.py` defines an async `check_rate_limit()` wrapper that lazily does `import api.index` and checks `getattr(api.index, "check_rate_limit", ...)`. This lets tests monkeypatch `api.index.check_rate_limit` (sync or async, handled via `inspect.isawaitable`) cleanly without causing a top-level import cycle with `api/index.py`.
3. **Why `api/repositories/base.py` sits at Layer 0:** `base.py` defines Python `typing.Protocol` interfaces and `RepositoryBundle` using zero `api.*` imports, decoupling route handlers from `InMemoryStore` vs. PyMongo completely.

---

## Master Topological Reading Checklist (Files #1–#36)

| Step | Layer | File | Lines | Direct `api.*` Imports |
| ---: | :--- | :--- | ---: | :--- |
| 1 | Layer 0 | [`api/core/collections.py`](../api/core/collections.py) | 15 | None |
| 2 | Layer 0 | [`api/core/config.py`](../api/core/config.py) | 179 | None |
| 3 | Layer 0 | [`api/schemas/note.py`](../api/schemas/note.py) | 148 | None |
| 4 | Layer 0 | [`api/schemas/auth.py`](../api/schemas/auth.py) | 66 | None |
| 5 | Layer 0 | [`api/schemas/comment.py`](../api/schemas/comment.py) | 100 | None |
| 6 | Layer 0 | [`api/schemas/quiz.py`](../api/schemas/quiz.py) | 38 | None |
| 7 | Layer 0 | [`api/schemas/scratchpad.py`](../api/schemas/scratchpad.py) | 34 | None |
| 8 | Layer 0 | [`api/schemas/__init__.py`](../api/schemas/__init__.py) | 89 | `schemas.*` |
| 9 | Layer 0 | [`api/repositories/base.py`](../api/repositories/base.py) | 129 | None |
| 10 | Layer 1 | [`api/repositories/collections.py`](../api/repositories/collections.py) | 3 | `core.collections` |
| 11 | Layer 1 | [`api/core/in_memory_store.py`](../api/core/in_memory_store.py) | 663 | `core.config` |
| 12 | Layer 1 | [`api/core/upstash.py`](../api/core/upstash.py) | 127 | `core.config` |
| 13 | Layer 1 | [`api/core/moderation_providers.py`](../api/core/moderation_providers.py) | 113 | `core.config` |
| 14 | Layer 2 | [`api/core/seeder.py`](../api/core/seeder.py) | 79 | `core.collections`, `core.in_memory_store` |
| 15 | Layer 2 | [`api/core/rate_limiter.py`](../api/core/rate_limiter.py) | 184 | `core.config`, `core.upstash` |
| 16 | Layer 2 | [`api/core/database.py`](../api/core/database.py) | 125 | `core.{collections,config,in_memory_store,seeder}` *(lazy: `core.security`)* |
| 17 | Layer 2 | [`api/core/security.py`](../api/core/security.py) | 559 | `core.{collections,config,upstash}` *(lazy: `core.database`)* |
| 18 | Layer 3 | [`api/repositories/memory.py`](../api/repositories/memory.py) | 368 | `core.database`, `repositories.base` |
| 19 | Layer 3 | [`api/repositories/mongo/common.py`](../api/repositories/mongo/common.py) | 67 | `repositories.collections` |
| 20 | Layer 3 | [`api/repositories/mongo/users.py`](../api/repositories/mongo/users.py) | 235 | `repositories.collections`, `repositories.mongo.common` |
| 21 | Layer 3 | [`api/repositories/mongo/content.py`](../api/repositories/mongo/content.py) | 106 | `core.database`, `repositories.collections`, `schemas.note` |
| 22 | Layer 3 | [`api/repositories/mongo/community.py`](../api/repositories/mongo/community.py) | 327 | `repositories.collections`, `repositories.mongo.common` |
| 23 | Layer 3 | [`api/repositories/mongo/workspace.py`](../api/repositories/mongo/workspace.py) | 84 | `repositories.collections` |
| 24 | Layer 4 | [`api/repositories/mongo/__init__.py`](../api/repositories/mongo/__init__.py) | 34 | `repositories.base`, `repositories.mongo.*` |
| 25 | Layer 4 | [`api/repositories/__init__.py`](../api/repositories/__init__.py) | 27 | `core.database`, `repositories.{base,collections,memory,mongo}` |
| 26 | Layer 5 | [`api/core/dependencies.py`](../api/core/dependencies.py) | 129 | `core.{config,database,security}`, `repositories`, `schemas.note` |
| 27 | Layer 5 | [`api/core/__init__.py`](../api/core/__init__.py) | 58 | `core.{config,database,dependencies,rate_limiter,security}` |
| 28 | Layer 6 | [`api/routes/notifications.py`](../api/routes/notifications.py) | 52 | `core.{dependencies,security}`, `repositories`, `schemas.comment` |
| 29 | Layer 6 | [`api/routes/scratchpad.py`](../api/routes/scratchpad.py) | 86 | `core.{dependencies,rate_limiter,security}`, `repositories`, `schemas.scratchpad` |
| 30 | Layer 6 | [`api/routes/moderation.py`](../api/routes/moderation.py) | 120 | `core.{dependencies,security}`, `repositories`, `schemas.comment` |
| 31 | Layer 6 | [`api/routes/notes.py`](../api/routes/notes.py) | 137 | `core.{config,dependencies,security}`, `repositories`, `schemas.note` |
| 32 | Layer 6 | [`api/routes/quizzes.py`](../api/routes/quizzes.py) | 187 | `core.{dependencies,security}`, `repositories`, `schemas.{note,quiz}` |
| 33 | Layer 6 | [`api/routes/comments.py`](../api/routes/comments.py) | 304 | `core.{config,dependencies,moderation_providers,rate_limiter,security}`, `repositories`, `schemas.comment` |
| 34 | Layer 6 | [`api/routes/auth.py`](../api/routes/auth.py) | 427 | `core.{config,dependencies,rate_limiter,security}`, `repositories`, `schemas.auth` *(lazy: `api.index`)* |
| 35 | Layer 7 | [`api/routes/__init__.py`](../api/routes/__init__.py) | 17 | `routes.*` |
| 36 | Layer 7 | [`api/index.py`](../api/index.py) | 213 | `core.*`, `repositories`, `routes` |

---

## Layer-by-Layer Deep Reading Notes & Insights

### Layer 0 — Pure Leaves (798 lines across 9 files)
Every file here has **zero internal dependencies** outside `api/schemas/__init__.py`.

1. **[`api/core/collections.py`](../api/core/collections.py) (15 lines)**
   - **What it defines:** `Collections` class holding the 11 canonical MongoDB collection names.
   - **Insight:** Kept isolated so `database.py`, `security.py`, `repositories/mongo/*`, and root CLI scripts (`scripts/seed_db.py`, `clean_db.py`, `set_role.py`) share one source of truth with zero connection side effects.
2. **[`api/core/config.py`](../api/core/config.py) (179 lines)**
   - **What it defines:** Env readers (`_env_bool`, `_env_int`, `_env_str`), Pydantic `BaseModel` `Settings` (`TOTAL_TERMS`, `TERMS_PER_YEAR`, `ACADEMIC_START_MONTH`, `GOOGLE_ALLOWED_HD`, `COOKIE_SECURE`, `COOKIE_SAMESITE`, `APP_ORIGIN`, `is_production`), and `validate_production_invariants()`.
   - **Insight:** `validate_production_invariants()` enforces both required secrets (`JWT_*`, `MONGODB_URI`, `UPSTASH_*`, `GOOGLE_CLIENT_ID`, rejecting whitespace) **and** safe deployment flags (`COOKIE_SECURE=True`, `ALLOW_DEV_MOCK_LOGIN=False`, non-localhost `APP_ORIGIN`).
3. **[`api/schemas/note.py`](../api/schemas/note.py) (148L)** -> **[`auth.py`](../api/schemas/auth.py) (66L)** -> **[`comment.py`](../api/schemas/comment.py) (100L)** -> **[`quiz.py`](../api/schemas/quiz.py) (38L)** -> **[`scratchpad.py`](../api/schemas/scratchpad.py) (34L)** -> **[`__init__.py`](../api/schemas/__init__.py) (89L)**
   - **Insight on `note.py`:** `_normalize_note_payload()` and `QuizQuestion.normalize_legacy_fields` allow `NoteDocument` / `NoteQuiz` to accept both legacy array quizzes (`question_id`, `correct_answer`) and canonical quiz objects seamlessly.
   - **Insight on `quiz.py`:** `SaveQuizAttemptRequest` accepts only `selected_answers`, `checked_questions`, and `is_completed`—no client score fields are trusted.
4. **[`api/repositories/base.py`](../api/repositories/base.py) (129 lines)**
   - **What it defines:** 7 structural `Protocol` contracts bundled into `RepositoryBundle`.
   - **Insight:** Notice `UsersRepository.rotate_session(...) -> bool` returns whether atomic rotation succeeded, and `UsersRepository.delete_cascade(...)` documents the exact private-delete + public-thread-anonymization contract.

---

### Layer 1 — Leaf Infrastructure & Adapters (906 lines across 4 files)

10. **[`api/repositories/collections.py`](../api/repositories/collections.py) (3 lines)** — Re-export bridge for repository modules.
11. **[`api/core/in_memory_store.py`](../api/core/in_memory_store.py) (663 lines)**
    - **What it defines:** `InMemoryStore` + singleton `in_memory_store` and `is_special_email()`.
    - **Insights:**
      - `rotate_session()` acquires `self._session_lock` to perform atomic check-and-rotate parity with MongoDB.
      - `delete_user()` deletes private collections (`users`, `sessions`, `bookmarks`, `scratchpads`, `quiz_attempts`, `notifications`), scrubs `user_id` from comment vote/report arrays, iteratively hard-deletes leaf comments, and redacts/anonymizes (`user_id="[deleted]"`, `content="[Deleted]"`) any parent comment anchoring peer replies plus audit-log references.
12. **[`api/core/upstash.py`](../api/core/upstash.py) (127 lines)**
    - **What it defines:** `is_upstash_configured()`, `upstash_exec()`, `post_upstash_command_async()` / `_sync()`, and `post_upstash_pipeline_async()` / `_sync()` sharing `_raise_on_upstash_http_error()`.
    - **Insight:** Uses `httpx` against Upstash Redis's HTTP REST API (`/` for single commands like `EVAL`, `/pipeline` for batches) so Vercel serverless functions never exhaust TCP sockets. Raises HTTP `503` fail-closed on upstream errors or 429 quota exhaustion.
13. **[`api/core/moderation_providers.py`](../api/core/moderation_providers.py) (113 lines)**
    - **What it defines:** `ModerationProvider`, `SpamHeuristicProvider`, `OpenAIModerationProvider`, `CompositeModerationPipeline`.
    - **Insight:** Runs deterministic local heuristics first before external OpenAI moderation calls.

---

### Layer 2 — Seeder, Rate Limiter, Database Lifecycle & Security Core (947 lines across 4 files)

14. **[`api/core/seeder.py`](../api/core/seeder.py) (79 lines)**
    - **What it defines:** `seed_initial_notes(db=None)` scanning `content/fixtures/**/*.json`.
    - **Insight:** Always populates `in_memory_store`, and when `db` is passed performs MongoDB `$setOnInsert` bulk upserts so manual Studio edits in MongoDB aren't overwritten on boot.
15. **[`api/core/rate_limiter.py`](../api/core/rate_limiter.py) (184 lines)**
    - **What it defines:** `_SLIDING_WINDOW_LUA_SCRIPT`, `_build_sliding_window_eval_command`, `check_upstash_rate_limit_async` / sync, thread-safe `check_in_memory_rate_limit`, `enforce_rate_limit`, `check_rate_limit_async`, `check_rate_limit`.
    - **Insight:** Executes an atomic Redis Lua `EVAL` script (`ZREMRANGEBYSCORE` -> `ZCARD` -> conditional `ZADD` + `EXPIRE`), preventing race conditions under concurrent bursts and ensuring rejected requests do not pollute the sliding window.
16. **[`api/core/database.py`](../api/core/database.py) (125 lines)**
    - **What it defines:** `_ensure_mongo_indexes(db)`, `get_mongo_db()`, `get_db_or_fail()`, re-exports `InMemoryStore`/`in_memory_store`/`seed_initial_notes`, and runs startup `seed_initial_notes(None)` on import.
    - **Insight:** `get_db_or_fail()` fails closed with HTTP `503` whenever `db is None` in production (even if `MONGODB_URI` is empty) or when `MONGODB_URI` is unreachable outside local mock dev mode.
17. **[`api/core/security.py`](../api/core/security.py) (559 lines)**
    - **What it defines:** `extract_batch_info()`, login nonces (`generate_login_nonce`, `consume_login_nonce`), `is_dev_mock_login_allowed()`, `verify_google_id_token()`, RS256 JWT helpers (`_derive_kid`, `create_access_jwt`, `decode_access_jwt`), refresh hash helpers, CSRF lifecycle, and auth cookie helpers.
    - **Insights:**
      - `verify_google_id_token()` **requires** a valid matching one-time `nonce` for every real (non-mock) Google ID token (and verifies/consumes `nonce` when supplied to dev `mock:` tokens).
      - Nonces and CSRF tokens persist across **In-Memory -> Upstash Redis -> MongoDB** (via lazy `get_mongo_db()`).

---

### Layer 3 — Concrete Storage Repositories (1,187 lines across 6 files)

Read [`api/repositories/memory.py`](../api/repositories/memory.py) (368 lines) alongside the modular [`api/repositories/mongo/`](../api/repositories/mongo/) submodules:
- **#18 [`api/repositories/memory.py`](../api/repositories/memory.py) (368 lines):** Thin adapter wrapping `in_memory_store` to satisfy all 7 `Protocol` interfaces.
- **#19 [`api/repositories/mongo/common.py`](../api/repositories/mongo/common.py) (67 lines):** `_id_query()` (handles ObjectId + string `_id`) and `_author_lookup_stages()` (reusable `$lookup` author projection).
- **#20 [`api/repositories/mongo/users.py`](../api/repositories/mongo/users.py) (235 lines):** `_MongoUsersRepo` — inspect atomic `rotate_session()` (`modified_count == 1` with `revoked_at: None` and `expires_at > now_utc`) and `delete_cascade()` (matching `InMemoryStore.delete_user` deletion/anonymization semantics).
- **#21 [`api/repositories/mongo/content.py`](../api/repositories/mongo/content.py) (106 lines):** `_MongoBookmarksRepo` and `_MongoNotesRepo`.
- **#22 [`api/repositories/mongo/community.py`](../api/repositories/mongo/community.py) (327 lines):** `_MongoCommentsRepo` (table-driven atomic vote transitions, threaded `delete`, time-windowed `report`, moderation queue & audit logs) and `_MongoNotificationsRepo`.
- **#23 [`api/repositories/mongo/workspace.py`](../api/repositories/mongo/workspace.py) (84 lines):** `_MongoQuizzesRepo` and `_MongoScratchpadsRepo`.

---

### Layer 4 — Mongo Barrel & Repository Selection Factory (61 lines across 2 files)

24. **[`api/repositories/mongo/__init__.py`](../api/repositories/mongo/__init__.py) (34 lines)** — Assembles `build_mongo_repositories(db)` from the 7 repo classes.
25. **[`api/repositories/__init__.py`](../api/repositories/__init__.py) (27 lines)** — `get_repositories()` calls `get_db_or_fail()` and returns either Mongo or InMemory repositories.

---

### Layer 5 — Auth, Role & Note-Access Dependencies (187 lines across 2 files)

26. **[`api/core/dependencies.py`](../api/core/dependencies.py) (129 lines)**
    - **What it defines:** `get_current_student()`, `require_roles()`, `require_moderator()`, `get_user_max_allowed_term()`, and `require_note_access()`.
    - **Insights:**
      - `get_current_student()` validates the RS256 JWT (`access_token` cookie or Bearer header) and loads the live user record from `get_repositories().users` so deletions/role changes apply immediately.
      - `require_note_access()` is the **single authorization gate** verifying note existence (`404`), term eligibility (`403`), and `approval_status == "approved"` (`403`) across notes, comments, quizzes, scratchpads, bookmarks, and legacy shims.
27. **[`api/core/__init__.py`](../api/core/__init__.py) (58 lines)** — Package barrel exports.

---

### Layer 6 — Route Handlers (1,313 lines across 7 files)

28. **[`api/routes/notifications.py`](../api/routes/notifications.py) (52 lines)** — `APIRouter(prefix="/api/notifications")`: `GET /`, `PATCH /{notif_id}/read`, `POST /mark-all-read`.
29. **[`api/routes/scratchpad.py`](../api/routes/scratchpad.py) (86 lines)** — `GET /api/scratchpads/summary`, `GET /api/notes/{note_id}/scratchpad`, `PUT /api/notes/{note_id}/scratchpad` (enforces `validate_csrf`, `require_note_access`, and 30/min save rate limit).
30. **[`api/routes/moderation.py`](../api/routes/moderation.py) (120 lines)** — `APIRouter(prefix="/api/moderation")`: `GET /queue`, `POST /queue/{comment_id}/resolve`, `GET /audit-log` (RBAC via `require_roles(["moderator", "admin"])`).
31. **[`api/routes/notes.py`](../api/routes/notes.py) (137 lines)** — `APIRouter(prefix="/api/notes")`: `GET /`, `GET /{note_id}`, `POST /`, `PUT /{note_id}`, `DELETE /{note_id}` (shared `get_user_max_allowed_term` & `require_note_access`).
32. **[`api/routes/quizzes.py`](../api/routes/quizzes.py) (187 lines)** — `GET/PUT/DELETE /api/notes/{note_id}/quiz/attempt`, `GET /api/users/me/quiz-stats`.
    - **Insight:** `_grade_quiz_attempt()` validates every `question_id` and `option_id` against the note's quiz schema (`422` on tampering), computes `score`, `total_questions`, and `percentage` strictly on the server, and grants `is_completed=True` only once all questions are answered and checked.
33. **[`api/routes/comments.py`](../api/routes/comments.py) (304 lines)** — `GET/POST /api/notes/{note_id}/comments`, `POST /api/comments/{comment_id}/vote`, `DELETE /api/comments/{comment_id}`, `POST /api/comments/{comment_id}/report`.
    - **Insight:** Every note-scoped and comment-scoped action enforces `require_note_access`, and `create_comment` rejects cross-note parent replies (`parent["note_id"] != clean_note_id`) with `400 Bad Request`.
34. **[`api/routes/auth.py`](../api/routes/auth.py) (427 lines)** — Nonce, Google login, refresh rotation, logout, `/api/users/me`, public profiles, cascade account deletion, and note-gated bookmarks.
    - **Insights:**
      - `login_google()` validates origin and verifies the Google token + nonce **before** resolving `get_repositories()`.
      - `refresh_session()` checks the boolean return of `repos.users.rotate_session(...)` and aborts with `401` before minting cookies if rotation lost a concurrency race or token was replayed.

---

### Layer 7 — Application Assembly (230 lines across 2 files)

35. **[`api/routes/__init__.py`](../api/routes/__init__.py) (17 lines)** — Re-exports all 7 domain routers.
36. **[`api/index.py`](../api/index.py) (213 lines)** — Root of the backend DAG:
    - `lifespan(app)` aborts startup (`RuntimeError`) if `settings.validate_production_invariants()` reports errors or if `db is None` in production, then seeds notes.
    - `CORSMiddleware` (`GET`, `POST`, `PUT`, `PATCH`, `DELETE`, `OPTIONS`), unified JSON exception handlers, `/api/health`, `/api/curriculum/config`, secured legacy `/data/notes*` shims (`get_user_max_allowed_term` + `require_note_access`), and 7 mounted routers.

---

## Suggested 5-Session Study Schedule

- **Session 1 (Layers 0–1, 1,704 lines):** Fast read — schemas, settings, repository protocols, `InMemoryStore`, Upstash REST client, moderation providers.
- **Session 2 (Layer 2, 947 lines):** Deep focus — fixture seeder, atomic Lua sliding-window rate limiter, fail-closed `database.py`, JWT/CSRF/nonce/batch logic in `security.py`.
- **Session 3 (Layers 3–5, 1,435 lines):** Compare `memory.py` vs. `mongo/{common,users,content,community,workspace}.py` side-by-side, then `repositories/__init__.py` and `dependencies.py`.
- **Session 4 (Layer 6, 1,313 lines):** All 7 route files from `notifications.py` (52L) up to `auth.py` (427L).
- **Session 5 (Layer 7 + Tests, 230L + suite):** `routes/__init__.py` + `index.py`, then read [`tests/`](../tests/) (`test_architecture_improvements.py`, `test_api_auth_bookmarks.py`, `test_notes_api.py`, `test_comments.py`, `test_scratchpad.py`) — 62 backend specs documenting every invariant.
