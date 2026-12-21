"""Comprehensive P1.1 tests for durable refresh-token families, replay detection, and Mongo/InMemory parity."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import copy
from datetime import datetime, timedelta, timezone
import threading
import uuid

from fastapi.testclient import TestClient
import pytest
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError, OperationFailure

from api.core.collections import Collections
from api.core.config import settings
from api.core.database import ensure_mongo_indexes
from api.core.in_memory_store import InMemoryStore, in_memory_store
from api.core.security import hash_token
from api.index import app
from api.repositories.memory import build_in_memory_repositories
from api.repositories.mongo import build_mongo_repositories


# ---------------------------------------------------------------------------
# Transactional Fake MongoDB supporting P1.1 session/history semantics
# ---------------------------------------------------------------------------
def _as_utc(val):
    if isinstance(val, datetime) and val.tzinfo is None:
        return val.replace(tzinfo=timezone.utc)
    return val


def _match_query(doc: dict, query: dict) -> bool:
    for key, cond in query.items():
        if key == "$or":
            if not any(_match_query(doc, sub) for sub in cond):
                return False
            continue
        if key == "$and":
            if not all(_match_query(doc, sub) for sub in cond):
                return False
            continue

        val = doc.get(key)
        if isinstance(cond, dict):
            if "$ne" in cond and val == cond["$ne"]:
                return False
            if "$gt" in cond:
                v_cmp, c_cmp = _as_utc(val), _as_utc(cond["$gt"])
                if v_cmp is None or not (v_cmp > c_cmp):
                    return False
            if "$lte" in cond:
                v_cmp, c_cmp = _as_utc(val), _as_utc(cond["$lte"])
                if v_cmp is None or not (v_cmp <= c_cmp):
                    return False
            if "$in" in cond:
                if isinstance(val, list):
                    if not any(item in cond["$in"] for item in val):
                        return False
                elif val not in cond["$in"]:
                    return False
        else:
            if isinstance(val, list):
                if cond not in val:
                    return False
            elif val != cond:
                return False
    return True


def _apply_update(doc: dict, update: dict) -> None:
    for field, val in update.get("$set", {}).items():
        doc[field] = copy.deepcopy(val)
    for field in update.get("$unset", {}):
        doc.pop(field, None)
    for field, inc in update.get("$inc", {}).items():
        doc[field] = int(doc.get(field) or 0) + int(inc)
    for field, val in update.get("$addToSet", {}).items():
        lst = doc.setdefault(field, [])
        if isinstance(val, dict) and "$each" in val:
            for item in val["$each"]:
                if item not in lst:
                    lst.append(item)
        elif val not in lst:
            lst.append(val)


class _FakeDeleteResult:
    def __init__(self, count: int):
        self.deleted_count = count


class _FakeUpdateResult:
    def __init__(self, matched: int, modified: int):
        self.matched_count = matched
        self.modified_count = modified


class _FakeInsertResult:
    def __init__(self, inserted_id):
        self.inserted_id = inserted_id


class _FakeMongoCollection:
    def __init__(self, name: str, lock: threading.RLock):
        self.name = name
        self._lock = lock
        self.docs: list[dict] = []
        self.indexes: list[tuple] = []
        self._unique_fields: set[str] = set()

    def create_index(self, keys, **kwargs):
        self.indexes.append((keys, kwargs))
        if kwargs.get("unique") and isinstance(keys, str):
            self._unique_fields.add(keys)
        return f"{keys}_1"

    def drop_index(self, name):
        return None

    def find_one(self, query=None, projection=None, session=None):
        with self._lock:
            for d in self.docs:
                if _match_query(d, query or {}):
                    return copy.deepcopy(d)
            return None

    def find(self, query=None, projection=None, session=None):
        with self._lock:
            matched = [copy.deepcopy(d) for d in self.docs if _match_query(d, query or {})]

        class _Cursor(list):
            def sort(self, *args, **kwargs):
                return self

            def limit(self, n):
                return _Cursor(self[:n])

        return _Cursor(matched)

    def insert_one(self, doc, session=None):
        with self._lock:
            new_doc = copy.deepcopy(doc)
            if "_id" not in new_doc:
                new_doc["_id"] = f"id_{uuid.uuid4().hex[:12]}"
            for uf in self._unique_fields:
                if uf in new_doc and new_doc[uf] is not None:
                    if any(existing.get(uf) == new_doc[uf] for existing in self.docs):
                        raise DuplicateKeyError(f"Duplicate key on {uf}")
            self.docs.append(new_doc)
            return _FakeInsertResult(new_doc["_id"])

    def find_one_and_update(self, query, update, session=None, return_document=ReturnDocument.AFTER, upsert=False):
        with self._lock:
            for d in self.docs:
                if _match_query(d, query):
                    before = copy.deepcopy(d)
                    _apply_update(d, update)
                    return copy.deepcopy(d) if return_document == ReturnDocument.AFTER else before
            return None

    def update_one(self, query, update, upsert=False, session=None):
        with self._lock:
            for d in self.docs:
                if _match_query(d, query):
                    _apply_update(d, update)
                    return _FakeUpdateResult(1, 1)
            if upsert:
                new_doc = {k: v for k, v in query.items() if not str(k).startswith("$")}
                _apply_update(new_doc, update)
                for field, val in update.get("$setOnInsert", {}).items():
                    new_doc.setdefault(field, copy.deepcopy(val))
                self.insert_one(new_doc)
                return _FakeUpdateResult(0, 1)
            return _FakeUpdateResult(0, 0)

    def update_many(self, query, update, session=None):
        with self._lock:
            matched = 0
            for d in self.docs:
                if _match_query(d, query) and isinstance(update, dict):
                    _apply_update(d, update)
                    matched += 1
            return _FakeUpdateResult(matched, matched)

    def delete_one(self, query, session=None):
        with self._lock:
            for i, d in enumerate(self.docs):
                if _match_query(d, query):
                    self.docs.pop(i)
                    return _FakeDeleteResult(1)
            return _FakeDeleteResult(0)

    def delete_many(self, query, session=None):
        with self._lock:
            before = len(self.docs)
            self.docs = [d for d in self.docs if not _match_query(d, query or {})]
            return _FakeDeleteResult(before - len(self.docs))

    def distinct(self, field, query=None):
        with self._lock:
            return list({d.get(field) for d in self.docs if _match_query(d, query or {}) and field in d})


class _FakeMongoSession:
    def __init__(self, tx_lock: threading.RLock):
        self._tx_lock = tx_lock

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def with_transaction(self, fn):
        with self._tx_lock:
            return fn(self)


class _FakeMongoClient:
    def __init__(self, tx_lock: threading.RLock):
        self._tx_lock = tx_lock
        self.start_session_calls = 0

    def start_session(self):
        self.start_session_calls += 1
        return _FakeMongoSession(self._tx_lock)


class _FakeMongoDB:
    def __init__(self, name: str = "fake_mongo_p1", with_client: bool = True):
        self.name = name
        self._lock = threading.RLock()
        self.client = _FakeMongoClient(self._lock) if with_client else None
        self._cols: dict[str, _FakeMongoCollection] = {}

    def __getitem__(self, name: str) -> _FakeMongoCollection:
        with self._lock:
            if name not in self._cols:
                self._cols[name] = _FakeMongoCollection(name, self._lock)
            return self._cols[name]


def _make_backend_bundle(kind: str):
    if kind == "memory":
        store = InMemoryStore()
        return kind, build_in_memory_repositories(store), store, None
    db = _FakeMongoDB()
    ensure_mongo_indexes(db)
    return kind, build_mongo_repositories(db), None, db


def _seed_user(repos, tag: str) -> dict:
    return repos.users.upsert_on_login(
        sub=f"sub_{tag}",
        email=f"{tag}.25bcs100@sst.scaler.com",
        display_name=f"User {tag}",
        avatar_url=None,
        batch_info={"batch_year": 2025, "year_of_study": 2, "max_allowed_term": 8},
        is_special=False,
    )


@pytest.mark.parametrize("backend_kind", ["memory", "mongo"])
def test_p11_refresh_token_lifecycle_all_scenarios(backend_kind: str):
    """Covers all 13 mandatory P1.1 scenarios with identical behavior in Memory and Mongo repos."""
    _, repos, store, db = _make_backend_bundle(backend_kind)
    now = datetime.now(timezone.utc)
    user = _seed_user(repos, f"p11_{backend_kind}")
    uid = user["user_id"]

    # Scenario 1: create_session sets family_id, absolute_expires_at, rotation_count=0, clamps expires_at
    far_exp = now + timedelta(days=90)
    abs_exp = now + timedelta(days=30)
    repos.users.create_session(uid, "h0", far_exp, absolute_expires_at=abs_exp)
    s0 = repos.users.get_active_session("h0")
    assert s0 is not None
    assert s0["family_id"]
    assert s0["rotation_count"] == 0
    assert s0.get("revocation_reason") is None
    assert _as_utc(s0["expires_at"]) <= abs_exp

    # Scenario 2 & 3: >20 rotations (26 hops) without 20-cap truncation; oldest ancestor replay still revokes
    cur_hash = "h0"
    for idx in range(1, 27):
        next_hash = f"h{idx}"
        outcome, rot_doc = repos.users.consume_refresh_session(
            cur_hash, next_hash, now + timedelta(days=7), grace_seconds=10
        )
        assert outcome == "rotated"
        assert rot_doc is not None and rot_doc["rotation_count"] == idx
        cur_hash = next_hash

    assert repos.users.get_active_session("h26") is not None
    # Verify lookup by any ancestor token hash works for h0..h26
    assert repos.users.get_session_by_any_token_hash("h0")["refresh_token_hash"] == "h26"
    assert repos.users.get_session_by_any_token_hash("h26")["refresh_token_hash"] == "h26"

    # Scenario 5a: Multi-hop ancestor h0 within 10s wall-clock is NOT 1-hop -> replay detected & revokes family
    replay_h0, _ = repos.users.consume_refresh_session("h0", "evil_h", now + timedelta(days=7), grace_seconds=10)
    assert replay_h0 == "reused"
    assert repos.users.get_active_session("h26") is None
    revoked_fam = repos.users.get_session_by_any_token_hash("h26")
    assert revoked_fam is not None
    assert revoked_fam["revoked_at"] is not None
    assert revoked_fam["revocation_reason"] == "replay_detected"

    # Replaying current token h26 on an already-revoked family returns "reused" (not "invalid")
    assert repos.users.consume_refresh_session("h26", "evil2", now + timedelta(days=7)) == ("reused", None)

    # Scenario 4: Concurrent 2-thread refresh race -> exact 1 winner ("rotated") + 1 grace ("grace")
    repos.users.create_session(uid, "race_0", now + timedelta(days=7))
    barrier = threading.Barrier(2)

    def _race_worker(idx: int):
        barrier.wait()
        return repos.users.consume_refresh_session(
            "race_0", f"race_1_{idx}", now + timedelta(days=7), grace_seconds=10
        )

    with ThreadPoolExecutor(max_workers=2) as pool:
        race_results = list(pool.map(_race_worker, [1, 2]))

    outcomes = [r[0] for r in race_results]
    assert sorted(outcomes) == ["grace", "rotated"]
    winner_doc = next(r[1] for r in race_results if r[0] == "rotated")
    winner_hash = winner_doc["refresh_token_hash"]
    assert repos.users.get_active_session(winner_hash) is not None

    # Scenario 5b: Strict 1-hop grace succeeds while replaced_by_hash == current refresh_token_hash
    g_outcome, g_doc = repos.users.consume_refresh_session(
        "race_0", "ignored", now + timedelta(days=7), grace_seconds=10
    )
    assert g_outcome == "grace" and g_doc is not None

    # Scenario 6: Mutating sess.previous_token_expires_at into past ends grace immediately via min(hist, sess)
    if store is not None:
        store.sessions[winner_hash]["previous_token_expires_at"] = now - timedelta(seconds=1)
    else:
        db[Collections.SESSIONS].update_one(
            {"refresh_token_hash": winner_hash},
            {"$set": {"previous_token_expires_at": now - timedelta(seconds=1)}},
        )
    expired_grace, _ = repos.users.consume_refresh_session(
        "race_0", "evil_after_grace", now + timedelta(days=7), grace_seconds=10
    )
    assert expired_grace == "reused"
    assert repos.users.get_active_session(winner_hash) is None

    # Scenario 7 & 8: grace_seconds=0 and revoke_on_replay=False (via rotate_session)
    repos.users.create_session(uid, "g0", now + timedelta(days=7))
    assert repos.users.rotate_session("g0", "g1", now + timedelta(days=7)) is True
    assert repos.users.rotate_session("g0", "g_loser", now + timedelta(days=7)) is False
    # revoke_on_replay=False did NOT revoke winner g1
    assert repos.users.get_active_session("g1") is not None
    # grace_seconds=0 with revoke_on_replay=True DOES deny grace and revoke
    zero_grace, _ = repos.users.consume_refresh_session(
        "g0", "g_evil", now + timedelta(days=7), grace_seconds=0, revoke_on_replay=True
    )
    assert zero_grace == "reused"
    assert repos.users.get_active_session("g1") is None

    # Scenario 9: Sliding expiry clamped by absolute_expires_at on rotation
    short_abs = now + timedelta(hours=2)
    repos.users.create_session(uid, "abs_0", now + timedelta(hours=1), absolute_expires_at=short_abs)
    abs_out, abs_doc = repos.users.consume_refresh_session("abs_0", "abs_1", now + timedelta(days=7))
    assert abs_out == "rotated" and abs_doc is not None
    assert _as_utc(abs_doc["expires_at"]) <= short_abs
    assert _as_utc(abs_doc["absolute_expires_at"]) == short_abs

    # Scenario 10 & 11: Expired session -> "invalid" (never "reused"); unknown hash -> "invalid"
    repos.users.create_session(uid, "exp_0", now + timedelta(hours=1))
    assert repos.users.consume_refresh_session("exp_0", "exp_1", now - timedelta(seconds=1))[0] == "rotated"
    assert repos.users.consume_refresh_session("exp_1", "exp_2", now + timedelta(days=1)) == ("invalid", None)
    assert repos.users.consume_refresh_session("exp_0", "exp_3", now + timedelta(days=1)) == ("invalid", None)
    assert repos.users.consume_refresh_session("totally_unknown", "x", now + timedelta(days=1)) == ("invalid", None)

    # Expired absolute_expires_at even with future expires_at -> "invalid"
    repos.users.create_session(uid, "exp_abs_0", now + timedelta(days=1), absolute_expires_at=now - timedelta(seconds=1))
    assert repos.users.consume_refresh_session("exp_abs_0", "exp_abs_1", now + timedelta(days=1)) == ("invalid", None)

    # Scenario 12: revoke_session by ancestor hash revokes current session with reason="user_logout"
    repos.users.create_session(uid, "rev_0", now + timedelta(days=7))
    repos.users.consume_refresh_session("rev_0", "rev_1", now + timedelta(days=7))
    repos.users.revoke_session("rev_0")
    assert repos.users.get_active_session("rev_1") is None
    rev_meta = repos.users.get_session_by_any_token_hash("rev_1")
    assert rev_meta is not None and rev_meta["revocation_reason"] == "user_logout"

    # Scenario 13: Pre-migration legacy session fallback (without refresh_token_history docs)
    legacy_doc = {
        "_id": "legacy_sess_1",
        "session_id": "legacy_sess_1",
        "user_id": uid,
        "refresh_token_hash": "leg_cur",
        "previous_refresh_token_hash": "leg_prev",
        "previous_token_expires_at": now + timedelta(seconds=30),
        "rotated_token_hashes": ["leg_ancient", "leg_prev"],
        "created_at": now - timedelta(days=1),
        "last_used_at": now,
        "expires_at": now + timedelta(days=6),
        "revoked_at": None,
    }
    if store is not None:
        store.sessions["leg_cur"] = dict(legacy_doc)
        store.sessions_by_id["legacy_sess_1"] = store.sessions["leg_cur"]
    else:
        db[Collections.SESSIONS].insert_one(legacy_doc)
    assert repos.users.consume_refresh_session("leg_prev", "x", now + timedelta(days=7), grace_seconds=10)[0] == "grace"
    assert repos.users.consume_refresh_session("leg_ancient", "x", now + timedelta(days=7), grace_seconds=10) == ("reused", None)
    assert repos.users.get_active_session("leg_cur") is None

    # Scenario 14: purge_expired_refresh_tokens removes expired & preserves active
    repos.users.create_session(uid, "keep_0", now + timedelta(days=7))
    repos.users.consume_refresh_session("keep_0", "keep_1", now + timedelta(days=7))
    purged = repos.users.purge_expired_refresh_tokens(now_utc=now)
    assert purged >= 1
    assert repos.users.get_active_session("keep_1") is not None
    assert repos.users.get_session_by_any_token_hash("keep_0") is not None
    assert repos.users.get_session_by_any_token_hash("exp_1") is None

    # Scenario 15: delete_cascade removes sessions, refresh_token_history, and csrf_tokens
    if db is not None:
        db[Collections.CSRF_TOKENS].insert_one({"token": "csrf_del_1", "sub": user["google_sub_id"]})
    repos.users.delete_cascade(uid, raw_id=user.get("_id"))
    assert repos.users.get_active_session("keep_1") is None
    assert repos.users.get_session_by_any_token_hash("keep_0") is None
    if db is not None:
        assert db[Collections.SESSIONS].find_one({"user_id": uid}) is None
        assert db[Collections.REFRESH_TOKEN_HISTORY].find_one({"user_id": uid}) is None
        assert db[Collections.CSRF_TOKENS].find_one({"sub": user["google_sub_id"]}) is None


def test_mongo_transaction_usage_and_standalone_fails_closed():
    """Verifies _MongoUsersRepo uses transactions and fails closed on standalone code-20 errors."""
    now = datetime.now(timezone.utc)

    # 1. Uses start_session + with_transaction when supported
    tx_db = _FakeMongoDB(with_client=True)
    repos = build_mongo_repositories(tx_db)
    repos.users.create_session("u_tx", "tx_0", now + timedelta(days=7))
    assert repos.users.consume_refresh_session("tx_0", "tx_1", now + timedelta(days=7))[0] == "rotated"
    assert tx_db.client.start_session_calls == 1

    # 2. Fails closed on OperationFailure code 20 (standalone MongoDB) without mutating sessions
    class _StandaloneSession:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def with_transaction(self, _fn):
            raise OperationFailure("Transaction numbers are only allowed on a replica set member", code=20)

    tx_db.client.start_session = lambda: _StandaloneSession()
    with pytest.raises(RuntimeError, match="replica set"):
        repos.users.consume_refresh_session("tx_1", "tx_2", now + timedelta(days=7))
    assert repos.users.get_active_session("tx_1") is not None
    assert repos.users.get_active_session("tx_2") is None

    # 3. Does NOT swallow non-code-20 OperationFailure
    class _HardFailureSession:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def with_transaction(self, _fn):
            raise OperationFailure("Unauthorized", code=13)

    tx_db.client.start_session = lambda: _HardFailureSession()
    with pytest.raises(OperationFailure):
        repos.users.consume_refresh_session("tx_1", "tx_2", now + timedelta(days=7))

    # 4. Works gracefully when non-production fake DB has no start_session
    no_tx_db = _FakeMongoDB(with_client=False)
    no_tx_repos = build_mongo_repositories(no_tx_db)
    no_tx_repos.users.create_session("u_notx", "nt_0", now + timedelta(days=7))
    assert no_tx_repos.users.consume_refresh_session("nt_0", "nt_1", now + timedelta(days=7))[0] == "rotated"


def test_logout_after_concurrent_refresh_rotation_revokes_family(monkeypatch):
    """
    End-to-end API test: Tab 1 rotates r0 -> r1 while Tab 2 still holds r0 and no access_token.
    Tab 2 calling POST /api/auth/logout with stale r0 + valid CSRF succeeds (204) and revokes r1.
    """
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "")
    monkeypatch.setattr(settings, "ALLOW_DEV_MOCK_LOGIN", True)

    client_tab1 = TestClient(app)
    login_resp = client_tab1.post(
        "/api/auth/google",
        json={"id_token": "mock:logoutrot.25bcs555@sst.scaler.com"},
    )
    assert login_resp.status_code == 200
    r0 = login_resp.cookies["refresh_token"]
    csrf = login_resp.json()["csrf_token"]

    # Tab 1 rotates r0 -> r1
    rot = client_tab1.post(
        "/api/auth/refresh",
        headers={"Cookie": f"refresh_token={r0}", "Origin": "http://localhost:5173"},
    )
    assert rot.status_code == 200
    r1 = rot.cookies["refresh_token"]
    assert r1 and r1 != r0

    # Tab 2 (access_token expired/absent, still holding old r0) logs out cleanly
    client_tab2 = TestClient(app)
    logout_res = client_tab2.post(
        "/api/auth/logout",
        headers={
            "Cookie": f"refresh_token={r0}",
            "x-csrf-token": csrf,
            "Origin": "http://localhost:5173",
        },
    )
    assert logout_res.status_code == 204
    assert in_memory_store.get_active_session(hash_token(r1)) is None

    # Winner r1 is now revoked -> refresh returns 401
    after_logout = client_tab1.post(
        "/api/auth/refresh",
        headers={"Cookie": f"refresh_token={r1}", "Origin": "http://localhost:5173"},
    )
    assert after_logout.status_code == 401


@pytest.mark.parametrize("backend_kind", ["memory", "mongo"])
def test_get_active_session_enforces_effective_abs_and_is_special_updates(backend_kind: str):
    """Legacy sessions without absolute_expires_at still respect absolute window, and upsert updates is_special."""
    _, repos, store, db = _make_backend_bundle(backend_kind)
    now = datetime.now(timezone.utc)
    sub = f"sub_abs_{backend_kind}"
    email = f"abs.{backend_kind}.25bcs701@sst.scaler.com"
    u1 = repos.users.upsert_on_login(
        sub=sub,
        email=email,
        display_name="Abs Test",
        avatar_url=None,
        batch_info={"batch_year": 2025, "year_of_study": 2, "max_allowed_term": 8},
        is_special=False,
    )
    assert u1["is_special"] is False
    u2 = repos.users.upsert_on_login(
        sub=sub,
        email=email,
        display_name="Abs Test",
        avatar_url=None,
        batch_info={"batch_year": 2025, "year_of_study": 2, "max_allowed_term": 16},
        is_special=True,
    )
    assert u2["is_special"] is True

    repos.users.create_session(u2["user_id"], "legacy_abs_h", now + timedelta(days=5))
    old_created = now - timedelta(days=40)
    if backend_kind == "memory":
        sess = store.sessions["legacy_abs_h"]
        sess["created_at"] = old_created
        sess.pop("absolute_expires_at", None)
    else:
        db["sessions"].update_one(
            {"refresh_token_hash": "legacy_abs_h"},
            {"$set": {"created_at": old_created}, "$unset": {"absolute_expires_at": ""}},
        )

    assert repos.users.get_active_session("legacy_abs_h") is None
