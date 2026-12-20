"""Admin RBAC service for AgentSena: user creation, role assignment, and permission management.

Works for both CLI-created platform admins (platform_owner) and organization admins
(company_admin), using the AgentSena SQL Server database.
"""
from __future__ import annotations

import re
import secrets
from typing import Any, Dict, List, Optional

from Webserver.Platform import audit
from Webserver.Platform.db import PlatformDB, Tx
from Webserver.Platform.rbac import AccessDenied, Principal
from Webserver.Platform.security import PasswordHasher, password_problem

_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,24}$")
_ROLE_KEY = re.compile(r"^[a-z][a-z0-9_]{1,59}$")
_DEFAULT_ORG_SLUG = "agentsena-workspace"


class AdminRbacError(ValueError):
    pass


def _temp_password() -> str:
    return f"As-{secrets.token_urlsafe(9)}-{secrets.randbelow(90) + 10}"


def _require_admin(p: Principal) -> None:
    if p.is_platform or "platform_owner" in p.roles or "company_admin" in p.roles:
        return
    if p.can("org.users.manage") or p.can("org.roles.manage"):
        return
    raise AccessDenied("Admin access required.")


def ensure_default_org(t: Tx) -> str:
    """Return the default AgentSena workspace organization id, creating it if missing."""
    row = t.one("SELECT id FROM tenancy.organizations WHERE slug = ?", _DEFAULT_ORG_SLUG)
    if row:
        return str(row["id"])
    first = t.one("SELECT TOP 1 id FROM tenancy.organizations ORDER BY created_at ASC")
    if first:
        return str(first["id"])
    org_id = t.scalar(
        """
        INSERT INTO tenancy.organizations (name, slug, status, billing_mode, contact_email)
        OUTPUT INSERTED.id
        VALUES (?, ?, 'active', 'self_managed', 'admin@agentsena.local')
        """,
        "AgentSena Workspace",
        _DEFAULT_ORG_SLUG,
    )
    return str(org_id)


class AdminRbacService:
    def __init__(self, db: PlatformDB) -> None:
        self.db = db

    def _scope_org(self, t: Tx, p: Principal) -> str:
        return p.org_id or ensure_default_org(t)

    def list_users(self, p: Principal) -> List[Dict[str, Any]]:
        _require_admin(p)
        with self.db.tx() as t:
            org = self._scope_org(t, p)
            rows = t.all(
                """
                SELECT u.id, u.email, u.display_name, u.status AS account_status,
                       u.is_platform_user, u.last_login_at, u.created_at,
                       COALESCE(m.status, u.status) AS membership_status,
                       m.job_title
                FROM iam.users u
                LEFT JOIN tenancy.memberships m ON m.user_id = u.id AND m.organization_id = ?
                WHERE (m.organization_id = ? OR (? = 1 AND u.is_platform_user = 1))
                ORDER BY u.display_name
                """,
                org,
                org,
                1 if p.is_platform else 0,
            )
            role_rows = t.all(
                """
                SELECT ur.user_id, r.id, r.role_key, r.name
                FROM iam.user_roles ur
                JOIN iam.roles r ON r.id = ur.role_id
                WHERE ur.organization_id = ? OR ur.organization_id IS NULL
                """,
                org,
            )
        by_user: Dict[str, List[Dict[str, str]]] = {}
        for rr in role_rows:
            by_user.setdefault(str(rr["user_id"]), []).append(
                {"id": str(rr["id"]), "key": rr["role_key"], "name": rr["name"]}
            )
        out = []
        for r in rows:
            uid = str(r["id"])
            out.append(
                {
                    "id": uid,
                    "email": r["email"],
                    "display_name": r["display_name"],
                    "status": r["membership_status"] or r["account_status"],
                    "job_title": r["job_title"],
                    "is_platform_user": bool(r["is_platform_user"]),
                    "last_login_at": r["last_login_at"].isoformat() if r["last_login_at"] else None,
                    "roles": by_user.get(uid, []),
                }
            )
        return out

    def create_user(
        self,
        p: Principal,
        *,
        email: str,
        display_name: str,
        job_title: str = "",
        password: Optional[str] = None,
        role_ids: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        _require_admin(p)
        clean_email = email.strip().lower()
        if not _EMAIL.match(clean_email):
            raise AdminRbacError("Invalid email address.")
        clean_name = display_name.strip()[:120]
        if not clean_name:
            raise AdminRbacError("Display name is required.")

        generated: Optional[str] = None
        if password and password.strip():
            raw_pw = password.strip()
            prob = password_problem(raw_pw, clean_email, clean_name)
            if prob:
                raise AdminRbacError(prob)
            must_change = 0
        else:
            raw_pw = _temp_password()
            generated = raw_pw
            must_change = 1

        pw_hash = PasswordHasher.hash_password(raw_pw)

        with self.db.tx() as t:
            org = self._scope_org(t, p)
            if t.one("SELECT 1 FROM iam.users WHERE email = ?", clean_email):
                raise AdminRbacError(f"User {clean_email} already exists.")
            uid = t.scalar(
                """
                INSERT INTO iam.users (email, display_name, password_hash, is_platform_user, must_change_password)
                OUTPUT INSERTED.id
                VALUES (?, ?, ?, 0, ?)
                """,
                clean_email,
                clean_name,
                pw_hash,
                must_change,
            )
            t.execute(
                "INSERT INTO tenancy.memberships (organization_id, user_id, status, job_title) VALUES (?, ?, 'active', ?)",
                org,
                uid,
                job_title.strip()[:80] or None,
            )
            target_roles = [r for r in (role_ids or []) if r]
            if not target_roles:
                default_role = t.scalar(
                    "SELECT id FROM iam.roles WHERE role_key = 'member' AND organization_id IS NULL"
                )
                if default_role:
                    target_roles = [str(default_role)]
            for rid in target_roles:
                valid = t.one(
                    "SELECT id FROM iam.roles WHERE id = ? AND (organization_id IS NULL OR organization_id = ?)",
                    rid,
                    org,
                )
                if valid:
                    t.execute(
                        "INSERT INTO iam.user_roles (user_id, role_id, organization_id) VALUES (?, ?, ?)",
                        uid,
                        rid,
                        org,
                    )
            audit.record(
                t,
                "admin.user.created",
                actor=p.user_id,
                org_id=org,
                target_type="user",
                target_id=str(uid),
                detail={"email": clean_email, "roles": target_roles},
            )
        return {
            "id": str(uid),
            "email": clean_email,
            "display_name": clean_name,
            "temporary_password": generated,
        }

    def update_user(
        self,
        p: Principal,
        user_id: str,
        *,
        status: Optional[str] = None,
        role_ids: Optional[List[str]] = None,
        display_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        _require_admin(p)
        with self.db.tx() as t:
            org = self._scope_org(t, p)
            user_row = t.one("SELECT id, is_platform_user FROM iam.users WHERE id = ?", user_id)
            if not user_row:
                raise AdminRbacError("User not found.")
            if status is not None:
                if status not in ("active", "suspended"):
                    raise AdminRbacError("Status must be active or suspended.")
                t.execute("UPDATE iam.users SET status = ?, updated_at = SYSUTCDATETIME() WHERE id = ?", status, user_id)
                t.execute(
                    "UPDATE tenancy.memberships SET status = ? WHERE organization_id = ? AND user_id = ?",
                    status,
                    org,
                    user_id,
                )
                if status == "suspended":
                    t.execute(
                        "UPDATE iam.sessions SET revoked_at = SYSUTCDATETIME() WHERE user_id = ? AND revoked_at IS NULL",
                        user_id,
                    )
            if display_name is not None and display_name.strip():
                t.execute(
                    "UPDATE iam.users SET display_name = ?, updated_at = SYSUTCDATETIME() WHERE id = ?",
                    display_name.strip()[:120],
                    user_id,
                )
            if role_ids is not None:
                t.execute("DELETE FROM iam.user_roles WHERE user_id = ? AND organization_id = ?", user_id, org)
                for rid in role_ids:
                    valid = t.one(
                        "SELECT id FROM iam.roles WHERE id = ? AND (organization_id IS NULL OR organization_id = ?)",
                        rid,
                        org,
                    )
                    if valid:
                        t.execute(
                            "INSERT INTO iam.user_roles (user_id, role_id, organization_id) VALUES (?, ?, ?)",
                            user_id,
                            rid,
                            org,
                        )
            audit.record(
                t,
                "admin.user.updated",
                actor=p.user_id,
                org_id=org,
                target_type="user",
                target_id=user_id,
                detail={"status": status, "role_ids": role_ids},
            )
        return {"id": user_id, "updated": True}

    def reset_password(self, p: Principal, user_id: str) -> Dict[str, Any]:
        _require_admin(p)
        raw_pw = _temp_password()
        pw_hash = PasswordHasher.hash_password(raw_pw)
        with self.db.tx() as t:
            org = self._scope_org(t, p)
            if not t.one("SELECT 1 FROM iam.users WHERE id = ?", user_id):
                raise AdminRbacError("User not found.")
            t.execute(
                "UPDATE iam.users SET password_hash = ?, must_change_password = 1, updated_at = SYSUTCDATETIME() WHERE id = ?",
                pw_hash,
                user_id,
            )
            t.execute(
                "UPDATE iam.sessions SET revoked_at = SYSUTCDATETIME() WHERE user_id = ? AND revoked_at IS NULL",
                user_id,
            )
            audit.record(
                t,
                "admin.user.password_reset",
                actor=p.user_id,
                org_id=org,
                target_type="user",
                target_id=user_id,
            )
        return {"id": user_id, "temporary_password": raw_pw}

    def list_roles(self, p: Principal) -> Dict[str, Any]:
        _require_admin(p)
        with self.db.tx() as t:
            org = self._scope_org(t, p)
            roles = t.all(
                """
                SELECT id, role_key, name, description, scope, is_system
                FROM iam.roles
                WHERE (organization_id = ? OR (organization_id IS NULL AND scope = 'organization'))
                ORDER BY is_system DESC, name ASC
                """,
                org,
            )
            perms = t.all("SELECT role_id, permission_key FROM iam.role_permissions")
            all_perms = t.all(
                "SELECT permission_key, scope, category, description FROM iam.permissions WHERE scope = 'organization' ORDER BY category, permission_key"
            )
        perm_map: Dict[str, List[str]] = {}
        for pr in perms:
            perm_map.setdefault(str(pr["role_id"]), []).append(pr["permission_key"])
        return {
            "roles": [
                {
                    "id": str(r["id"]),
                    "role_key": r["role_key"],
                    "name": r["name"],
                    "description": r["description"] or "",
                    "scope": r["scope"],
                    "is_system": bool(r["is_system"]),
                    "permissions": sorted(perm_map.get(str(r["id"]), [])),
                }
                for r in roles
            ],
            "permissions": [
                {
                    "key": ap["permission_key"],
                    "category": ap["category"],
                    "description": ap["description"],
                }
                for ap in all_perms
            ],
        }

    def create_role(
        self,
        p: Principal,
        *,
        role_key: str,
        name: str,
        description: str = "",
        permissions: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        _require_admin(p)
        key = role_key.strip().lower()
        if not _ROLE_KEY.match(key):
            raise AdminRbacError("Role key must be lowercase alphanumeric/underscore (2-60 chars).")
        clean_name = name.strip()[:80]
        if not clean_name:
            raise AdminRbacError("Role name is required.")
        with self.db.tx() as t:
            org = self._scope_org(t, p)
            if t.one("SELECT 1 FROM iam.roles WHERE role_key = ? AND (organization_id = ? OR organization_id IS NULL)", key, org):
                raise AdminRbacError(f"Role {key} already exists.")
            rid = t.scalar(
                """
                INSERT INTO iam.roles (organization_id, role_key, name, description, scope, is_system)
                OUTPUT INSERTED.id
                VALUES (?, ?, ?, ?, 'organization', 0)
                """,
                org,
                key,
                clean_name,
                description.strip()[:300],
            )
            for perm in set(permissions or []):
                if t.one("SELECT 1 FROM iam.permissions WHERE permission_key = ? AND scope = 'organization'", perm):
                    t.execute("INSERT INTO iam.role_permissions (role_id, permission_key) VALUES (?, ?)", rid, perm)
            audit.record(
                t,
                "admin.role.created",
                actor=p.user_id,
                org_id=org,
                target_type="role",
                target_id=str(rid),
                detail={"role_key": key, "permissions": list(permissions or [])},
            )
        return {"id": str(rid), "role_key": key, "name": clean_name}

    def update_role(
        self,
        p: Principal,
        role_id: str,
        *,
        name: Optional[str] = None,
        description: Optional[str] = None,
        permissions: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        _require_admin(p)
        with self.db.tx() as t:
            org = self._scope_org(t, p)
            row = t.one(
                "SELECT id, is_system FROM iam.roles WHERE id = ? AND (organization_id = ? OR organization_id IS NULL)",
                role_id,
                org,
            )
            if not row:
                raise AdminRbacError("Role not found.")
            if name is not None and name.strip():
                t.execute("UPDATE iam.roles SET name = ? WHERE id = ?", name.strip()[:80], role_id)
            if description is not None:
                t.execute("UPDATE iam.roles SET description = ? WHERE id = ?", description.strip()[:300], role_id)
            if permissions is not None:
                t.execute("DELETE FROM iam.role_permissions WHERE role_id = ?", role_id)
                for perm in set(permissions):
                    if t.one("SELECT 1 FROM iam.permissions WHERE permission_key = ? AND scope = 'organization'", perm):
                        t.execute("INSERT INTO iam.role_permissions (role_id, permission_key) VALUES (?, ?)", role_id, perm)
            audit.record(
                t,
                "admin.role.updated",
                actor=p.user_id,
                org_id=org,
                target_type="role",
                target_id=role_id,
                detail={"permissions": permissions},
            )
        return {"id": role_id, "updated": True}
