"""Sign-in, sessions and password changes for platform accounts."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple

from Webserver.Platform import audit
from Webserver.Platform.db import PlatformDB
from Webserver.Platform.rbac import NotAuthenticated, Principal, load_principal
from Webserver.Platform.security import PasswordHasher, decode_session_token, issue_session_token, password_problem

SESSION_TTL_S = 60 * 60 * 12
REMEMBER_TTL_S = 60 * 60 * 24 * 7
MAX_FAILURES = 5
LOCK_MINUTES = 15
GENERIC_FAILURE = "Email or password is incorrect."


class AuthError(ValueError):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class AuthService:
    def __init__(self, db: PlatformDB) -> None:
        self.db = db

    def open_session(self, t, user_id: str, org_id: Optional[str], *, remember: bool, ip: str, ua: str) -> Tuple[str, int]:
        ttl = REMEMBER_TTL_S if remember else SESSION_TTL_S
        sid = str(uuid.uuid4())
        t.execute(
            "INSERT INTO iam.sessions (id, user_id, organization_id, expires_at, ip_address, user_agent) VALUES (?, ?, ?, ?, ?, ?)",
            sid, user_id, org_id, _now() + timedelta(seconds=ttl), ip[:45], ua[:300],
        )
        return issue_session_token(session_id=sid, user_id=user_id, ttl_s=ttl), ttl

    def login(self, email: str, password: str, *, remember: bool, ip: str, ua: str) -> Tuple[str, int, Principal]:
        email = (email or "").strip().lower()
        with self.db.tx() as t:
            u = t.one(
                "SELECT u.id, u.password_hash, u.status, u.failed_login_count, u.locked_until, u.is_platform_user, "
                "m.organization_id, m.status AS membership_status, o.status AS org_status "
                "FROM iam.users u LEFT JOIN tenancy.memberships m ON m.user_id = u.id "
                "LEFT JOIN tenancy.organizations o ON o.id = m.organization_id WHERE u.email = ?",
                email,
            )
            if u is None:
                PasswordHasher.burn_time(password)
                audit.record(t, "auth.login", decision="deny", ip=ip, detail={"reason": "unknown_email"})
                raise AuthError(GENERIC_FAILURE)
            uid = str(u["id"])
            if u["locked_until"] and u["locked_until"] > _now():
                PasswordHasher.burn_time(password)
                audit.record(t, "auth.login", actor=uid, decision="deny", ip=ip, detail={"reason": "locked"})
                raise AuthError(f"Too many failed attempts. Try again in {LOCK_MINUTES} minutes.")
            if not PasswordHasher.verify_password(password or "", u["password_hash"]):
                fails = int(u["failed_login_count"]) + 1
                lock = _now() + timedelta(minutes=LOCK_MINUTES) if fails >= MAX_FAILURES else None
                t.execute(
                    "UPDATE iam.users SET failed_login_count = ?, locked_until = ? WHERE id = ?",
                    0 if lock else fails, lock, uid,
                )
                audit.record(t, "auth.login", actor=uid, decision="deny", ip=ip, detail={"reason": "bad_password", "locked": bool(lock)})
                raise AuthError(GENERIC_FAILURE)
            if u["status"] != "active":
                audit.record(t, "auth.login", actor=uid, decision="deny", ip=ip, detail={"reason": u["status"]})
                raise AuthError("This account is not active. Contact your administrator.")
            if not u["is_platform_user"]:
                if u["membership_status"] != "active":
                    audit.record(t, "auth.login", actor=uid, decision="deny", ip=ip, detail={"reason": "membership_suspended"})
                    raise AuthError("Your access has been suspended. Contact your company admin.")
                if u["org_status"] not in ("active", "pending_verification", "rejected"):
                    audit.record(t, "auth.login", actor=uid, org_id=str(u["organization_id"]), decision="deny", ip=ip,
                                 detail={"reason": f"organization_{u['org_status']}"})
                    raise AuthError("Your company's FinKosh account is suspended. Contact FinKosh support.")
            t.execute("UPDATE iam.users SET failed_login_count = 0, locked_until = NULL, last_login_at = SYSUTCDATETIME() WHERE id = ?", uid)
            org_id = str(u["organization_id"]) if u["organization_id"] else None
            token, ttl = self.open_session(t, uid, org_id, remember=remember, ip=ip, ua=ua)
            sid = decode_session_token(token)["sid"]
            principal = load_principal(t, session_id=sid, user_id=uid)
            audit.record(t, "auth.login", actor=uid, org_id=org_id, ip=ip)
        return token, ttl, principal

    def resolve(self, token: str) -> Principal:
        try:
            claims = decode_session_token(token)
        except Exception as exc:
            raise NotAuthenticated("Sign in required.") from exc
        with self.db.tx() as t:
            return load_principal(t, session_id=str(claims["sid"]), user_id=str(claims["sub"]))

    def logout(self, token: str) -> None:
        try:
            claims = decode_session_token(token)
        except Exception:
            return
        with self.db.tx() as t:
            t.execute("UPDATE iam.sessions SET revoked_at = SYSUTCDATETIME() WHERE id = ? AND revoked_at IS NULL", str(claims["sid"]))
            audit.record(t, "auth.logout", actor=str(claims["sub"]))

    def sessions(self, p: Principal) -> list:
        with self.db.tx() as t:
            rows = t.all(
                "SELECT id, created_at, expires_at, ip_address, user_agent FROM iam.sessions "
                "WHERE user_id = ? AND revoked_at IS NULL AND expires_at > SYSUTCDATETIME() ORDER BY created_at DESC",
                p.user_id,
            )
        return [{**r, "id": str(r["id"]), "current": str(r["id"]).lower() == p.session_id.lower()} for r in rows]

    def revoke_session(self, p: Principal, session_id: str) -> None:
        with self.db.tx() as t:
            if t.execute("UPDATE iam.sessions SET revoked_at = SYSUTCDATETIME() WHERE id = TRY_CAST(? AS UNIQUEIDENTIFIER) "
                         "AND user_id = ? AND revoked_at IS NULL", session_id, p.user_id) == 0:
                raise AuthError("Session not found.")
            audit.record(t, "auth.session.revoke", actor=p.user_id, org_id=p.org_id, target_type="session", target_id=session_id)

    def change_password(self, p: Principal, current: str, new: str, *, ip: str, ua: str) -> Tuple[str, int]:
        problem = password_problem(new, p.email, p.name)
        if problem:
            raise AuthError(problem)
        with self.db.tx() as t:
            h = t.scalar("SELECT password_hash FROM iam.users WHERE id = ?", p.user_id)
            if not h or not PasswordHasher.verify_password(current or "", h):
                audit.record(t, "auth.password_change", actor=p.user_id, org_id=p.org_id, decision="deny", ip=ip)
                raise AuthError("Current password is incorrect.")
            t.execute(
                "UPDATE iam.users SET password_hash = ?, must_change_password = 0, password_changed_at = SYSUTCDATETIME(), "
                "updated_at = SYSUTCDATETIME() WHERE id = ?",
                PasswordHasher.hash_password(new), p.user_id,
            )
            # Every other session ends; this one is replaced by a fresh session.
            t.execute("UPDATE iam.sessions SET revoked_at = SYSUTCDATETIME() WHERE user_id = ? AND revoked_at IS NULL", p.user_id)
            audit.record(t, "auth.password_change", actor=p.user_id, org_id=p.org_id, ip=ip)
            return self.open_session(t, p.user_id, p.org_id, remember=False, ip=ip, ua=ua)
