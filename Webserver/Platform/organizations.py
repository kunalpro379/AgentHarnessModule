"""Company-admin operations: people, roles, tool access, usage and billing views.

Every query is filtered by the caller's own organization id, taken from the verified session,
never from the request body.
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
# Permissions a company admin may never hand out through a custom role.
_ADMIN_ONLY = {"org.roles.manage", "org.billing.manage"}


class OrgError(ValueError):
    pass


def temp_password() -> str:
    """Readable one-time password that satisfies the policy; the user must change it."""
    return f"Fk-{secrets.token_urlsafe(9)}-{secrets.randbelow(90) + 10}"


class OrganizationService:
    def __init__(self, db: PlatformDB) -> None:
        self.db = db

    # ---------------------------------------------------------------- overview
    def overview(self, p: Principal) -> Dict[str, Any]:
        p.require("org.billing.read")
        org = p.require_org()
        with self.db.tx() as t:
            subs = t.all(
                """
                SELECT s.id, s.status, s.seats, s.billing_mode, s.monthly_amount_paise, s.currency, s.current_period_end,
                       p.product_key, p.name AS product_name, pl.name AS plan_name, pl.id AS plan_id,
                       (SELECT COUNT(*) FROM billing.seat_assignments a WHERE a.subscription_id = s.id) AS seats_used
                FROM billing.subscriptions s JOIN catalog.products p ON p.id = s.product_id JOIN catalog.plans pl ON pl.id = s.plan_id
                WHERE s.organization_id = ? AND s.status <> 'cancelled' ORDER BY p.sort_order
                """,
                org,
            )
            wallet = t.scalar("SELECT balance FROM billing.credit_wallets WHERE organization_id = ?", org) or 0
            alloc = t.one("SELECT COALESCE(SUM(allocated),0) AS allocated, COALESCE(SUM(consumed),0) AS consumed "
                          "FROM billing.credit_allocations WHERE organization_id = ?", org)
            users = t.one("SELECT COUNT(*) AS total, SUM(CASE WHEN status = 'active' THEN 1 ELSE 0 END) AS active "
                          "FROM tenancy.memberships WHERE organization_id = ?", org)
            month = t.one(
                "SELECT COUNT(*) AS events, COALESCE(SUM(credits),0) AS credits, COALESCE(SUM(cost_paise),0) AS cost_paise, "
                "COUNT(DISTINCT user_id) AS active_users FROM billing.usage_events "
                "WHERE organization_id = ? AND created_at >= DATEFROMPARTS(YEAR(SYSUTCDATETIME()), MONTH(SYSUTCDATETIME()), 1)",
                org,
            )
            daily = t.all(
                "SELECT CAST(created_at AS date) AS day, SUM(credits) AS credits, COUNT(*) AS events FROM billing.usage_events "
                "WHERE organization_id = ? AND created_at >= DATEADD(day, -29, CAST(SYSUTCDATETIME() AS date)) "
                "GROUP BY CAST(created_at AS date) ORDER BY day",
                org,
            )
            org_row = t.one("SELECT id, name, slug, status, billing_mode, contact_email, created_at FROM tenancy.organizations WHERE id = ?", org)
        return {
            "organization": {**org_row, "id": str(org_row["id"])},
            "subscriptions": [{**s, "id": str(s["id"]), "plan_id": str(s["plan_id"])} for s in subs],
            "credits": {"wallet": int(wallet), "allocated": int(alloc["allocated"]), "consumed": int(alloc["consumed"])},
            "users": {"total": int(users["total"] or 0), "active": int(users["active"] or 0)},
            "month": {k: int(v or 0) for k, v in month.items()},
            "daily_usage": [{"day": str(d["day"]), "credits": int(d["credits"] or 0), "events": int(d["events"])} for d in daily],
        }

    # ------------------------------------------------------------------- users
    def list_users(self, p: Principal) -> List[Dict[str, Any]]:
        p.require("org.users.read")
        org = p.require_org()
        with self.db.tx() as t:
            rows = t.all(
                """
                SELECT u.id, u.email, u.display_name, u.status AS account_status, m.status, m.job_title, u.last_login_at, m.created_at,
                       COALESCE(a.allocated, 0) AS credits_allocated, COALESCE(a.consumed, 0) AS credits_consumed
                FROM tenancy.memberships m JOIN iam.users u ON u.id = m.user_id
                LEFT JOIN billing.credit_allocations a ON a.organization_id = m.organization_id AND a.user_id = u.id
                WHERE m.organization_id = ? ORDER BY u.display_name
                """,
                org,
            )
            roles = t.all("SELECT ur.user_id, r.id, r.role_key, r.name FROM iam.user_roles ur JOIN iam.roles r ON r.id = ur.role_id "
                          "WHERE ur.organization_id = ?", org)
            seats = t.all("SELECT a.user_id, s.id AS subscription_id, p.product_key FROM billing.seat_assignments a "
                          "JOIN billing.subscriptions s ON s.id = a.subscription_id JOIN catalog.products p ON p.id = s.product_id "
                          "WHERE s.organization_id = ?", org)
        out = []
        for r in rows:
            uid = str(r["id"])
            out.append({
                **{k: v for k, v in r.items() if k != "id"},
                "id": uid,
                "roles": [{"id": str(x["id"]), "key": x["role_key"], "name": x["name"]} for x in roles if str(x["user_id"]) == uid],
                "seats": [{"subscription_id": str(x["subscription_id"]), "product_key": x["product_key"]} for x in seats if str(x["user_id"]) == uid],
            })
        return out

    def _org_role_ids(self, t: Tx, org: str, role_ids: List[str]) -> List[str]:
        """Roles that may be assigned inside this company: its own roles plus the system company_admin."""
        ok = []
        for rid in role_ids:
            r = t.one("SELECT id, role_key, organization_id, scope FROM iam.roles WHERE id = ?", rid)
            if r is None or r["scope"] != "organization":
                raise OrgError("Unknown role.")
            if r["organization_id"] is None and r["role_key"] != "company_admin":
                raise OrgError("Unknown role.")
            if r["organization_id"] is not None and str(r["organization_id"]).lower() != org.lower():
                raise OrgError("Unknown role.")
            ok.append(str(r["id"]))
        return ok

    def create_user(self, p: Principal, data: Dict[str, Any]) -> Dict[str, Any]:
        p.require("org.users.manage")
        org = p.require_org()
        email = str(data.get("email") or "").strip().lower()
        name = str(data.get("display_name") or "").strip()[:120]
        if not _EMAIL.match(email) or len(name) < 2:
            raise OrgError("Enter a name and a valid email.")
        password = str(data.get("password") or "") or temp_password()
        generated = not data.get("password")
        problem = password_problem(password, email, name)
        if problem:
            raise OrgError(problem)
        with self.db.tx() as t:
            if t.scalar("SELECT 1 FROM iam.users WHERE email = ?", email):
                raise OrgError("A user with this email already exists.")
            role_ids = self._org_role_ids(t, org, [str(x) for x in (data.get("role_ids") or [])])
            if not role_ids:
                member = t.scalar("SELECT id FROM iam.roles WHERE organization_id = ? AND role_key = 'member'", org)
                role_ids = [str(member)] if member else []
            if any(t.scalar("SELECT role_key FROM iam.roles WHERE id = ?", r) == "company_admin" for r in role_ids):
                p.require("org.roles.manage")
            uid = str(t.scalar(
                "INSERT INTO iam.users (email, display_name, password_hash, must_change_password) OUTPUT INSERTED.id VALUES (?, ?, ?, 1)",
                email, name, PasswordHasher.hash_password(password),
            ))
            t.execute("INSERT INTO tenancy.memberships (organization_id, user_id, job_title, created_by) VALUES (?, ?, ?, ?)",
                      org, uid, (str(data.get("job_title") or "").strip()[:80] or None), p.user_id)
            for rid in role_ids:
                t.execute("INSERT INTO iam.user_roles (user_id, role_id, organization_id, granted_by) VALUES (?, ?, ?, ?)", uid, rid, org, p.user_id)
            audit.record(t, "org.user.create", actor=p.user_id, org_id=org, target_type="user", target_id=uid,
                         detail={"email": email, "roles": role_ids})
        # The one-time password is shown once to the admin and never stored in plain text.
        return {"id": uid, "temporary_password": password if generated else None}

    def update_user(self, p: Principal, user_id: str, data: Dict[str, Any]) -> None:
        p.require("org.users.manage")
        org = p.require_org()
        with self.db.tx() as t:
            if not t.scalar("SELECT 1 FROM tenancy.memberships WHERE user_id = ? AND organization_id = ?", user_id, org):
                raise OrgError("User not found.")
            if "status" in data:
                status = str(data["status"])
                if status not in ("active", "suspended"):
                    raise OrgError("Unknown status.")
                if user_id.lower() == p.user_id.lower() and status != "active":
                    raise OrgError("You can't suspend your own account.")
                t.execute("UPDATE tenancy.memberships SET status = ? WHERE user_id = ? AND organization_id = ?", status, user_id, org)
                if status == "suspended":
                    t.execute("UPDATE iam.sessions SET revoked_at = SYSUTCDATETIME() WHERE user_id = ? AND revoked_at IS NULL", user_id)
            if "role_ids" in data:
                role_ids = self._org_role_ids(t, org, [str(x) for x in data["role_ids"] or []])
                admin_role = str(t.scalar("SELECT id FROM iam.roles WHERE role_key = 'company_admin' AND organization_id IS NULL"))
                had_admin = bool(t.scalar("SELECT 1 FROM iam.user_roles WHERE user_id = ? AND role_id = ?", user_id, admin_role))
                if had_admin != (admin_role.lower() in [r.lower() for r in role_ids]):
                    p.require("org.roles.manage")
                    if had_admin:
                        admins = int(t.scalar("SELECT COUNT(*) FROM iam.user_roles WHERE role_id = ? AND organization_id = ?", admin_role, org))
                        if admins <= 1:
                            raise OrgError("A company needs at least one admin.")
                t.execute("DELETE FROM iam.user_roles WHERE user_id = ? AND organization_id = ?", user_id, org)
                for rid in role_ids:
                    t.execute("INSERT INTO iam.user_roles (user_id, role_id, organization_id, granted_by) VALUES (?, ?, ?, ?)", user_id, rid, org, p.user_id)
            if "job_title" in data:
                t.execute("UPDATE tenancy.memberships SET job_title = ? WHERE user_id = ? AND organization_id = ?",
                          (str(data["job_title"] or "").strip()[:80] or None), user_id, org)
            audit.record(t, "org.user.update", actor=p.user_id, org_id=org, target_type="user", target_id=user_id,
                         detail={k: data[k] for k in ("status", "role_ids", "job_title") if k in data})

    def reset_password(self, p: Principal, user_id: str) -> str:
        p.require("org.users.manage")
        org = p.require_org()
        pw = temp_password()
        with self.db.tx() as t:
            if not t.scalar("SELECT 1 FROM tenancy.memberships WHERE user_id = ? AND organization_id = ?", user_id, org):
                raise OrgError("User not found.")
            t.execute("UPDATE iam.users SET password_hash = ?, must_change_password = 1, password_changed_at = SYSUTCDATETIME(), "
                      "failed_login_count = 0, locked_until = NULL WHERE id = ?", PasswordHasher.hash_password(pw), user_id)
            t.execute("UPDATE iam.sessions SET revoked_at = SYSUTCDATETIME() WHERE user_id = ? AND revoked_at IS NULL", user_id)
            audit.record(t, "org.user.reset_password", actor=p.user_id, org_id=org, target_type="user", target_id=user_id)
        return pw

    # ------------------------------------------------------------------- roles
    def list_roles(self, p: Principal) -> Dict[str, Any]:
        p.require("org.users.read")
        org = p.require_org()
        with self.db.tx() as t:
            roles = t.all(
                "SELECT r.id, r.role_key, r.name, r.description, r.is_system, "
                "(SELECT COUNT(*) FROM iam.user_roles ur WHERE ur.role_id = r.id AND ur.organization_id = ?) AS members "
                "FROM iam.roles r WHERE r.organization_id = ? OR (r.organization_id IS NULL AND r.role_key = 'company_admin') "
                "ORDER BY r.is_system DESC, r.name",
                org, org,
            )
            ids = [str(r["id"]) for r in roles]
            perms, caps = [], []
            if ids:
                marks = ",".join("?" for _ in ids)
                perms = t.all(f"SELECT role_id, permission_key FROM iam.role_permissions WHERE role_id IN ({marks})", *ids)
                caps = t.all(f"SELECT role_id, capability_key FROM governance.role_capabilities WHERE role_id IN ({marks})", *ids)
            all_perms = t.all("SELECT permission_key, category, description FROM iam.permissions WHERE scope = 'organization' ORDER BY category, permission_key")
            granted = t.all(
                "SELECT c.capability_key, c.kind, c.name, c.description, c.risk FROM governance.organization_capabilities oc "
                "JOIN governance.capabilities c ON c.capability_key = oc.capability_key WHERE oc.organization_id = ? AND c.status = 'active' "
                "ORDER BY c.kind, c.name",
                org,
            )
        return {
            "roles": [{
                **{k: v for k, v in r.items() if k != "id"}, "id": str(r["id"]),
                "editable": not r["is_system"],
                "permissions": [x["permission_key"] for x in perms if str(x["role_id"]) == str(r["id"])],
                "capabilities": [x["capability_key"] for x in caps if str(x["role_id"]) == str(r["id"])],
            } for r in roles],
            "permissions": [{**x, "assignable": x["permission_key"] not in _ADMIN_ONLY} for x in all_perms],
            "capabilities": granted,
        }

    def save_role(self, p: Principal, data: Dict[str, Any], role_id: Optional[str] = None) -> str:
        p.require("org.roles.manage")
        org = p.require_org()
        name = str(data.get("name") or "").strip()[:80]
        if len(name) < 2:
            raise OrgError("Give the role a name.")
        perms = sorted({str(x) for x in (data.get("permissions") or [])})
        caps = sorted({str(x) for x in (data.get("capabilities") or [])})
        with self.db.tx() as t:
            valid = {r["permission_key"] for r in t.all("SELECT permission_key FROM iam.permissions WHERE scope = 'organization'")}
            bad = [x for x in perms if x not in valid or x in _ADMIN_ONLY]
            if bad:
                raise AccessDenied(f"These permissions can't be given to a custom role: {', '.join(bad)}")
            granted = {r["capability_key"] for r in t.all("SELECT capability_key FROM governance.organization_capabilities WHERE organization_id = ?", org)}
            beyond = [c for c in caps if c not in granted]
            if beyond:
                raise AccessDenied(f"Your company hasn't been granted: {', '.join(beyond)}. Request access first.")
            if role_id:
                if t.execute("UPDATE iam.roles SET name = ?, description = ? WHERE id = ? AND organization_id = ? AND is_system = 0",
                             name, (str(data.get("description") or "")[:300] or None), role_id, org) == 0:
                    raise OrgError("Role not found or not editable.")
            else:
                key = re.sub(r"[^a-z0-9_]+", "_", name.lower()).strip("_")[:50] or "role"
                if not _ROLE_KEY.match(key):
                    key = f"role_{key}"[:50]
                if t.scalar("SELECT 1 FROM iam.roles WHERE organization_id = ? AND role_key = ?", org, key):
                    key = f"{key}_{secrets.token_hex(2)}"
                role_id = str(t.scalar(
                    "INSERT INTO iam.roles (organization_id, role_key, name, description, scope, is_system) OUTPUT INSERTED.id "
                    "VALUES (?, ?, ?, ?, 'organization', 0)",
                    org, key, name, (str(data.get("description") or "")[:300] or None),
                ))
            t.execute("DELETE FROM iam.role_permissions WHERE role_id = ?", role_id)
            for x in perms:
                t.execute("INSERT INTO iam.role_permissions (role_id, permission_key) VALUES (?, ?)", role_id, x)
            t.execute("DELETE FROM governance.role_capabilities WHERE role_id = ?", role_id)
            for c in caps:
                t.execute("INSERT INTO governance.role_capabilities (role_id, capability_key) VALUES (?, ?)", role_id, c)
            audit.record(t, "org.role.save", actor=p.user_id, org_id=org, target_type="role", target_id=role_id,
                         detail={"name": name, "permissions": perms, "capabilities": caps})
        return role_id

    def delete_role(self, p: Principal, role_id: str) -> None:
        p.require("org.roles.manage")
        org = p.require_org()
        with self.db.tx() as t:
            r = t.one("SELECT role_key FROM iam.roles WHERE id = ? AND organization_id = ? AND is_system = 0", role_id, org)
            if r is None:
                raise OrgError("Role not found or not editable.")
            if r["role_key"] == "member":
                raise OrgError("The member role is the default for new users and can't be deleted.")
            if t.scalar("SELECT COUNT(*) FROM iam.user_roles WHERE role_id = ?", role_id):
                raise OrgError("Move users off this role first.")
            t.execute("DELETE FROM iam.roles WHERE id = ?", role_id)
            audit.record(t, "org.role.delete", actor=p.user_id, org_id=org, target_type="role", target_id=role_id)

    # ------------------------------------------------------------ capabilities
    def capabilities(self, p: Principal) -> Dict[str, Any]:
        p.require("org.capabilities.manage")
        org = p.require_org()
        with self.db.tx() as t:
            caps = t.all(
                "SELECT c.capability_key, c.kind, c.name, c.description, c.risk, "
                "CASE WHEN oc.capability_key IS NULL THEN 0 ELSE 1 END AS granted, "
                "(SELECT TOP 1 status FROM governance.capability_requests r WHERE r.organization_id = ? AND r.capability_key = c.capability_key "
                " ORDER BY r.created_at DESC) AS last_request "
                "FROM governance.capabilities c LEFT JOIN governance.organization_capabilities oc "
                "ON oc.capability_key = c.capability_key AND oc.organization_id = ? WHERE c.status = 'active' ORDER BY c.kind, c.name",
                org, org,
            )
        return {"capabilities": [{**c, "granted": bool(c["granted"])} for c in caps]}

    def request_capability(self, p: Principal, key: str, note: str) -> None:
        p.require("org.capabilities.manage")
        org = p.require_org()
        with self.db.tx() as t:
            if not t.scalar("SELECT 1 FROM governance.capabilities WHERE capability_key = ? AND status = 'active'", key):
                raise OrgError("Unknown capability.")
            if t.scalar("SELECT 1 FROM governance.organization_capabilities WHERE organization_id = ? AND capability_key = ?", org, key):
                raise OrgError("Your company already has this.")
            if t.scalar("SELECT 1 FROM governance.capability_requests WHERE organization_id = ? AND capability_key = ? AND status = 'pending'", org, key):
                raise OrgError("A request is already pending.")
            t.execute("INSERT INTO governance.capability_requests (organization_id, capability_key, note, requested_by) VALUES (?, ?, ?, ?)",
                      org, key, (note or "")[:500] or None, p.user_id)
            audit.record(t, "org.capability.request", actor=p.user_id, org_id=org, target_type="capability", target_id=key)

    # ------------------------------------------------------------ usage, bills
    def usage(self, p: Principal, days: int = 30) -> Dict[str, Any]:
        p.require("org.usage.read")
        org = p.require_org()
        days = max(1, min(int(days), 366))
        with self.db.tx() as t:
            per_user = t.all(
                """
                SELECT u.id, u.display_name, u.email, COUNT(e.id) AS events, COALESCE(SUM(e.credits),0) AS credits,
                       COALESCE(SUM(e.input_tokens + e.output_tokens),0) AS tokens, COALESCE(SUM(e.cost_paise),0) AS cost_paise,
                       MAX(e.created_at) AS last_used
                FROM tenancy.memberships m JOIN iam.users u ON u.id = m.user_id
                LEFT JOIN billing.usage_events e ON e.user_id = u.id AND e.organization_id = m.organization_id
                     AND e.created_at >= DATEADD(day, -?, SYSUTCDATETIME())
                WHERE m.organization_id = ? GROUP BY u.id, u.display_name, u.email ORDER BY credits DESC, u.display_name
                """,
                days, org,
            )
            by_type = t.all("SELECT event_type, COUNT(*) AS events, SUM(credits) AS credits FROM billing.usage_events "
                            "WHERE organization_id = ? AND created_at >= DATEADD(day, -?, SYSUTCDATETIME()) GROUP BY event_type", org, days)
            by_product = t.all("SELECT product_key, COUNT(*) AS events, SUM(credits) AS credits FROM billing.usage_events "
                               "WHERE organization_id = ? AND created_at >= DATEADD(day, -?, SYSUTCDATETIME()) GROUP BY product_key", org, days)
        return {"days": days, "users": [{**u, "id": str(u["id"])} for u in per_user], "by_type": by_type, "by_product": by_product}

    def user_report(self, p: Principal, user_id: str, days: int = 30) -> Dict[str, Any]:
        p.require("org.reports.users")
        org = p.require_org()
        with self.db.tx() as t:
            u = t.one("SELECT u.id, u.display_name, u.email, m.job_title, u.last_login_at FROM tenancy.memberships m "
                      "JOIN iam.users u ON u.id = m.user_id WHERE m.organization_id = ? AND u.id = ?", org, user_id)
            if u is None:
                raise OrgError("User not found.")
            daily = t.all("SELECT CAST(created_at AS date) AS day, event_type, COUNT(*) AS events, SUM(credits) AS credits "
                          "FROM billing.usage_events WHERE organization_id = ? AND user_id = ? AND created_at >= DATEADD(day, -?, SYSUTCDATETIME()) "
                          "GROUP BY CAST(created_at AS date), event_type ORDER BY day", org, user_id, max(1, min(days, 366)))
            alloc = t.one("SELECT allocated, consumed FROM billing.credit_allocations WHERE organization_id = ? AND user_id = ?", org, user_id)
            audit.record(t, "org.report.user", actor=p.user_id, org_id=org, target_type="user", target_id=user_id)
        return {"user": {**u, "id": str(u["id"])}, "daily": [{**d, "day": str(d["day"])} for d in daily],
                "credits": {"allocated": int((alloc or {}).get("allocated") or 0), "consumed": int((alloc or {}).get("consumed") or 0)}}

    def invoices(self, p: Principal) -> List[Dict[str, Any]]:
        p.require("org.billing.read")
        org = p.require_org()
        with self.db.tx() as t:
            rows = t.all("SELECT id, invoice_number, kind, currency, subtotal_paise, tax_paise, total_paise, status, lines_json, issued_at, paid_at "
                         "FROM billing.invoices WHERE organization_id = ? ORDER BY issued_at DESC", org)
        return [{**r, "id": str(r["id"])} for r in rows]

    def ledger(self, p: Principal, limit: int = 100) -> List[Dict[str, Any]]:
        p.require("org.billing.read")
        org = p.require_org()
        with self.db.tx() as t:
            return t.all(
                "SELECT TOP (?) l.id, l.delta, l.wallet_after, l.reason, l.reference_id, l.note, l.created_at, u.display_name AS user_name "
                "FROM billing.credit_ledger l LEFT JOIN iam.users u ON u.id = l.user_id WHERE l.organization_id = ? ORDER BY l.id DESC",
                max(1, min(limit, 500)), org,
            )
