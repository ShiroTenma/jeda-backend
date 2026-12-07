import shutil
import sqlite3
import time
from pathlib import Path

from app import db


def _build_legacy_v0_db(db_path: Path) -> None:
    """Create a disposable legacy v0 database matching the pre-fix jeda.db schema."""
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute(
        """
        CREATE TABLE users (
            id TEXT PRIMARY KEY,
            email TEXT UNIQUE NOT NULL,
            name TEXT NOT NULL,
            password_hash TEXT NOT NULL,
            salt TEXT NOT NULL,
            tier TEXT NOT NULL DEFAULT 'SHIELD_PLUS',
            created_at REAL NOT NULL
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE sessions (
            token TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            created_at REAL NOT NULL,
            expires_at REAL NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE subscriptions (
            id TEXT PRIMARY KEY,
            user_id TEXT UNIQUE NOT NULL,
            tier TEXT NOT NULL DEFAULT 'FREE',
            billing_cycle TEXT NOT NULL DEFAULT 'none',
            status TEXT NOT NULL DEFAULT 'none',
            updated_at REAL NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
        );
        """
    )
    now = time.time()
    p_hash_1, salt_1 = db.hash_password("free-pass-1")
    p_hash_2, salt_2 = db.hash_password("plus-pass-2")
    conn.execute(
        "INSERT INTO users (id, email, name, password_hash, salt, tier, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("user_free_1", "free@example.com", "Free User", p_hash_1, salt_1, "FREE", now),
    )
    conn.execute(
        "INSERT INTO users (id, email, name, password_hash, salt, tier, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("user_plus_2", "plus@example.com", "Plus User", p_hash_2, salt_2, "SHIELD_PLUS", now),
    )
    conn.execute(
        "INSERT INTO subscriptions (id, user_id, tier, billing_cycle, status, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
        ("sub_free_1", "user_free_1", "FREE", "none", "none", now),
    )
    conn.execute(
        "INSERT INTO subscriptions (id, user_id, tier, billing_cycle, status, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
        ("sub_plus_2", "user_plus_2", "SHIELD_PLUS", "annual", "active", now),
    )
    conn.execute(
        "INSERT INTO sessions (token, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
        ("jeda_sess_legacy_free", "user_free_1", now, now + 86400),
    )
    conn.execute(
        "INSERT INTO sessions (token, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
        ("jeda_sess_legacy_plus", "user_plus_2", now, now + 86400),
    )
    conn.commit()
    conn.close()


def test_fresh_database_initializes_at_schema_v1_with_free_default(tmp_path, monkeypatch):
    fresh_path = tmp_path / "fresh.sqlite3"
    monkeypatch.setattr(db, "DB_PATH", fresh_path)

    db.init_db()

    assert db.get_schema_version() == 1
    assert db.find_tier_inconsistencies() == []

    conn = db.get_connection()
    try:
        cols = {c["name"]: c for c in conn.execute("PRAGMA table_info(users)").fetchall()}
        assert cols["tier"]["dflt_value"] == "'FREE'"
        assert cols["id"]["notnull"] == 1
        indexes = {r["name"] for r in conn.execute("PRAGMA index_list(sessions)").fetchall()}
        assert "idx_sessions_user_id" in indexes
        assert conn.execute("PRAGMA foreign_key_check;").fetchall() == []
    finally:
        conn.close()


def test_migration_from_v0_preserves_accounts_sessions_and_active_memberships(tmp_path, monkeypatch):
    migrated_path = tmp_path / "legacy_copy.sqlite3"
    _build_legacy_v0_db(migrated_path)
    monkeypatch.setattr(db, "DB_PATH", migrated_path)

    # First run upgrades v0 -> v1
    db.init_db()
    # Second run is a no-op (repeatable / idempotent)
    db.init_db()

    assert db.get_schema_version() == 1
    assert db.find_tier_inconsistencies() == []

    # Verify default changed to FREE in sqlite_master and SQLite respects it on raw insert
    conn = db.get_connection()
    try:
        ddl = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='users'").fetchone()["sql"]
        assert "DEFAULT 'FREE'" in ddl
        assert "SHIELD_PLUS" not in ddl
        assert conn.execute("PRAGMA foreign_key_check;").fetchall() == []
    finally:
        conn.close()

    # Verify existing accounts, passwords, sessions, and active SHIELD_PLUS membership preserved
    free_user = db.authenticate_user("free@example.com", "free-pass-1")
    plus_user = db.authenticate_user("plus@example.com", "plus-pass-2")
    assert free_user is not None and free_user["tier"] == "FREE"
    assert plus_user is not None and plus_user["tier"] == "SHIELD_PLUS"
    assert plus_user["billing_cycle"] == "annual"
    assert plus_user["subscription_status"] == "active"

    assert db.get_user_by_session("jeda_sess_legacy_free")["id"] == "user_free_1"
    assert db.get_user_by_session("jeda_sess_legacy_plus")["id"] == "user_plus_2"


def test_migration_reconciles_missing_subscription_without_downgrade(tmp_path, monkeypatch):
    drift_path = tmp_path / "drift_copy.sqlite3"
    _build_legacy_v0_db(drift_path)
    conn = sqlite3.connect(str(drift_path))
    # Simulate an existing SHIELD_PLUS user whose users.tier drifted to FREE while sub stayed active SHIELD_PLUS,
    # plus a legacy SHIELD_PLUS user missing a subscriptions row altogether.
    conn.execute("UPDATE users SET tier = 'FREE' WHERE id = 'user_plus_2'")
    p_hash_3, salt_3 = db.hash_password("legacy-plus-3")
    conn.execute(
        "INSERT INTO users (id, email, name, password_hash, salt, tier, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("user_plus_3", "orphan@example.com", "Orphan Plus", p_hash_3, salt_3, "SHIELD_PLUS", time.time()),
    )
    conn.commit()
    conn.close()

    monkeypatch.setattr(db, "DB_PATH", drift_path)
    db.init_db()

    assert db.find_tier_inconsistencies() == []
    reconciled_2 = db.authenticate_user("plus@example.com", "plus-pass-2")
    reconciled_3 = db.authenticate_user("orphan@example.com", "legacy-plus-3")
    assert reconciled_2 is not None and reconciled_2["tier"] == "SHIELD_PLUS"
    assert reconciled_3 is not None and reconciled_3["tier"] == "SHIELD_PLUS"
    assert reconciled_3["subscription_status"] == "active"


def test_disposable_copy_of_real_jeda_db_migrates_cleanly(tmp_path, monkeypatch):
    real_db = Path(__file__).resolve().parent.parent / "jeda.db"
    if not real_db.exists():
        return
    copy_db = tmp_path / "jeda-disposable-copy.sqlite3"
    shutil.copy2(real_db, copy_db)

    src_conn = sqlite3.connect(str(real_db))
    before_counts = {
        "users": src_conn.execute("SELECT COUNT(*) FROM users").fetchone()[0],
        "sessions": src_conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0],
        "subscriptions": src_conn.execute("SELECT COUNT(*) FROM subscriptions").fetchone()[0],
        "tiers": src_conn.execute("SELECT tier, COUNT(*) FROM users GROUP BY tier ORDER BY tier").fetchall(),
    }
    src_conn.close()

    monkeypatch.setattr(db, "DB_PATH", copy_db)
    db.init_db()

    assert db.get_schema_version() == 1
    assert db.find_tier_inconsistencies() == []

    dst_conn = db.get_connection()
    try:
        assert dst_conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == before_counts["users"]
        assert dst_conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0] == before_counts["sessions"]
        assert dst_conn.execute("SELECT COUNT(*) FROM subscriptions").fetchone()[0] == before_counts["subscriptions"]
        assert [tuple(r) for r in dst_conn.execute("SELECT tier, COUNT(*) FROM users GROUP BY tier ORDER BY tier").fetchall()] == before_counts["tiers"]
        assert dst_conn.execute("PRAGMA foreign_key_check;").fetchall() == []
    finally:
        dst_conn.close()
