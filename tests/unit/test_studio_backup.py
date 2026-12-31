"""Unit tests for consistent Studio backup and restore (#1532)."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from pathlib import Path

import pytest

from owner_build_studio.__main__ import main as studio_main
from owner_build_studio.backup import create_backup, restore_backup
from owner_build_studio.decks import RevisionCard, create_revision
from owner_build_studio.store import DATABASE_NAME, DataClass, StudioStore


def _seed_store(data_dir: Path) -> tuple[str, int, int]:
    store = StudioStore.open(data_dir)
    try:
        src = store.register_source(
            data_class=DataClass.NORMALIZED_SOURCE,
            title="backup_test_source",
            sha256="0" * 64,
        )
        store.connection.execute(
            "INSERT OR IGNORE INTO card(card_id, oracle_name, color_identity, source_id) "
            "VALUES ('c_chulane', 'Chulane, Teller of Tales', 'WUG', ?)",
            (src,),
        )
        store.connection.execute(
            "INSERT OR IGNORE INTO card(card_id, oracle_name, color_identity, source_id) "
            "VALUES ('c_forest', 'Forest', 'G', ?)",
            (src,),
        )
        cards = [
            RevisionCard("c_chulane", 1, "commander"),
            RevisionCard("c_forest", 99, "main"),
        ]
        rev_id = create_revision(
            store,
            deck_id="chulane-test",
            name="Chulane Test",
            cards=cards,
        )
        store.connection.execute(
            "INSERT OR REPLACE INTO card_mark(card_id, favorite, excluded, note, updated_at) "
            "VALUES(?, ?, ?, ?, ?)",
            ("c_forest", 1, 0, "Basis-Land", "2026-11-18T00:00:00Z"),
        )
        store.connection.commit()
        rev_count = int(
            store.connection.execute("SELECT COUNT(*) FROM deck_revision").fetchone()[0]
        )
        mark_count = int(store.connection.execute("SELECT COUNT(*) FROM card_mark").fetchone()[0])
        return rev_id, rev_count, mark_count
    finally:
        store.close()


def test_backup_creates_timestamped_folder_with_checksums_and_excludes_engine_and_images(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data_dir = tmp_path / "studio_data"
    backup_root = tmp_path / "backups"
    _seed_store(data_dir)

    # Engine JAR and image cache must NOT be copied into backups
    (data_dir / "engine").mkdir(parents=True)
    (data_dir / "engine" / "xmage-engine-bridge.jar").write_bytes(b"jar-bytes")
    (data_dir / "images").mkdir(parents=True)
    (data_dir / "images" / "card.jpg").write_bytes(b"img-bytes")

    rc = studio_main(["--data", str(data_dir), "backup", "--to", str(backup_root), "--json"])
    assert rc == 0
    manifest = json.loads(capsys.readouterr().out)
    backup_dir = Path(str(manifest["backup_dir"]))
    assert backup_dir.is_dir()
    assert backup_dir.name.startswith("commander-studio-backup-")
    assert (backup_dir / DATABASE_NAME).is_file()
    assert not (backup_dir / "engine").exists()
    assert not (backup_dir / "images").exists()
    assert (backup_dir / "SHA256SUMS.txt").is_file()

    files = manifest["files"]
    assert isinstance(files, list)
    paths = {entry["path"] for entry in files}
    assert paths == {DATABASE_NAME}
    for entry in files:
        assert isinstance(entry["size"], int) and entry["size"] > 0
        assert isinstance(entry["sha256"], str) and len(entry["sha256"]) == 64

    # Must not contain environment variables or credentials
    manifest_text = (backup_dir / "backup_manifest.json").read_text(encoding="utf-8")
    for secret_key in ("GITHUB_TOKEN", "OPENAI_API_KEY", "HTTP_PROXY"):
        assert secret_key not in manifest_text
    assert str(dict(os.environ)) not in manifest_text


def test_backup_rejects_destination_inside_repo_or_data_dir(tmp_path: Path) -> None:
    data_dir = tmp_path / "studio_data"
    fake_repo = tmp_path / "repo"
    fake_repo.mkdir()
    _seed_store(data_dir)

    with pytest.raises(ValueError, match="Repository"):
        create_backup(data_dir, fake_repo / "sub", repo_root=fake_repo)

    with pytest.raises(ValueError, match="Studio-Datenordner"):
        create_backup(data_dir, data_dir / "nested", repo_root=fake_repo)


def test_backup_is_consistent_under_concurrent_writes_and_restores_cleanly(
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "studio_data"
    backup_root = tmp_path / "backups"
    restore_dir = tmp_path / "restored_data"
    fake_repo = tmp_path / "repo"
    fake_repo.mkdir()
    rev_id, orig_revs, orig_marks = _seed_store(data_dir)

    errors: list[BaseException] = []
    stop = threading.Event()

    def writer() -> None:
        conn = sqlite3.connect(str(data_dir / DATABASE_NAME), timeout=30.0)
        try:
            idx = 0
            while not stop.is_set():
                idx += 1
                conn.execute(
                    "UPDATE card_mark SET note = ? WHERE card_id = 'c_forest'",
                    (f"note-{idx}",),
                )
                conn.commit()
        except BaseException as exc:  # pragma: no cover - surfaced via errors list
            errors.append(exc)
        finally:
            conn.close()

    thread = threading.Thread(target=writer, daemon=True)
    thread.start()
    try:
        manifest = create_backup(data_dir, backup_root, repo_root=fake_repo)
    finally:
        stop.set()
        thread.join(timeout=5.0)

    assert not errors
    backup_dir = Path(str(manifest["backup_dir"]))

    # Integrity check on backed-up DB
    conn = sqlite3.connect(str(backup_dir / DATABASE_NAME))
    try:
        assert conn.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    finally:
        conn.close()

    # Restore into empty folder and verify counts + revision id + exact DB sha256
    from owner_build_studio.backup import _sha256_file

    expected_db_hash = _sha256_file(backup_dir / DATABASE_NAME)
    restored = restore_backup(backup_dir, restore_dir, repo_root=fake_repo)
    assert restored["integrity_check"] == "ok"
    assert _sha256_file(restore_dir / DATABASE_NAME) == expected_db_hash

    restored_store = StudioStore.open(restore_dir)
    try:
        revs = int(
            restored_store.connection.execute("SELECT COUNT(*) FROM deck_revision").fetchone()[0]
        )
        marks = int(
            restored_store.connection.execute("SELECT COUNT(*) FROM card_mark").fetchone()[0]
        )
        found_rev = restored_store.connection.execute(
            "SELECT revision_id FROM deck_revision WHERE revision_id = ?", (rev_id,)
        ).fetchone()
        assert revs == orig_revs
        assert marks == orig_marks
        assert found_rev is not None and found_rev[0] == rev_id
    finally:
        restored_store.close()


def test_restore_rejects_tampered_file_and_leaves_no_partial_artifacts(tmp_path: Path) -> None:
    data_dir = tmp_path / "studio_data"
    backup_root = tmp_path / "backups"
    restore_dir = tmp_path / "restored_tampered"
    fake_repo = tmp_path / "repo"
    fake_repo.mkdir()
    _seed_store(data_dir)

    manifest = create_backup(data_dir, backup_root, repo_root=fake_repo)
    backup_dir = Path(str(manifest["backup_dir"]))
    (backup_dir / DATABASE_NAME).write_bytes(b"tampered-bytes")

    with pytest.raises(ValueError, match="Prüfsumme oder Größe"):
        restore_backup(backup_dir, restore_dir, repo_root=fake_repo)
    assert not restore_dir.exists()
    assert not list(tmp_path.glob(f".{restore_dir.name}.restore-*.partial"))


@pytest.mark.parametrize("bad_rel", ["../evil.txt", "/Windows/x", "\\\\evil\\x", "E:evil"])
def test_restore_rejects_windows_and_posix_traversal_paths(tmp_path: Path, bad_rel: str) -> None:
    data_dir = tmp_path / "studio_data"
    backup_root = tmp_path / "backups"
    restore_dir = tmp_path / "restored_traversal"
    fake_repo = tmp_path / "repo"
    fake_repo.mkdir()
    _seed_store(data_dir)

    manifest = create_backup(data_dir, backup_root, repo_root=fake_repo)
    backup_dir = Path(str(manifest["backup_dir"]))
    manifest_path = backup_dir / "backup_manifest.json"
    doc = json.loads(manifest_path.read_text(encoding="utf-8"))
    doc["files"].append({"path": bad_rel, "size": 1, "sha256": "0" * 64})
    manifest_path.write_text(json.dumps(doc), encoding="utf-8")

    with pytest.raises(ValueError, match="Ungültiger relativer Pfad"):
        restore_backup(backup_dir, restore_dir, repo_root=fake_repo)
    assert not restore_dir.exists()


def test_restore_rejects_corrupt_db_missing_db_and_nonempty_target(tmp_path: Path) -> None:
    from owner_build_studio.backup import _sha256_file

    data_dir = tmp_path / "studio_data"
    backup_root = tmp_path / "backups"
    fake_repo = tmp_path / "repo"
    fake_repo.mkdir()
    _seed_store(data_dir)
    (data_dir / "games").mkdir(parents=True)
    (data_dir / "games" / "g.json").write_text("{}\n", encoding="utf-8")

    manifest = create_backup(data_dir, backup_root, repo_root=fake_repo)
    backup_dir = Path(str(manifest["backup_dir"]))
    manifest_path = backup_dir / "backup_manifest.json"

    # 1) Non-empty target rejected
    non_empty = tmp_path / "non_empty"
    non_empty.mkdir()
    (non_empty / "existing.txt").write_text("keep", encoding="utf-8")
    with pytest.raises(ValueError, match="muss leer sein"):
        restore_backup(backup_dir, non_empty, repo_root=fake_repo)

    # 2) Corrupt DB (even with updated manifest checksum) fails in integrity_check with no leftovers
    corrupt_dir = tmp_path / "restored_corrupt"
    (backup_dir / DATABASE_NAME).write_bytes(b"not-a-sqlite-database-at-all")
    new_size, new_sha = _sha256_file(backup_dir / DATABASE_NAME)
    doc = json.loads(manifest_path.read_text(encoding="utf-8"))
    for entry in doc["files"]:
        if entry["path"] == DATABASE_NAME:
            entry["size"] = new_size
            entry["sha256"] = new_sha
    manifest_path.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(RuntimeError, match="Integritätsprüfung"):
        restore_backup(backup_dir, corrupt_dir, repo_root=fake_repo)
    assert not corrupt_dir.exists()

    # 3) Missing DB in manifest fails before restoring anything
    missing_db_dir = tmp_path / "restored_missing_db"
    extra = backup_dir / "note.txt"
    extra.write_text("x\n", encoding="utf-8")
    extra_size, extra_sha = _sha256_file(extra)
    doc["files"] = [{"path": "note.txt", "size": extra_size, "sha256": extra_sha}]
    manifest_path.write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(FileNotFoundError, match="Datenbank fehlt"):
        restore_backup(backup_dir, missing_db_dir, repo_root=fake_repo)
    assert not missing_db_dir.exists()


def test_backup_closes_source_connection_when_destination_open_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """If opening the backup destination DB raises, src_conn must still be closed."""
    from owner_build_studio import backup as backup_module

    data_dir = tmp_path / "studio_data"
    backup_root = tmp_path / "backups"
    fake_repo = tmp_path / "repo"
    fake_repo.mkdir()
    _seed_store(data_dir)

    real_connect = backup_module.sqlite3.connect
    opened_src: list[sqlite3.Connection] = []
    calls = 0

    def failing_dst_connect(target: str, *args: object, **kwargs: object) -> sqlite3.Connection:
        nonlocal calls
        calls += 1
        if calls == 1:
            conn = real_connect(target, *args, **kwargs)  # type: ignore[arg-type]
            opened_src.append(conn)
            return conn
        raise sqlite3.OperationalError("simulated destination open failure")

    monkeypatch.setattr(backup_module.sqlite3, "connect", failing_dst_connect)
    with pytest.raises(sqlite3.OperationalError, match="simulated destination open failure"):
        create_backup(data_dir, backup_root, repo_root=fake_repo)

    assert len(opened_src) == 1
    with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
        opened_src[0].execute("SELECT 1")
    assert list(backup_root.iterdir()) == []


def test_restore_command_brings_a_backup_back_and_never_overwrites(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data_dir = tmp_path / "studio_data"
    _seed_store(data_dir)
    assert studio_main(["--data", str(data_dir), "backup", "--to", str(tmp_path / "backups")]) == 0
    backup_dir = capsys.readouterr().out.strip()
    target = tmp_path / "restored"

    assert studio_main(["restore", "--from", backup_dir, "--to", str(target), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["integrity_check"] == "ok"
    before = (target / DATABASE_NAME).read_bytes()
    assert before == (Path(backup_dir) / DATABASE_NAME).read_bytes()

    assert studio_main(["restore", "--from", backup_dir, "--to", str(target)]) == 2
    assert "leer" in capsys.readouterr().err
    assert (target / DATABASE_NAME).read_bytes() == before
