from __future__ import annotations

import hashlib
import secrets
import sqlite3
import time
from pathlib import Path
from typing import Any

DB_PATH = Path(__file__).resolve().parent.parent / "jeda.db"
SCHEMA_VERSION = 1
VALID_TIERS = ("FREE", "SHIELD_PLUS")


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def _create_users_table(conn: sqlite3.Connection, table_name: str = "users") -> None:
    conn.execute(
        f"""
        CREATE TABLE IF NOT EXISTS {table_name} (
            id TEXT PRIMARY KEY NOT NULL,
            email TEXT UNIQUE NOT NULL,
            name TEXT NOT NULL,
            password_hash TEXT NOT NULL,
            salt TEXT NOT NULL,
            tier TEXT NOT NULL DEFAULT 'FREE',
            created_at REAL NOT NULL
        );
        """
    )


def _create_base_tables(conn: sqlite3.Connection) -> None:
    _create_users_table(conn, "users")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS sessions (
            token TEXT PRIMARY KEY NOT NULL,
            user_id TEXT NOT NULL,
            created_at REAL NOT NULL,
            expires_at REAL NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS subscriptions (
            id TEXT PRIMARY KEY NOT NULL,
            user_id TEXT UNIQUE NOT NULL,
            tier TEXT NOT NULL DEFAULT 'FREE',
            billing_cycle TEXT NOT NULL DEFAULT 'none',
            status TEXT NOT NULL DEFAULT 'none',
            updated_at REAL NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
        );
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_user_id ON sessions(user_id);")


def _users_needs_v1_rebuild(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='users'"
    ).fetchone()
    if row is None or not row["sql"]:
        return False
    ddl = row["sql"].upper()
    if "DEFAULT 'SHIELD_PLUS'" in ddl:
        return True
    # Also ensure explicit NOT NULL on id PK and DEFAULT 'FREE' on tier
    col_info = {c["name"]: c for c in conn.execute("PRAGMA table_info(users)").fetchall()}
    tier_col = col_info.get("tier")
    id_col = col_info.get("id")
    if tier_col is None or tier_col["dflt_value"] != "'FREE'":
        return True
    if id_col is None or id_col["notnull"] != 1:
        return True
    return False


def _migrate_to_v1(conn: sqlite3.Connection) -> None:
    """Upgrade v0 databases to schema v1 without losing users, sessions, or memberships."""
    if _users_needs_v1_rebuild(conn):
        conn.execute("PRAGMA foreign_keys = OFF;")
        try:
            conn.execute("BEGIN IMMEDIATE;")
            conn.execute("DROP TABLE IF EXISTS users_v1_new;")
            _create_users_table(conn, "users_v1_new")
            conn.execute(
                """
                INSERT INTO users_v1_new (id, email, name, password_hash, salt, tier, created_at)
                SELECT id, email, name, password_hash, salt, tier, created_at FROM users;
                """
            )
            conn.execute("DROP TABLE users;")
            conn.execute("ALTER TABLE users_v1_new RENAME TO users;")
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.execute("PRAGMA foreign_keys = ON;")

        fk_violations = conn.execute("PRAGMA foreign_key_check;").fetchall()
        if fk_violations:
            raise RuntimeError(f"Foreign key check failed after v1 migration: {fk_violations}")

    # Ensure every user has a corresponding subscription row and keep tiers consistent
    # without downgrading legitimate active SHIELD_PLUS memberships.
    now = time.time()
    users_without_sub = conn.execute(
        """
        SELECT u.id, u.tier
        FROM users u
        LEFT JOIN subscriptions s ON s.user_id = u.id
        WHERE s.user_id IS NULL
        """
    ).fetchall()
    for user_row in users_without_sub:
        tier = user_row["tier"] if user_row["tier"] in VALID_TIERS else "FREE"
        cycle = "academic" if tier == "SHIELD_PLUS" else "none"
        sub_status = "active" if tier == "SHIELD_PLUS" else "none"
        conn.execute(
            """
            INSERT INTO subscriptions (id, user_id, tier, billing_cycle, status, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (secrets.token_hex(12), user_row["id"], tier, cycle, sub_status, now),
        )

    # If subscriptions has an authoritative tier that differs from users.tier, sync users.tier
    # to subscriptions.tier (preserving active SHIELD_PLUS memberships).
    conn.execute(
        """
        UPDATE users
        SET tier = (
            SELECT sub.tier FROM subscriptions sub WHERE sub.user_id = users.id
        )
        WHERE EXISTS (
            SELECT 1 FROM subscriptions sub
            WHERE sub.user_id = users.id AND sub.tier != users.tier
        );
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_user_id ON sessions(user_id);")
    conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION};")
    conn.commit()


def init_db() -> None:
    conn = get_connection()
    try:
        _create_base_tables(conn)
        conn.commit()
        current_version = conn.execute("PRAGMA user_version;").fetchone()[0]
        if current_version < 1:
            _migrate_to_v1(conn)
    finally:
        conn.close()


def hash_password(password: str, salt_bytes: bytes | None = None) -> tuple[str, str]:
    if salt_bytes is None:
        salt_bytes = secrets.token_bytes(16)
    salt_hex = salt_bytes.hex()
    hashed = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt_bytes,
        100_000,
    ).hex()
    return hashed, salt_hex


def verify_password(password: str, salt_hex: str, expected_hash_hex: str) -> bool:
    salt_bytes = bytes.fromhex(salt_hex)
    computed_hash, _ = hash_password(password, salt_bytes)
    return secrets.compare_digest(computed_hash, expected_hash_hex)


def _format_user_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "email": row["email"],
        "name": row["name"],
        "tier": row["tier"],
        "billing_cycle": row["billing_cycle"] or "none",
        "subscription_status": row["subscription_status"] or "none",
        "created_at": row["created_at"],
    }


def create_user(email: str, name: str, password: str, tier: str = "FREE") -> dict[str, Any]:
    if tier not in VALID_TIERS:
        raise ValueError(f"Unsupported tier: {tier!r}")
    clean_email = email.strip().lower()
    clean_name = name.strip() or "Mindful Explorer"
    password_hash, salt = hash_password(password)
    user_id = secrets.token_hex(12)
    sub_id = secrets.token_hex(12)
    now = time.time()
    initial_cycle = "academic" if tier == "SHIELD_PLUS" else "none"
    initial_status = "active" if tier == "SHIELD_PLUS" else "none"

    conn = get_connection()
    try:
        with conn:
            conn.execute(
                """
                INSERT INTO users (id, email, name, password_hash, salt, tier, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (user_id, clean_email, clean_name, password_hash, salt, tier, now),
            )
            conn.execute(
                """
                INSERT INTO subscriptions (id, user_id, tier, billing_cycle, status, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (sub_id, user_id, tier, initial_cycle, initial_status, now),
            )
    finally:
        conn.close()

    return {
        "id": user_id,
        "email": clean_email,
        "name": clean_name,
        "tier": tier,
        "billing_cycle": initial_cycle,
        "subscription_status": initial_status,
        "created_at": now,
    }


def authenticate_user(email: str, password: str) -> dict[str, Any] | None:
    clean_email = email.strip().lower()
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT u.id, u.email, u.name, u.password_hash, u.salt, u.tier, u.created_at,
                   sub.billing_cycle AS billing_cycle, sub.status AS subscription_status
            FROM users u
            LEFT JOIN subscriptions sub ON sub.user_id = u.id
            WHERE u.email = ?
            """,
            (clean_email,),
        ).fetchone()

    if row is None:
        return None

    if not verify_password(password, row["salt"], row["password_hash"]):
        return None

    return _format_user_row(row)


def create_session(user_id: str, duration_days: int = 30) -> str:
    token = f"jeda_sess_{secrets.token_urlsafe(32)}"
    now = time.time()
    expires_at = now + (duration_days * 86400)

    with get_connection() as conn:
        conn.execute(
            "INSERT INTO sessions (token, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
            (token, user_id, now, expires_at),
        )
        conn.commit()

    return token


def get_user_by_session(token: str) -> dict[str, Any] | None:
    now = time.time()
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT u.id, u.email, u.name, u.tier, u.created_at,
                   sub.billing_cycle AS billing_cycle, sub.status AS subscription_status
            FROM sessions s
            JOIN users u ON s.user_id = u.id
            LEFT JOIN subscriptions sub ON sub.user_id = u.id
            WHERE s.token = ? AND s.expires_at > ?
            """,
            (token, now),
        ).fetchone()

    if row is None:
        return None

    return _format_user_row(row)


def delete_session(token: str) -> bool:
    with get_connection() as conn:
        cursor = conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
        conn.commit()
        return cursor.rowcount > 0


def get_subscription(user_id: str) -> dict[str, Any]:
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT sub.user_id, sub.tier, sub.billing_cycle, sub.status, sub.updated_at
            FROM subscriptions sub
            WHERE sub.user_id = ?
            """,
            (user_id,),
        ).fetchone()
        if row is not None:
            return dict(row)

        user_row = conn.execute("SELECT id, tier, created_at FROM users WHERE id = ?", (user_id,)).fetchone()
        if user_row is None:
            raise ValueError("User not found.")

        now = time.time()
        sub_id = secrets.token_hex(12)
        tier = user_row["tier"]
        cycle = "academic" if tier == "SHIELD_PLUS" else "none"
        status = "active" if tier == "SHIELD_PLUS" else "none"
        conn.execute(
            """
            INSERT INTO subscriptions (id, user_id, tier, billing_cycle, status, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (sub_id, user_id, tier, cycle, status, now),
        )
        conn.commit()
        return {
            "user_id": user_id,
            "tier": tier,
            "billing_cycle": cycle,
            "status": status,
            "updated_at": now,
        }


def _persist_subscription(user_id: str, tier: str, billing_cycle: str, status: str) -> dict[str, Any]:
    if tier not in VALID_TIERS:
        raise ValueError(f"Unsupported tier: {tier!r}")
    now = time.time()
    conn = get_connection()
    try:
        with conn:
            u_cur = conn.execute("UPDATE users SET tier = ? WHERE id = ?", (tier, user_id))
            s_cur = conn.execute(
                """
                UPDATE subscriptions
                SET tier = ?, billing_cycle = ?, status = ?, updated_at = ?
                WHERE user_id = ?
                """,
                (tier, billing_cycle, status, now, user_id),
            )
            if u_cur.rowcount != 1 or s_cur.rowcount != 1:
                raise ValueError("Failed to persist consistent user and subscription state.")
    finally:
        conn.close()
    return {
        "user_id": user_id,
        "tier": tier,
        "billing_cycle": billing_cycle,
        "status": status,
        "updated_at": now,
    }


def get_schema_version() -> int:
    conn = get_connection()
    try:
        return int(conn.execute("PRAGMA user_version;").fetchone()[0])
    finally:
        conn.close()


def find_tier_inconsistencies() -> list[dict[str, Any]]:
    """Return any user rows missing a subscription or having mismatched users.tier vs subscriptions.tier."""
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT u.id AS user_id, u.tier AS user_tier, s.tier AS subscription_tier
            FROM users u
            LEFT JOIN subscriptions s ON s.user_id = u.id
            WHERE s.user_id IS NULL OR u.tier != s.tier
            """
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def activate_subscription(user_id: str, plan_cycle: str) -> dict[str, Any]:
    """Activate a new Shield+ Pro subscription (UC-14)."""
    current = get_subscription(user_id)
    if current["status"] == "active":
        raise ValueError("Subscription is already active. Use plan change instead.")
    return _persist_subscription(user_id, tier="SHIELD_PLUS", billing_cycle=plan_cycle, status="active")


def change_subscription_plan(user_id: str, plan_cycle: str) -> dict[str, Any]:
    """Switch billing cycle on an active Shield+ Pro subscription (UC-15)."""
    current = get_subscription(user_id)
    if current["status"] != "active":
        raise ValueError("No active subscription to modify.")
    if current["billing_cycle"] == plan_cycle:
        raise ValueError("Selected plan matches the current active plan.")
    return _persist_subscription(user_id, tier="SHIELD_PLUS", billing_cycle=plan_cycle, status="active")


def cancel_subscription(user_id: str) -> dict[str, Any]:
    """Cancel an active subscription and revert tier to FREE (UC-16)."""
    current = get_subscription(user_id)
    if current["status"] != "active":
        raise ValueError("No active subscription to cancel.")
    return _persist_subscription(
        user_id,
        tier="FREE",
        billing_cycle=current["billing_cycle"],
        status="cancelled",
    )


def reactivate_subscription(user_id: str, plan_cycle: str | None = None) -> dict[str, Any]:
    """Reactivate a cancelled or expired Shield+ Pro subscription (UC-17)."""
    current = get_subscription(user_id)
    if current["status"] not in ("cancelled", "expired"):
        raise ValueError("Only cancelled or expired subscriptions can be reactivated.")
    target_cycle = plan_cycle or (
        current["billing_cycle"] if current["billing_cycle"] not in ("none", "") else "monthly"
    )
    return _persist_subscription(user_id, tier="SHIELD_PLUS", billing_cycle=target_cycle, status="active")
