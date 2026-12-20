"""Product-owner (super admin) operations across all companies."""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

from Webserver.Platform import audit
from Webserver.Platform.db import PlatformDB
from Webserver.Platform.rbac import Principal

_CAP_KEY = re.compile(r"^(tool|mcp|internet|privacy|model)\.[a-z0-9_\-]{2,60}$")
_URL = re.compile(r"^https://[^\s]{4,300}$")


class OwnerError(ValueError):
    pass


class OwnerService:
    def __init__(self, db: PlatformDB) -> None:
        self.db = db

    def overview(self, p: Principal) -> Dict[str, Any]:
        p.require("platform.organizations.read", "platform.billing.read")
        with self.db.tx() as t:
            orgs = t.one("SELECT COUNT(*) AS total, SUM(CASE WHEN status = 'active' THEN 1 ELSE 0 END) AS active FROM tenancy.organizations")
            mrr = t.one("SELECT COALESCE(SUM(monthly_amount_paise),0) AS mrr_paise, COALESCE(SUM(seats),0) AS seats, COUNT(*) AS subscriptions "
                        "FROM billing.subscriptions WHERE status = 'active'")
            users = t.scalar("SELECT COUNT(*) FROM tenancy.memberships WHERE status = 'active'")
            revenue = t.all(
                "SELECT FORMAT(paid_at, 'yyyy-MM') AS month, SUM(total_paise) AS paid_paise, COUNT(*) AS invoices FROM billing.invoices "
                "WHERE status = 'paid' AND paid_at >= DATEADD(month, -11, DATEFROMPARTS(YEAR(SYSUTCDATETIME()), MONTH(SYSUTCDATETIME()), 1)) "
                "GROUP BY FORMAT(paid_at, 'yyyy-MM') ORDER BY month"
            )
            by_product = t.all(
                "SELECT p.name AS product, COUNT(s.id) AS subscriptions, COALESCE(SUM(s.seats),0) AS seats, COALESCE(SUM(s.monthly_amount_paise),0) AS mrr_paise "
                "FROM catalog.products p LEFT JOIN billing.subscriptions s ON s.product_id = p.id AND s.status = 'active' "
                "GROUP BY p.name, p.sort_order ORDER BY p.sort_order"
            )
            usage = t.one("SELECT COALESCE(SUM(credits),0) AS credits, COUNT(*) AS events FROM billing.usage_events "
                          "WHERE created_at >= DATEFROMPARTS(YEAR(SYSUTCDATETIME()), MONTH(SYSUTCDATETIME()), 1)")
            pending = t.scalar("SELECT COUNT(*) FROM governance.capability_requests WHERE status = 'pending'")
        return {
            "organizations": {"total": int(orgs["total"] or 0), "active": int(orgs["active"] or 0)},
            "mrr_paise": int(mrr["mrr_paise"]), "seats": int(mrr["seats"]), "subscriptions": int(mrr["subscriptions"]),
            "active_users": int(users or 0), "revenue": revenue, "by_product": by_product,
            "usage_month": {k: int(v) for k, v in usage.items()}, "pending_requests": int(pending or 0),
        }

    def organizations(self, p: Principal, query: str = "") -> List[Dict[str, Any]]:
        p.require("platform.organizations.read")
        q = f"%{query.strip()[:80]}%"
        with self.db.tx() as t:
            rows = t.all(
                """
                SELECT o.id, o.name, o.slug, o.status, o.billing_mode, o.contact_email, o.industry, o.created_at,
                       (SELECT COUNT(*) FROM tenancy.memberships m WHERE m.organization_id = o.id) AS users,
                       (SELECT COALESCE(SUM(s.monthly_amount_paise),0) FROM billing.subscriptions s WHERE s.organization_id = o.id AND s.status = 'active') AS mrr_paise,
                       (SELECT COALESCE(SUM(s.seats),0) FROM billing.subscriptions s WHERE s.organization_id = o.id AND s.status = 'active') AS seats,
                       (SELECT STRING_AGG(pr.name, ', ') FROM billing.subscriptions s JOIN catalog.products pr ON pr.id = s.product_id
                         WHERE s.organization_id = o.id AND s.status = 'active') AS products,
                       COALESCE((SELECT balance FROM billing.credit_wallets w WHERE w.organization_id = o.id), 0) AS wallet
                FROM tenancy.organizations o WHERE o.name LIKE ? OR o.contact_email LIKE ? ORDER BY o.created_at DESC
                """,
                q, q,
            )
        return [{**r, "id": str(r["id"])} for r in rows]

    def organization(self, p: Principal, org_id: str) -> Dict[str, Any]:
        p.require("platform.organizations.read")
        with self.db.tx() as t:
            org = t.one("SELECT * FROM tenancy.organizations WHERE id = ?", org_id)
            if org is None:
                raise OwnerError("Company not found.")
            subs = t.all(
                "SELECT s.id, s.status, s.seats, s.billing_mode, s.monthly_amount_paise, s.current_period_end, p.name AS product_name, pl.name AS plan_name, "
                "s.product_id, s.plan_id, "
                "(SELECT COUNT(*) FROM billing.seat_assignments a WHERE a.subscription_id = s.id) AS seats_used "
                "FROM billing.subscriptions s JOIN catalog.products p ON p.id = s.product_id JOIN catalog.plans pl ON pl.id = s.plan_id "
                "WHERE s.organization_id = ? ORDER BY s.created_at DESC", org_id)
            admins = t.all(
                "SELECT u.id, u.display_name, u.email, u.last_login_at FROM iam.user_roles ur JOIN iam.roles r ON r.id = ur.role_id "
                "JOIN iam.users u ON u.id = ur.user_id WHERE ur.organization_id = ? AND r.role_key = 'company_admin'", org_id)
            caps = t.all(
                "SELECT c.capability_key, c.kind, c.name, c.risk, CASE WHEN oc.capability_key IS NULL THEN 0 ELSE 1 END AS granted "
                "FROM governance.capabilities c LEFT JOIN governance.organization_capabilities oc "
                "ON oc.capability_key = c.capability_key AND oc.organization_id = ? WHERE c.status = 'active' ORDER BY c.kind, c.name", org_id)
            usage = t.all(
                "SELECT FORMAT(created_at, 'yyyy-MM-dd') AS day, SUM(credits) AS credits, COUNT(*) AS events FROM billing.usage_events "
                "WHERE organization_id = ? AND created_at >= DATEADD(day, -29, SYSUTCDATETIME()) GROUP BY FORMAT(created_at, 'yyyy-MM-dd') ORDER BY day", org_id)
            invoices = t.all("SELECT TOP 20 id, invoice_number, kind, total_paise, status, issued_at FROM billing.invoices "
                             "WHERE organization_id = ? ORDER BY issued_at DESC", org_id)
            wallet = t.scalar("SELECT balance FROM billing.credit_wallets WHERE organization_id = ?", org_id) or 0
            users = t.scalar("SELECT COUNT(*) FROM tenancy.memberships WHERE organization_id = ?", org_id)
        return {
            "organization": {**org, "id": str(org["id"])},
            "subscriptions": [{**s, "id": str(s["id"]), "product_id": str(s["product_id"]), "plan_id": str(s["plan_id"])} for s in subs],
            "admins": [{**a, "id": str(a["id"])} for a in admins],
            "capabilities": [{**c, "granted": bool(c["granted"])} for c in caps],
            "usage": usage, "invoices": [{**i, "id": str(i["id"])} for i in invoices],
            "wallet": int(wallet), "users": int(users or 0),
        }

    def update_organization(self, p: Principal, org_id: str, data: Dict[str, Any]) -> None:
        p.require("platform.organizations.manage")
        sets: Dict[str, Any] = {}
        if "status" in data:
            if data["status"] not in ("active", "suspended", "cancelled"):
                raise OwnerError("Unknown status.")
            sets["status"] = data["status"]
        if "billing_mode" in data:
            if data["billing_mode"] not in ("self_managed", "owner_managed"):
                raise OwnerError("Unknown billing mode.")
            sets["billing_mode"] = data["billing_mode"]
        if not sets:
            return
        with self.db.tx() as t:
            cols = ", ".join(f"{k} = ?" for k in sets)
            if t.execute(f"UPDATE tenancy.organizations SET {cols}, updated_at = SYSUTCDATETIME() WHERE id = ?", *sets.values(), org_id) == 0:
                raise OwnerError("Company not found.")
            if sets.get("status") in ("suspended", "cancelled"):
                t.execute("UPDATE iam.sessions SET revoked_at = SYSUTCDATETIME() WHERE organization_id = ? AND revoked_at IS NULL", org_id)
            audit.record(t, "platform.organization.update", actor=p.user_id, org_id=org_id, target_type="organization", target_id=org_id, detail=sets)

    # ------------------------------------------------------------ capabilities
    def capabilities(self, p: Principal) -> Dict[str, Any]:
        p.require("platform.capabilities.manage")
        with self.db.tx() as t:
            caps = t.all("SELECT c.*, (SELECT COUNT(*) FROM governance.organization_capabilities oc WHERE oc.capability_key = c.capability_key) AS companies "
                         "FROM governance.capabilities c ORDER BY c.kind, c.name")
            reqs = t.all(
                "SELECT r.id, r.capability_key, r.note, r.status, r.created_at, o.name AS company, o.id AS organization_id, u.display_name AS requested_by "
                "FROM governance.capability_requests r JOIN tenancy.organizations o ON o.id = r.organization_id "
                "JOIN iam.users u ON u.id = r.requested_by ORDER BY CASE r.status WHEN 'pending' THEN 0 ELSE 1 END, r.created_at DESC")
        return {"capabilities": caps, "requests": [{**r, "id": str(r["id"]), "organization_id": str(r["organization_id"])} for r in reqs]}

    def save_capability(self, p: Principal, data: Dict[str, Any]) -> str:
        """Register a tool or MCP server. MCP config holds the endpoint only; credentials stay in the server env."""
        p.require("platform.capabilities.manage")
        key = str(data.get("capability_key") or "").strip().lower()
        kind = str(data.get("kind") or "").strip()
        if not _CAP_KEY.match(key):
            raise OwnerError("Key must look like mcp.my_server or tool.my_tool.")
        if kind not in ("tool", "mcp_server", "internet", "privacy", "model"):
            raise OwnerError("Unknown kind.")
        risk = str(data.get("risk") or "read")
        if risk not in ("read", "write", "external", "sensitive"):
            raise OwnerError("Unknown risk level.")
        config: Optional[str] = None
        if kind == "mcp_server":
            url = str(data.get("url") or "").strip()
            if not _URL.match(url):
                raise OwnerError("MCP servers need an https:// URL.")
            config = json.dumps({"transport": "http", "url": url})
        name = str(data.get("name") or "").strip()[:120]
        desc = str(data.get("description") or "").strip()[:500]
        if not name or not desc:
            raise OwnerError("Give it a name and a description.")
        status = str(data.get("status") or "active")
        with self.db.tx() as t:
            if t.scalar("SELECT 1 FROM governance.capabilities WHERE capability_key = ?", key):
                t.execute("UPDATE governance.capabilities SET name = ?, description = ?, risk = ?, config_json = COALESCE(?, config_json), status = ? "
                          "WHERE capability_key = ?", name, desc, risk, config, status, key)
            else:
                t.execute("INSERT INTO governance.capabilities (capability_key, kind, name, description, risk, config_json, status) VALUES (?, ?, ?, ?, ?, ?, ?)",
                          key, kind, name, desc, risk, config, status)
            audit.record(t, "platform.capability.save", actor=p.user_id, target_type="capability", target_id=key, detail={"kind": kind, "risk": risk})
        return key

    def set_grants(self, p: Principal, org_id: str, keys: List[str]) -> None:
        """Replace a company's granted capabilities. Revoked ones also leave every role in that company."""
        p.require("platform.capabilities.manage")
        wanted = sorted({str(k) for k in keys})
        with self.db.tx() as t:
            if not t.scalar("SELECT 1 FROM tenancy.organizations WHERE id = ?", org_id):
                raise OwnerError("Company not found.")
            known = {r["capability_key"] for r in t.all("SELECT capability_key FROM governance.capabilities")}
            bad = [k for k in wanted if k not in known]
            if bad:
                raise OwnerError(f"Unknown capability: {', '.join(bad)}")
            current = {r["capability_key"] for r in t.all("SELECT capability_key FROM governance.organization_capabilities WHERE organization_id = ?", org_id)}
            for k in current - set(wanted):
                t.execute("DELETE FROM governance.organization_capabilities WHERE organization_id = ? AND capability_key = ?", org_id, k)
                t.execute("DELETE rc FROM governance.role_capabilities rc JOIN iam.roles r ON r.id = rc.role_id "
                          "WHERE r.organization_id = ? AND rc.capability_key = ?", org_id, k)
            for k in set(wanted) - current:
                t.execute("INSERT INTO governance.organization_capabilities (organization_id, capability_key, granted_by) VALUES (?, ?, ?)", org_id, k, p.user_id)
            t.execute("UPDATE governance.capability_requests SET status = 'approved', decided_by = ?, decided_at = SYSUTCDATETIME() "
                      "WHERE organization_id = ? AND status = 'pending' AND capability_key IN (SELECT capability_key FROM governance.organization_capabilities WHERE organization_id = ?)",
                      p.user_id, org_id, org_id)
            audit.record(t, "platform.capability.grants", actor=p.user_id, org_id=org_id, target_type="organization", target_id=org_id,
                         detail={"added": sorted(set(wanted) - current), "removed": sorted(current - set(wanted))})

    def decide_request(self, p: Principal, request_id: str, approve: bool) -> None:
        p.require("platform.capabilities.manage")
        with self.db.tx() as t:
            r = t.one("SELECT organization_id, capability_key FROM governance.capability_requests WHERE id = ? AND status = 'pending'", request_id)
            if r is None:
                raise OwnerError("Request not found or already decided.")
            if approve and not t.scalar("SELECT 1 FROM governance.organization_capabilities WHERE organization_id = ? AND capability_key = ?",
                                        r["organization_id"], r["capability_key"]):
                t.execute("INSERT INTO governance.organization_capabilities (organization_id, capability_key, granted_by) VALUES (?, ?, ?)",
                          r["organization_id"], r["capability_key"], p.user_id)
            t.execute("UPDATE governance.capability_requests SET status = ?, decided_by = ?, decided_at = SYSUTCDATETIME() WHERE id = ?",
                      "approved" if approve else "rejected", p.user_id, request_id)
            audit.record(t, "platform.capability.request", actor=p.user_id, org_id=str(r["organization_id"]), target_type="capability",
                         target_id=r["capability_key"], detail={"approved": approve})

    def audit_log(self, p: Principal, org_id: str = "", limit: int = 200) -> List[Dict[str, Any]]:
        p.require("platform.audit.read")
        with self.db.tx() as t:
            return t.all(
                "SELECT TOP (?) e.id, e.occurred_at, e.action, e.decision, e.target_type, e.target_id, e.ip_address, e.detail_json, "
                "u.email AS actor, o.name AS company FROM audit.events e LEFT JOIN iam.users u ON u.id = e.actor_user_id "
                "LEFT JOIN tenancy.organizations o ON o.id = e.organization_id WHERE (? = '' OR e.organization_id = TRY_CAST(? AS UNIQUEIDENTIFIER)) "
                "ORDER BY e.id DESC",
                max(1, min(limit, 1000)), org_id, org_id,
            )

    def superadmins(self, p: Principal) -> List[Dict[str, Any]]:
        """List all platform super admins (platform_owner). Strictly blocked for company admins."""
        if not p.is_platform:
            raise OwnerError("Only platform super admins can view super admin accounts.")
        p.require("platform.organizations.read")
        with self.db.tx() as t:
            return t.all(
                """
                SELECT u.id, u.email, u.display_name, u.status, u.is_platform_user,
                       u.must_change_password, u.last_login_at, u.created_at,
                       r.role_key, r.name AS role_name
                FROM iam.users u
                LEFT JOIN iam.user_roles ur ON ur.user_id = u.id AND ur.organization_id IS NULL
                LEFT JOIN iam.roles r ON r.id = ur.role_id
                WHERE u.is_platform_user = 1
                ORDER BY u.created_at ASC
                """
            )

    def create_superadmin(self, p: Principal, *, email: str, display_name: str, password: str) -> Dict[str, Any]:
        """Create another platform super admin (is_platform_user=1, organization_id=NULL)."""
        if not p.is_platform:
            raise OwnerError("Only platform super admins can create super admin accounts.")
        p.require("platform.organizations.manage")
        from Webserver.Platform.security import PasswordHasher, password_problem

        clean_email = (email or "").strip().lower()
        clean_name = (display_name or "").strip()[:120] or "Super Admin"
        if not re.match(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[a-z]{2,24}$", clean_email):
            raise OwnerError("Invalid email address.")
        prob = password_problem(password, clean_email, clean_name)
        if prob:
            raise OwnerError(prob)
        with self.db.tx() as t:
            if t.scalar("SELECT 1 FROM iam.users WHERE email = ?", clean_email):
                raise OwnerError("An account with this email already exists.")
            role = t.one("SELECT id FROM iam.roles WHERE role_key = 'platform_owner' AND organization_id IS NULL")
            if role is None:
                raise OwnerError("platform_owner role is missing in iam.roles.")
            uid = t.scalar(
                "INSERT INTO iam.users (email, display_name, password_hash, is_platform_user, must_change_password) "
                "OUTPUT INSERTED.id VALUES (?, ?, ?, 1, 0)",
                clean_email,
                clean_name,
                PasswordHasher.hash_password(password),
            )
            t.execute("INSERT INTO iam.user_roles (user_id, role_id) VALUES (?, ?)", uid, role["id"])
            audit.record(t, "platform.superadmin.created", actor=p.user_id, target_type="user", target_id=str(uid), detail={"email": clean_email})
            return {"id": str(uid), "email": clean_email, "display_name": clean_name, "role_key": "platform_owner"}
