"""Shared lecture bundle fixture helpers for tests and live workerd probing."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict

# Valid 1x1 transparent PNG
_PNG_1X1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\rIDATx\x9cc`\x00\x00\x00\x02"
    b"\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
)


def fixture_asset_files(variant: str = "v1") -> Dict[str, bytes]:
    html = (
        f"<!doctype html><html><head><meta charset='utf-8'>"
        f"<link rel='stylesheet' href='./assets/style.css'>"
        f"<script type='module' src='./assets/app.js'></script></head>"
        f"<body><h1>Fixture {variant}</h1>"
        f"<img src='./assets/diagram.svg'><img src='./assets/photo.png'></body></html>"
    ).encode("utf-8")
    return {
        "index.html": html,
        "assets/app.js": f"console.log('fixture-{variant}');\n".encode("utf-8"),
        "assets/style.css": f"body {{ color: #111; /* {variant} */ }}\n".encode("utf-8"),
        "assets/diagram.svg": f"<svg xmlns='http://www.w3.org/2000/svg'><text>{variant}</text></svg>".encode("utf-8"),
        "assets/photo.png": _PNG_1X1,
        "assets/font.woff2": b"wOF2" + bytes(60),
        "assets/data.json": json.dumps({"variant": variant}).encode("utf-8"),
    }


def write_bundle(
    target_dir: Path,
    note_id: str,
    files: Dict[str, bytes],
    *,
    title: str = "Fixture Assets",
    subject_code: str = "CN",
    term: str = "Term 5",
) -> dict:
    target_dir.mkdir(parents=True, exist_ok=True)
    manifest_files = []
    for rel in sorted(files.keys()):
        data = files[rel]
        dest = target_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        manifest_files.append(
            {
                "path": rel,
                "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        )

    bundle_hasher = hashlib.sha256()
    for entry in manifest_files:
        bundle_hasher.update(f"{entry['path']}:{entry['bytes']}:{entry['sha256']}\n".encode("utf-8"))

    manifest = {
        "schema_version": 1,
        "note_id": note_id,
        "title": title,
        "subject_code": subject_code,
        "term": term,
        "bridge_protocol_version": 1,
        "entry_file": "index.html",
        "bundle_checksum": bundle_hasher.digest().hex(),
        "files": manifest_files,
    }
    (target_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
    return manifest


def add_published_version(
    published_dir: Path,
    note_id: str,
    version: int,
    files: Dict[str, bytes],
    *,
    title: str = "Fixture Assets",
    subject_code: str = "CN",
    term: str = "Term 5",
) -> dict:
    v_dir = published_dir / note_id / f"v{version}"
    manifest = write_bundle(v_dir, note_id, files, title=title, subject_code=subject_code, term=term)
    manifest_bytes = (v_dir / "manifest.json").stat().st_size
    total_bytes = sum(f["bytes"] for f in manifest["files"]) + manifest_bytes

    index_path = published_dir / "index.json"
    if index_path.is_file():
        index_data = json.loads(index_path.read_text(encoding="utf-8"))
    else:
        index_data = {"schema_version": 1, "lectures": {}}

    entries = index_data["lectures"].get(note_id, [])
    entries.append(
        {
            "version": version,
            "bundle_checksum": manifest["bundle_checksum"],
            "file_count": len(manifest["files"]) + 1,
            "total_bytes": total_bytes,
            "released_at": datetime.now(timezone.utc).isoformat(),
            "source_commit": None,
        }
    )
    index_data["lectures"][note_id] = entries
    published_dir.mkdir(parents=True, exist_ok=True)
    index_path.write_text(json.dumps(index_data, indent=2) + "\n", encoding="utf-8", newline="\n")
    return manifest
