"""Auth hardening for the Finance portal: session cookies, CSRF guard, rate limiting,
token revocation and security headers.

Session model
-------------
* Browser clients get the JWT in an ``HttpOnly`` + ``SameSite=Strict`` cookie, so page
  JavaScript (and any XSS payload) can never read it.
* Cookie-authenticated, state-changing requests must carry ``X-Requested-With: finkosh``.
  Browsers cannot attach custom headers cross-origin without a CORS preflight, and CORS
  is restricted to known origins, so this blocks CSRF.
* API / test clients may keep using ``Authorization: Bearer <jwt>``.
* Logout revokes the token's ``jti`` server-side until it would have expired anyway.
"""
from __future__ import annotations

import json
import os
import threading
import time
from collections import defaultdict, deque
from contextvars import ContextVar
from pathlib import Path
from typing import Deque, Dict, Optional, Tuple

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

ACT_AS_HEADER = "x-act-as-partner"
# Partner workspace an administrator asked to work in for this request. Honoured only
# after the caller is verified as an admin (see finance_routes._auth_partner).
act_as_partner: ContextVar[Optional[str]] = ContextVar("act_as_partner", default=None)

SESSION_COOKIE = "fk_session"
CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "finkosh"
SESSION_TTL_S = 60 * 60 * 12          # normal session
REMEMBER_TTL_S = 60 * 60 * 24 * 7     # "Remember me"

_UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
# API paths that use the portal session (cookie → Bearer, CSRF guard).
_SESSION_PREFIXES = ("/finance/", "/harness/", "/api/harness/")


def harness_routes_public() -> bool:
    """Escape hatch for local CLI/tests only: /harness routes run shell commands and edit
    files on this machine, so they require an admin session unless explicitly opened."""
    return os.environ.get("HARNESS_ROUTES_PUBLIC", "").strip().lower() in {"1", "true", "yes"}


def legacy_partner_headers_enabled() -> bool:
    """X-Partner-Token / X-Partner-Id auth is a dev-only seam: X-Partner-Id needs no secret
    and dev tokens are predictable, so both are off unless explicitly enabled."""
    return os.environ.get("FINANCE_ALLOW_DEV_PARTNER_AUTH", "").strip().lower() in {"1", "true", "yes"}


def cookie_secure() -> bool:
    return os.environ.get("FINANCE_COOKIE_SECURE", "").strip().lower() in {"1", "true", "yes"}


def set_session_cookie(response: Response, token: str, ttl_s: int) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=ttl_s,
        httponly=True,
        secure=cookie_secure(),
        samesite="strict",
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/", samesite="strict", httponly=True, secure=cookie_secure())


def client_ip(request: Request) -> str:
    # Only trust X-Forwarded-For when explicitly running behind a proxy we control.
    if os.environ.get("FINANCE_TRUST_PROXY", "").strip().lower() in {"1", "true", "yes"}:
        fwd = request.headers.get("x-forwarded-for", "")
        if fwd:
            return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


class RateLimiter:
    """Sliding-window limiter keyed by arbitrary strings (IP, email...). In-process only."""

    def __init__(self) -> None:
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, limit: int, window_s: float) -> Tuple[bool, int]:
        """Record a hit; return (allowed, retry_after_seconds)."""
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] > window_s:
                q.popleft()
            if len(q) >= limit:
                return False, max(1, int(window_s - (now - q[0])))
            q.append(now)
            return True, 0

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)


class RevocationList:
    """Revoked JWT ids, persisted so logout survives restarts. Entries drop after expiry."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._items: Dict[str, float] = {}
        try:
            self._items = {k: float(v) for k, v in json.loads(path.read_text("utf-8")).items()}
        except Exception:
            self._items = {}

    def revoke(self, jti: str, exp: float) -> None:
        if not jti:
            return
        with self._lock:
            now = time.time()
            self._items = {k: v for k, v in self._items.items() if v > now}
            self._items[jti] = exp
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(json.dumps(self._items), "utf-8")
                tmp.replace(self.path)
            except Exception:
                pass

    def is_revoked(self, jti: Optional[str]) -> bool:
        if not jti:
            return False
        with self._lock:
            exp = self._items.get(jti)
            return exp is not None and exp > time.time()


limiter = RateLimiter()
_revocations: Optional[RevocationList] = None


def revocations() -> RevocationList:
    global _revocations
    if _revocations is None:
        from Webserver.Platform.security import secret_dir

        _revocations = RevocationList(secret_dir() / "revoked_tokens.json")
    return _revocations


_CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com data:; "
    "img-src 'self' data: blob:; "
    "connect-src 'self'; "
    "media-src 'self' blob:; "
    "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
)


def setup_auth_security(app: FastAPI) -> None:
    @app.middleware("http")
    async def _auth_guard(request: Request, call_next):
        path = request.url.path
        # CSRF: cookie-authenticated unsafe requests must carry the custom header.
        # Login/signup don't act on an existing session, so they are exempt.
        if (
            request.method in _UNSAFE
            and path.startswith(_SESSION_PREFIXES)
            and path not in ("/finance/auth/login", "/finance/auth/signup")
            and request.cookies.get(SESSION_COOKIE)
            and not request.headers.get("authorization")
            and request.headers.get(CSRF_HEADER, "").lower() != CSRF_VALUE
        ):
            return JSONResponse({"detail": "Missing CSRF header."}, status_code=403)

        # Hand the cookie session to existing routes as a Bearer header (routes read Header()).
        cookie_tok = request.cookies.get(SESSION_COOKIE)
        if cookie_tok and path.startswith(_SESSION_PREFIXES) and not request.headers.get("authorization"):
            raw = [(k, v) for k, v in request.scope["headers"] if k.lower() != b"authorization"]
            raw.append((b"authorization", f"Bearer {cookie_tok}".encode("latin-1")))
            request.scope["headers"] = raw

        raw_act = (request.headers.get(ACT_AS_HEADER) or "").strip()
        token = act_as_partner.set(raw_act[:64] if raw_act else None)
        try:
            response = await call_next(request)
        finally:
            act_as_partner.reset(token)

        h = response.headers
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("X-Frame-Options", "DENY")
        h.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        h.setdefault("Permissions-Policy", "camera=(), geolocation=(), microphone=(self)")
        h.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        if cookie_secure():
            h.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        if path.startswith(("/finance/auth/", "/platform/auth/", "/platform/org/", "/platform/owner/")):
            h["Cache-Control"] = "no-store"
        ctype = h.get("content-type", "")
        if ctype.startswith("text/html") and not path.startswith(("/docs", "/redoc")):
            h.setdefault("Content-Security-Policy", _CSP)
        return response
