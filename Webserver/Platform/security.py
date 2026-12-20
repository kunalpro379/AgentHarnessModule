"""Password hashing, password policy, server secrets and platform session tokens.

Shared by the platform (RBAC) and by applications on the harness.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import threading
import time
from pathlib import Path

from Agents.Paths import storage_dir
from typing import Any, Dict, Optional

import jwt

_DUMMY_HASH: Optional[str] = None
_SECRET_LOCK = threading.Lock()
_SECRET_CACHE: Dict[str, str] = {}


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def secret_dir() -> Path:
    """Private directory for server-side secrets (outside anything served or committed)."""
    override = os.environ.get("FINANCE_SECRET_DIR", "").strip()
    d = Path(override) if override else storage_dir() / "secrets"
    d.mkdir(parents=True, exist_ok=True)
    return d


def server_secret(name: str, env_var: str = "") -> str:
    """A 256-bit key from ``env_var`` if set, else generated once into a private file."""
    env_sec = os.environ.get(env_var, "").strip() if env_var else ""
    if env_sec:
        if len(env_sec) < 32:
            raise RuntimeError(f"{env_var} must be at least 32 characters.")
        return env_sec
    if name in _SECRET_CACHE:
        return _SECRET_CACHE[name]
    with _SECRET_LOCK:
        if name in _SECRET_CACHE:
            return _SECRET_CACHE[name]
        path = secret_dir() / name
        if path.is_file():
            value = path.read_text("utf-8").strip()
        else:
            value = secrets.token_hex(32)
            fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(value)
        if len(value) < 32:
            raise RuntimeError(f"Secret file {path} is corrupt; delete it to regenerate.")
        _SECRET_CACHE[name] = value
        return value


class PasswordHasher:
    """Salted scrypt password hashing & constant-time verification."""

    N = 16384
    R = 8
    P = 1

    @classmethod
    def hash_password(cls, password: str) -> str:
        salt = secrets.token_bytes(16)
        dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=cls.N, r=cls.R, p=cls.P, dklen=32)
        return f"scrypt${cls.N}${cls.R}${cls.P}${salt.hex()}${dk.hex()}"

    @classmethod
    def verify_password(cls, password: str, encoded: str) -> bool:
        try:
            scheme, n_s, r_s, p_s, salt_hex, hash_hex = encoded.split("$", 5)
            if scheme != "scrypt":
                return False
            dk = hashlib.scrypt(
                password.encode("utf-8"), salt=bytes.fromhex(salt_hex), n=int(n_s), r=int(r_s), p=int(p_s), dklen=32
            )
            return hmac.compare_digest(dk.hex(), hash_hex)
        except Exception:
            return False

    @classmethod
    def burn_time(cls, password: str) -> None:
        """Spend one verification on a dummy hash so unknown emails fail in the same time."""
        global _DUMMY_HASH
        if _DUMMY_HASH is None:
            _DUMMY_HASH = cls.hash_password(secrets.token_hex(16))
        cls.verify_password(password or "", _DUMMY_HASH)


_COMMON = {"password123!", "qwerty12345!", "welcome@123", "admin@12345", "p@ssw0rd123", "finkosh@123"}


def password_problem(password: str, email: str = "", name: str = "") -> Optional[str]:
    """Return a human-readable reason the password is too weak, or None."""
    pw = password or ""
    if len(pw) < 10:
        return "Use at least 10 characters."
    if len(pw) > 200:
        return "Password is too long."
    classes = sum(bool(any(f(c) for c in pw)) for f in (str.islower, str.isupper, str.isdigit, lambda c: not c.isalnum()))
    if classes < 3:
        return "Mix at least three of: lowercase, uppercase, numbers, symbols."
    low = pw.lower()
    local = (email or "").split("@")[0].lower()
    if local and len(local) >= 4 and local in low:
        return "Don't include your email in the password."
    for part in (name or "").lower().split():
        if len(part) >= 4 and part in low:
            return "Don't include your name in the password."
    if low in _COMMON:
        return "That password is too common."
    return None


# ------------------------------------------------------------------ platform tokens
_ALG = "HS256"
_AUD = "finkosh-platform"


def issue_session_token(*, session_id: str, user_id: str, ttl_s: int) -> str:
    """Signed token naming a server-side session row. Holds no roles: those are read per request."""
    now = int(time.time())
    payload = {"sid": session_id, "sub": user_id, "iat": now, "nbf": now - 5, "exp": now + ttl_s, "iss": _AUD, "aud": _AUD}
    return jwt.encode(payload, server_secret("platform_jwt_secret", "FINKOSH_JWT_SECRET"), algorithm=_ALG)


def decode_session_token(token: str) -> Dict[str, Any]:
    return jwt.decode(
        token,
        server_secret("platform_jwt_secret", "FINKOSH_JWT_SECRET"),
        algorithms=[_ALG],
        audience=_AUD,
        issuer=_AUD,
        options={"require": ["exp", "iat", "sub", "sid"]},
    )
