"""Tests for `scripts/publish_lecture.py` metadata activation, rollback, and `worker_assets` mode."""

from __future__ import annotations

import pytest

from api.core.config import settings
from api.core.database import in_memory_store
from api.core.seeder import ensure_in_memory_seeded
from api.storage import BundleValidationError, LocalFilesystemStorage
from scripts.lecture_fixtures import add_published_version, fixture_asset_files
from scripts.publish_lecture import publish_lecture


def test_publish_lecture_local_activation_and_rollback(tmp_path, monkeypatch):
    ensure_in_memory_seeded()
    storage_dir = tmp_path / "local_store"
    pub_dir = tmp_path / "published"

    add_published_version(pub_dir, "fixture-reg", 1, fixture_asset_files("v1"))
    add_published_version(pub_dir, "fixture-reg", 2, fixture_asset_files("v2"))

    monkeypatch.setattr(settings, "LECTURE_STORAGE_BACKEND", "local")
    monkeypatch.setattr(settings, "LECTURE_STORAGE_LOCAL_DIR", str(storage_dir))

    try:
        doc1 = publish_lecture("fixture-reg", version=1, actor="tester", published_dir=pub_dir)
        assert doc1["html_package"]["current_version"] == 1
        assert [v["version"] for v in doc1["html_package"]["versions"]] == [1]

        doc2 = publish_lecture("fixture-reg", version=2, actor="tester", published_dir=pub_dir)
        assert doc2["html_package"]["current_version"] == 2
        assert [v["version"] for v in doc2["html_package"]["versions"]] == [1, 2]

        # Rollback via --version 1
        doc_rb = publish_lecture("fixture-reg", version=1, actor="tester", published_dir=pub_dir)
        assert doc_rb["html_package"]["current_version"] == 1
        assert [v["version"] for v in doc_rb["html_package"]["versions"]] == [1, 2]

        # Idempotent repeat publish
        doc_repeat = publish_lecture("fixture-reg", version=1, actor="tester", published_dir=pub_dir)
        assert doc_repeat["html_package"]["current_version"] == 1
        assert len(doc_repeat["html_package"]["versions"]) == 2

        storage = LocalFilesystemStorage(storage_dir)
        assert storage.exists("lectures/fixture-reg/versions/1/index.html")
        assert storage.exists("lectures/fixture-reg/versions/2/index.html")
    finally:
        in_memory_store.delete_note("fixture-reg")


def test_publish_lecture_worker_assets_never_calls_storage(tmp_path, monkeypatch):
    ensure_in_memory_seeded()
    pub_dir = tmp_path / "published"
    add_published_version(pub_dir, "fixture-wa", 1, fixture_asset_files("v1"))

    monkeypatch.setattr(settings, "LECTURE_STORAGE_BACKEND", "worker_assets")

    def _boom():
        raise AssertionError("get_content_storage() must not be called for worker_assets")

    monkeypatch.setattr("scripts.publish_lecture.get_content_storage", _boom)

    try:
        doc = publish_lecture("fixture-wa", actor="ci-bot", published_dir=pub_dir)
        assert doc["content_format"] == "html_package"
        assert doc["html_package"]["current_version"] == 1
        assert doc["html_package"]["storage_prefix"] == "lectures/fixture-wa/versions/1"
    finally:
        in_memory_store.delete_note("fixture-wa")


def test_publish_lecture_rejects_checksum_conflict_for_existing_version(tmp_path, monkeypatch):
    ensure_in_memory_seeded()
    pub_dir = tmp_path / "published"
    add_published_version(pub_dir, "fixture-conflict", 1, fixture_asset_files("v1"))

    monkeypatch.setattr(settings, "LECTURE_STORAGE_BACKEND", "worker_assets")

    try:
        publish_lecture("fixture-conflict", version=1, actor="tester", published_dir=pub_dir)

        # Rewrite published v1 with different bytes/checksum
        pub_dir2 = tmp_path / "published2"
        add_published_version(pub_dir2, "fixture-conflict", 1, fixture_asset_files("v1-mutated"))
        with pytest.raises(BundleValidationError):
            publish_lecture("fixture-conflict", version=1, actor="tester", published_dir=pub_dir2)
    finally:
        in_memory_store.delete_note("fixture-conflict")
