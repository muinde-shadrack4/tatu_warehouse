"""
api/auth.py
Pure Python auth — no third-party libraries.
  - Passwords: SHA-256 + random salt (hashlib)
  - Sessions:  cryptographically random token stored in SQLite
  - Cookie:    HttpOnly, SameSite=Strict
"""
import hashlib
import secrets
import uuid
from datetime import datetime, timezone, timedelta
from api.config import SESSION_TTL, COOKIE_NAME
from api import database as db


# ── Password hashing ─────────────────────────────────────────

def hash_password(plain: str):
    """
    Returns (salt, hash) — both hex strings.
    Uses SHA-256 with 32-byte random salt.
    O(1) time.
    """
    salt = secrets.token_hex(32)
    pw_hash = _hash(plain, salt)
    return salt, pw_hash


def verify_password(plain: str, salt: str, stored_hash: str) -> bool:
    """Constant-time comparison to prevent timing attacks."""
    return secrets.compare_digest(_hash(plain, salt), stored_hash)


def _hash(plain: str, salt: str) -> str:
    return hashlib.sha256((salt + plain).encode()).hexdigest()


# ── Session management ───────────────────────────────────────

def create_session(user_id: str, role: str, employee_id: str = None) -> str:
    """
    Generate a secure random session token, store in DB.
    Returns the token string.
    O(1).
    """
    token      = secrets.token_urlsafe(64)
    expires_at = (
        datetime.now(timezone.utc) + timedelta(seconds=SESSION_TTL)
    ).isoformat()

    db.execute(
        """INSERT INTO sessions (token, user_id, role, employee_id, expires_at)
           VALUES (?,?,?,?,?)""",
        (token, user_id, role, employee_id, expires_at)
    )
    return token


def get_session(token: str) -> dict | None:
    """
    Validate token — returns session dict or None if invalid/expired.
    O(1) with PK lookup.
    """
    if not token:
        return None

    row = db.query_one(
        "SELECT * FROM sessions WHERE token = ?", (token,)
    )
    if not row:
        return None

    # Check expiry
    expires = datetime.fromisoformat(row['expires_at'])
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) > expires:
        db.execute("DELETE FROM sessions WHERE token = ?", (token,))
        return None

    return row


def delete_session(token: str):
    """Logout — delete session. O(1)."""
    db.execute("DELETE FROM sessions WHERE token = ?", (token,))


def purge_expired_sessions():
    """
    Clean up old sessions.
    Called on startup. O(n) but n is tiny.
    """
    db.execute(
        "DELETE FROM sessions WHERE expires_at < datetime('now')"
    )


# ── Cookie helpers ───────────────────────────────────────────

def make_cookie(token: str) -> str:
    """Build a secure Set-Cookie header value."""
    return (
        f"{COOKIE_NAME}={token}; "
        f"HttpOnly; "
        f"SameSite=Strict; "
        f"Path=/; "
        f"Max-Age={SESSION_TTL}"
    )


def clear_cookie() -> str:
    """Build a cookie header that clears the session."""
    return f"{COOKIE_NAME}=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0"


def get_token_from_request(handler) -> str | None:
    """Extract session token from Cookie header."""
    cookie_header = handler.headers.get('Cookie', '')
    for part in cookie_header.split(';'):
        part = part.strip()
        if part.startswith(COOKIE_NAME + '='):
            return part[len(COOKIE_NAME) + 1:]
    return None