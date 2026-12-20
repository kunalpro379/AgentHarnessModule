"""Who is calling and what they may do, resolved from the database on every request.

Two levels:
  * platform     the product owner (role ``platform_owner``) manages companies and the catalog.
  * organization a company admin (``company_admin``) manages their own company; members get
                 the permissions of their company roles.

Effective tools = capabilities the owner granted the company ∩ capabilities of the user's
roles (a company admin gets every capability granted to the company).
Effective features = features of the plans the company subscribes to; members only get member
features of products they hold a seat in.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, List, Optional, Tuple

from Webserver.Platform.db import Tx


ONBOARDING_STATUSES = ("pending_verification", "rejected")
ONBOARDING_PERMISSIONS = {"org.application.read", "self.sessions.manage"}


class AccessDenied(PermissionError):
    pass


class NotAuthenticated(PermissionError):
    pass


@dataclass(frozen=True)
class Principal:
    user_id: str
    email: str
    name: str
    session_id: str
    is_platform: bool
    must_change_password: bool
    org_id: Optional[str] = None
    org_name: Optional[str] = None
    billing_mode: Optional[str] = None
    org_status: Optional[str] = None
    roles: Tuple[str, ...] = ()
    permissions: FrozenSet[str] = frozenset()
    capabilities: FrozenSet[str] = frozenset()
    features: FrozenSet[str] = frozenset()
    products: Tuple[str, ...] = ()
    extras: Dict[str, Any] = field(default_factory=dict, compare=False)

    @property
    def portal(self) -> str:
        if self.is_platform:
            return "owner"
        return "company" if "company_admin" in self.roles else "workspace"

    def can(self, permission: str) -> bool:
        return permission in self.permissions

    def require(self, *permissions: str) -> None:
        missing = [p for p in permissions if p not in self.permissions]
        if missing:
            raise AccessDenied(f"Missing permission: {', '.join(missing)}")

    def require_org(self) -> str:
        if not self.org_id:
            raise AccessDenied("This action needs a company account.")
        return self.org_id

    def public(self) -> Dict[str, Any]:
        return {
            "id": self.user_id,
            "email": self.email,
            "name": self.name,
            "portal": self.portal,
            "is_platform": self.is_platform,
            "must_change_password": self.must_change_password,
            "organization": {"id": self.org_id, "name": self.org_name, "billing_mode": self.billing_mode, "status": self.org_status} if self.org_id else None,
            "roles": list(self.roles),
            "permissions": sorted(self.permissions),
            "capabilities": sorted(self.capabilities),
            "features": sorted(self.features),
            "products": list(self.products),
        }


def load_principal(t: Tx, *, session_id: str, user_id: str) -> Principal:
    """Validate the session and build the caller's effective access. Raises NotAuthenticated."""
    row = t.one(
        """
        SELECT u.id, u.email, u.display_name, u.status, u.is_platform_user, u.must_change_password,
               u.password_changed_at, s.created_at AS session_created,
               m.organization_id, m.status AS membership_status,
               o.name AS org_name, o.status AS org_status, o.billing_mode
        FROM iam.sessions s
        JOIN iam.users u ON u.id = s.user_id
        LEFT JOIN tenancy.memberships m ON m.user_id = u.id
        LEFT JOIN tenancy.organizations o ON o.id = m.organization_id
        WHERE s.id = ? AND s.user_id = ? AND s.revoked_at IS NULL AND s.expires_at > SYSUTCDATETIME()
        """,
        session_id,
        user_id,
    )
    if row is None:
        raise NotAuthenticated("Session expired or signed out.")
    if row["status"] != "active":
        raise NotAuthenticated("This account is not active.")
    if row["session_created"] < row["password_changed_at"]:
        raise NotAuthenticated("Password changed. Sign in again.")
    is_platform = bool(row["is_platform_user"])
    org_id = str(row["organization_id"]) if row["organization_id"] else None
    if not is_platform:
        if org_id is None or row["membership_status"] != "active":
            raise NotAuthenticated("This account has no active company membership.")
        if row["org_status"] not in ("active",) + ONBOARDING_STATUSES:
            raise NotAuthenticated("This company account is suspended.")

    roles = t.all(
        """
        SELECT r.id, r.role_key, r.is_system FROM iam.user_roles ur JOIN iam.roles r ON r.id = ur.role_id
        WHERE ur.user_id = ?
          AND (
                (r.scope = 'platform' AND ? = 1)
             OR (r.scope = 'organization' AND ur.organization_id = ?
                 AND (r.organization_id IS NULL OR r.organization_id = ur.organization_id))
          )
        """,
        user_id,
        1 if is_platform else 0,
        org_id,
    )
    role_ids = [str(r["id"]) for r in roles]
    role_keys = tuple(sorted(str(r["role_key"]) for r in roles))
    perms: List[str] = []
    caps: List[str] = []
    features: List[str] = []
    products: List[str] = []
    if role_ids:
        marks = ",".join("?" for _ in role_ids)
        perms = [r["permission_key"] for r in t.all(f"SELECT DISTINCT permission_key FROM iam.role_permissions WHERE role_id IN ({marks})", *role_ids)]
    if org_id:
        granted = {r["capability_key"] for r in t.all(
            "SELECT oc.capability_key FROM governance.organization_capabilities oc "
            "JOIN governance.capabilities c ON c.capability_key = oc.capability_key AND c.status = 'active' "
            "WHERE oc.organization_id = ?", org_id)}
        if "company_admin" in role_keys:
            caps = sorted(granted)
        elif role_ids:
            marks = ",".join("?" for _ in role_ids)
            mine = {r["capability_key"] for r in t.all(f"SELECT capability_key FROM governance.role_capabilities WHERE role_id IN ({marks})", *role_ids)}
            caps = sorted(granted & mine)
        admin = "company_admin" in role_keys
        subs = t.all(
            """
            SELECT p.product_key, f.feature_key, f.audience,
                   CASE WHEN sa.user_id IS NULL THEN 0 ELSE 1 END AS has_seat
            FROM billing.subscriptions s
            JOIN catalog.products p ON p.id = s.product_id
            JOIN catalog.plan_features pf ON pf.plan_id = s.plan_id
            JOIN catalog.features f ON f.feature_key = pf.feature_key
            LEFT JOIN billing.seat_assignments sa ON sa.subscription_id = s.id AND sa.user_id = ?
            WHERE s.organization_id = ? AND s.status = 'active'
            """,
            user_id,
            org_id,
        )
        for s in subs:
            if (admin and s["audience"] == "admin") or (s["audience"] == "member" and s["has_seat"]):
                features.append(s["feature_key"])
            if s["has_seat"] or admin:
                products.append(s["product_key"])
    if row["org_status"] in ONBOARDING_STATUSES:
        perms = [x for x in perms if x in ONBOARDING_PERMISSIONS]
        caps, features, products = [], [], []
    return Principal(
        user_id=str(row["id"]),
        email=str(row["email"]),
        name=str(row["display_name"]),
        session_id=session_id,
        is_platform=is_platform,
        must_change_password=bool(row["must_change_password"]),
        org_id=org_id,
        org_name=row["org_name"],
        billing_mode=row["billing_mode"],
        org_status=row["org_status"],
        roles=role_keys,
        permissions=frozenset(perms),
        capabilities=frozenset(caps),
        features=frozenset(features),
        products=tuple(sorted(set(products))),
    )
