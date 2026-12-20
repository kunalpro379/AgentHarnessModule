"""Purchases, seats, invoices, credits and metered usage.

Credit flow: plan credits and purchased packs land in the company wallet; a company admin
allocates them to users; usage is charged against the user's allocation. Every movement is a
row in billing.credit_ledger, written in the same transaction as the balance change.

Who manages AI spend (chosen at purchase, stored on the company):
  self_managed   the company admin buys credit packs.
  owner_managed  only the product owner adds credits (and bills the company for them).
"""
from __future__ import annotations

import calendar
import re
import secrets
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from Webserver.Platform import audit
from Webserver.Platform.catalog import CatalogError, quote, snapshot, tax_bps
from Webserver.Platform.db import PlatformDB, Tx
from Webserver.Platform.payments import PaymentProvider, default_provider
from Webserver.Platform.rbac import AccessDenied, Principal
from Webserver.Platform.security import PasswordHasher, password_problem

_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,24}$")
# Capabilities a new company gets without asking: read-only harness tools.
DEFAULT_RISK = "read"


class BillingError(ValueError):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def add_month(d: datetime) -> datetime:
    y, m = (d.year + 1, 1) if d.month == 12 else (d.year, d.month + 1)
    return d.replace(year=y, month=m, day=min(d.day, calendar.monthrange(y, m)[1]))


def slugify(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60] or "company"
    return f"{base}-{secrets.token_hex(3)}"


def ledger(t: Tx, org_id: str, delta: int, reason: str, *, user_id: Optional[str] = None, actor: Optional[str] = None,
           reference: Optional[str] = None, note: Optional[str] = None) -> int:
    """Move credits in or out of the company wallet and record it. Returns the new balance."""
    if t.scalar("SELECT 1 FROM billing.credit_wallets WITH (UPDLOCK, HOLDLOCK) WHERE organization_id = ?", org_id) is None:
        t.execute("INSERT INTO billing.credit_wallets (organization_id, balance) VALUES (?, 0)", org_id)
    if delta < 0 and t.execute(
        "UPDATE billing.credit_wallets SET balance = balance + ?, updated_at = SYSUTCDATETIME() WHERE organization_id = ? AND balance + ? >= 0",
        delta, org_id, delta,
    ) == 0:
        raise BillingError("Not enough unallocated credits in the company wallet.")
    if delta >= 0:
        t.execute("UPDATE billing.credit_wallets SET balance = balance + ?, updated_at = SYSUTCDATETIME() WHERE organization_id = ?", delta, org_id)
    after = int(t.scalar("SELECT balance FROM billing.credit_wallets WHERE organization_id = ?", org_id))
    t.execute(
        "INSERT INTO billing.credit_ledger (organization_id, user_id, delta, wallet_after, reason, reference_id, actor_user_id, note) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        org_id, user_id, delta, after, reason, reference, actor, (note or "")[:300] or None,
    )
    return after


class BillingService:
    def __init__(self, db: PlatformDB, provider: Optional[PaymentProvider] = None) -> None:
        self.db = db
        self.provider = provider or default_provider()

    # ---------------------------------------------------------------- invoices
    def _invoice(self, t: Tx, *, org_id: str, kind: str, lines: List[Dict[str, Any]], currency: str,
                 email: str, subscription_id: Optional[str] = None, charge: bool = True) -> Dict[str, Any]:
        subtotal = sum(int(x["amount_paise"]) for x in lines)
        tax = subtotal * tax_bps() // 10000
        number = f"FK-{_now():%Y%m}-{secrets.token_hex(4).upper()}"
        import json

        inv_id = str(t.scalar(
            "INSERT INTO billing.invoices (invoice_number, organization_id, subscription_id, kind, currency, subtotal_paise, tax_paise, total_paise, lines_json) "
            "OUTPUT INSERTED.id VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            number, org_id, subscription_id, kind, currency, subtotal, tax, subtotal + tax, json.dumps(lines, ensure_ascii=False),
        ))
        status = "open"
        if charge:
            res = self.provider.charge(invoice_number=number, amount_paise=subtotal + tax, currency=currency, customer_email=email)
            t.execute(
                "INSERT INTO billing.payments (invoice_id, provider, provider_reference, amount_paise, status) VALUES (?, ?, ?, ?, ?)",
                inv_id, res.provider, res.reference, subtotal + tax, res.status,
            )
            if res.status != "succeeded":
                raise BillingError("Payment was not approved.")
            t.execute("UPDATE billing.invoices SET status = 'paid', paid_at = SYSUTCDATETIME() WHERE id = ?", inv_id)
            status = "paid"
        return {"id": inv_id, "invoice_number": number, "total_paise": subtotal + tax, "status": status}

    def _subscribe(self, t: Tx, *, org_id: str, q: Dict[str, Any], actor: str, email: str) -> Tuple[str, Dict[str, Any]]:
        if t.scalar("SELECT 1 FROM billing.subscriptions WHERE organization_id = ? AND product_id = ? AND status <> 'cancelled'",
                    org_id, q["product_id"]):
            raise BillingError(f"Your company already subscribes to {q['product_name']}. Change seats instead.")
        start = _now()
        sub_id = str(t.scalar(
            "INSERT INTO billing.subscriptions (organization_id, product_id, plan_id, seats, billing_mode, monthly_amount_paise, currency, "
            "price_snapshot_json, current_period_start, current_period_end, created_by) OUTPUT INSERTED.id VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            org_id, q["product_id"], q["plan_id"], q["seats"], q["billing_mode"], q["subtotal_paise"], q["currency"],
            snapshot(q), start, add_month(start), actor,
        ))
        inv = self._invoice(t, org_id=org_id, kind="subscription", lines=q["lines"], currency=q["currency"], email=email, subscription_id=sub_id)
        if q["credits_per_month"]:
            ledger(t, org_id, int(q["credits_per_month"]), "plan_grant", actor=actor, reference=inv["invoice_number"],
                   note=f"{q['product_name']} {q['plan_name']}: {q['seats']} users")
        for cap in t.all("SELECT capability_key FROM governance.capabilities WHERE risk = ? AND status = 'active'", DEFAULT_RISK):
            if not t.scalar("SELECT 1 FROM governance.organization_capabilities WHERE organization_id = ? AND capability_key = ?", org_id, cap["capability_key"]):
                t.execute("INSERT INTO governance.organization_capabilities (organization_id, capability_key, granted_by) VALUES (?, ?, NULL)",
                          org_id, cap["capability_key"])
        return sub_id, inv

    @staticmethod
    def _create_member_role(t: Tx, org_id: str) -> None:
        """Each company gets its own editable copy of the member role."""
        rid = str(t.scalar(
            "INSERT INTO iam.roles (organization_id, role_key, name, description, scope, is_system) OUTPUT INSERTED.id "
            "SELECT ?, role_key, name, description, 'organization', 0 FROM iam.roles WHERE role_key = 'member' AND organization_id IS NULL",
            org_id,
        ))
        t.execute(
            "INSERT INTO iam.role_permissions (role_id, permission_key) SELECT ?, rp.permission_key FROM iam.role_permissions rp "
            "JOIN iam.roles r ON r.id = rp.role_id WHERE r.role_key = 'member' AND r.organization_id IS NULL",
            rid,
        )

    # --------------------------------------------------------- company admin
    @staticmethod
    def _require_verified(p: Principal) -> None:
        if p.org_status != "active":
            raise AccessDenied("Your company application is still being reviewed. You can buy plans once it's approved.")

    def subscribe(self, p: Principal, plan_id: str, seats: int) -> Dict[str, Any]:
        self._require_verified(p)
        p.require("org.billing.manage")
        org_id = p.require_org()
        with self.db.tx() as t:
            q = quote(t, plan_id, seats, str(p.billing_mode))
            sub_id, inv = self._subscribe(t, org_id=org_id, q=q, actor=p.user_id, email=p.email)
            t.execute("INSERT INTO billing.seat_assignments (subscription_id, user_id, assigned_by) VALUES (?, ?, ?)", sub_id, p.user_id, p.user_id)
            audit.record(t, "billing.subscribe", actor=p.user_id, org_id=org_id, target_type="subscription", target_id=sub_id,
                         detail={"plan": q["plan_name"], "seats": q["seats"], "total_paise": q["total_paise"]})
        return {"subscription_id": sub_id, "invoice": inv, "quote": q}

    def _own_subscription(self, t: Tx, p: Principal, sub_id: str) -> Dict[str, Any]:
        s = t.one("SELECT * FROM billing.subscriptions WITH (UPDLOCK) WHERE id = ? AND organization_id = ? AND status <> 'cancelled'",
                  sub_id, p.require_org())
        if s is None:
            raise BillingError("Subscription not found.")
        return s

    def change_seats(self, p: Principal, sub_id: str, seats: int) -> Dict[str, Any]:
        """More seats are charged pro rata for the rest of the period; fewer take effect now, without refund."""
        p.require("org.billing.manage")
        with self.db.tx() as t:
            s = self._own_subscription(t, p, sub_id)
            used = int(t.scalar("SELECT COUNT(*) FROM billing.seat_assignments WHERE subscription_id = ?", sub_id))
            if seats < used:
                raise BillingError(f"{used} users hold a seat. Unassign some before reducing to {seats}.")
            q = quote(t, str(s["plan_id"]), seats, str(s["billing_mode"]), require_active=False)
            old_amount, old_seats = int(s["monthly_amount_paise"]), int(s["seats"])
            inv = None
            if seats > old_seats:
                now = _now()
                period = (s["current_period_end"] - s["current_period_start"]).total_seconds()
                left = max(0.0, (s["current_period_end"] - now).total_seconds())
                prorated = max(0, (q["subtotal_paise"] - old_amount)) * left / period if period else 0
                lines = [{"label": f"{seats - old_seats} additional users (pro rata to {s['current_period_end']:%d %b %Y})",
                          "quantity": seats - old_seats, "unit_paise": q["seat_price_paise"], "amount_paise": int(round(prorated))}]
                inv = self._invoice(t, org_id=p.org_id, kind="seats", lines=lines, currency=q["currency"], email=p.email, subscription_id=sub_id)
                plan_credits = int(t.scalar("SELECT included_credits_per_seat FROM catalog.plans WHERE id = ?", s["plan_id"]))
                if plan_credits:
                    ledger(t, p.org_id, plan_credits * (seats - old_seats), "plan_grant", actor=p.user_id, reference=inv["invoice_number"],
                           note=f"{seats - old_seats} additional users")
            t.execute("UPDATE billing.subscriptions SET seats = ?, monthly_amount_paise = ?, price_snapshot_json = ? WHERE id = ?",
                      seats, q["subtotal_paise"], snapshot(q), sub_id)
            audit.record(t, "billing.seats.change", actor=p.user_id, org_id=p.org_id, target_type="subscription", target_id=sub_id,
                         detail={"from": old_seats, "to": seats})
        return {"seats": seats, "monthly_paise": q["subtotal_paise"], "invoice": inv}

    def assign_seat(self, p: Principal, sub_id: str, user_id: str, assigned: bool) -> None:
        p.require("org.users.manage")
        with self.db.tx() as t:
            s = self._own_subscription(t, p, sub_id)
            if not t.scalar("SELECT 1 FROM tenancy.memberships WHERE user_id = ? AND organization_id = ?", user_id, p.org_id):
                raise BillingError("User not found in your company.")
            held = t.scalar("SELECT 1 FROM billing.seat_assignments WHERE subscription_id = ? AND user_id = ?", sub_id, user_id)
            if assigned and not held:
                if int(t.scalar("SELECT COUNT(*) FROM billing.seat_assignments WHERE subscription_id = ?", sub_id)) >= int(s["seats"]):
                    raise BillingError("All seats are in use. Add seats first.")
                t.execute("INSERT INTO billing.seat_assignments (subscription_id, user_id, assigned_by) VALUES (?, ?, ?)", sub_id, user_id, p.user_id)
            elif not assigned and held:
                t.execute("DELETE FROM billing.seat_assignments WHERE subscription_id = ? AND user_id = ?", sub_id, user_id)
            audit.record(t, "billing.seat.assign" if assigned else "billing.seat.unassign", actor=p.user_id, org_id=p.org_id,
                         target_type="user", target_id=user_id, detail={"subscription_id": sub_id})

    def buy_pack(self, p: Principal, pack_id: str) -> Dict[str, Any]:
        self._require_verified(p)
        p.require("org.billing.manage")
        if p.billing_mode != "self_managed":
            raise AccessDenied("FinKosh manages AI spend for your company. Ask your account manager for credits.")
        with self.db.tx() as t:
            pack = t.one("SELECT * FROM catalog.credit_packs WHERE id = ? AND status = 'active'", pack_id)
            if pack is None:
                raise CatalogError("Credit pack not found.")
            lines = [{"label": f"{pack['name']} ({pack['credits']:,} credits)", "quantity": 1,
                      "unit_paise": int(pack["price_paise"]), "amount_paise": int(pack["price_paise"])}]
            inv = self._invoice(t, org_id=p.org_id, kind="credits", lines=lines, currency=pack["currency"], email=p.email)
            balance = ledger(t, p.org_id, int(pack["credits"]), "purchase", actor=p.user_id, reference=inv["invoice_number"], note=pack["name"])
            audit.record(t, "billing.credits.purchase", actor=p.user_id, org_id=p.org_id, target_type="credit_pack", target_id=pack_id,
                         detail={"credits": int(pack["credits"])})
        return {"invoice": inv, "wallet_balance": balance}

    def allocate(self, p: Principal, user_id: str, credits: int, note: str = "") -> Dict[str, Any]:
        """Positive: give a user credits from the wallet. Negative: take unspent credits back."""
        p.require("org.credits.allocate")
        if credits == 0:
            raise BillingError("Enter a number of credits.")
        with self.db.tx() as t:
            if not t.scalar("SELECT 1 FROM tenancy.memberships WHERE user_id = ? AND organization_id = ?", user_id, p.org_id):
                raise BillingError("User not found in your company.")
            if t.scalar("SELECT 1 FROM billing.credit_allocations WITH (UPDLOCK) WHERE organization_id = ? AND user_id = ?", p.org_id, user_id) is None:
                t.execute("INSERT INTO billing.credit_allocations (organization_id, user_id) VALUES (?, ?)", p.org_id, user_id)
            if credits > 0:
                balance = ledger(t, p.org_id, -credits, "allocate", user_id=user_id, actor=p.user_id, note=note)
                t.execute("UPDATE billing.credit_allocations SET allocated = allocated + ?, updated_at = SYSUTCDATETIME() "
                          "WHERE organization_id = ? AND user_id = ?", credits, p.org_id, user_id)
            else:
                take = -credits
                if t.execute("UPDATE billing.credit_allocations SET allocated = allocated - ?, updated_at = SYSUTCDATETIME() "
                             "WHERE organization_id = ? AND user_id = ? AND allocated - consumed >= ?", take, p.org_id, user_id, take) == 0:
                    raise BillingError("That user doesn't have that many unspent credits.")
                balance = ledger(t, p.org_id, take, "reclaim", user_id=user_id, actor=p.user_id, note=note)
            audit.record(t, "billing.credits.allocate", actor=p.user_id, org_id=p.org_id, target_type="user", target_id=user_id,
                         detail={"credits": credits})
            row = t.one("SELECT allocated, consumed FROM billing.credit_allocations WHERE organization_id = ? AND user_id = ?", p.org_id, user_id)
        return {"wallet_balance": balance, "allocated": int(row["allocated"]), "consumed": int(row["consumed"])}

    # ------------------------------------------------------------------- owner
    def owner_grant(self, p: Principal, org_id: str, credits: int, amount_paise: int, note: str) -> Dict[str, Any]:
        """Product owner adds credits. With an amount, an open invoice is raised for the company."""
        p.require("platform.credits.grant")
        if credits <= 0:
            raise BillingError("Enter credits above zero.")
        with self.db.tx() as t:
            org = t.one("SELECT id, contact_email FROM tenancy.organizations WHERE id = ?", org_id)
            if org is None:
                raise BillingError("Company not found.")
            inv = None
            if amount_paise > 0:
                inv = self._invoice(t, org_id=org_id, kind="credits", currency="INR", email=org["contact_email"], charge=False,
                                    lines=[{"label": f"{credits:,} credits" + (f" ({note})" if note else ""), "quantity": 1,
                                            "unit_paise": amount_paise, "amount_paise": amount_paise}])
            balance = ledger(t, org_id, credits, "owner_grant", actor=p.user_id, reference=inv["invoice_number"] if inv else None, note=note)
            audit.record(t, "platform.credits.grant", actor=p.user_id, org_id=org_id, target_type="organization", target_id=org_id,
                         detail={"credits": credits, "amount_paise": amount_paise})
        return {"wallet_balance": balance, "invoice": inv}

    def owner_set_access(self, p: Principal, org_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
        """Product owner gives, changes or removes a company's access to one product."""
        p.require("platform.access.manage")
        product_id = str(data.get("product_id") or "")
        status = str(data.get("status") or "active")
        if status not in ("active", "cancelled"):
            raise BillingError("Unknown status.")
        with self.db.tx() as t:
            org = t.one("SELECT id, status, billing_mode, contact_email FROM tenancy.organizations WHERE id = ?", org_id)
            if org is None:
                raise BillingError("Company not found.")
            if org["status"] != "active":
                raise BillingError("Approve the company before giving it product access.")
            sub = t.one("SELECT * FROM billing.subscriptions WITH (UPDLOCK) WHERE organization_id = ? AND product_id = ? AND status <> 'cancelled'",
                        org_id, product_id)
            if status == "cancelled":
                if sub is None:
                    raise BillingError("This company has no access to that product.")
                t.execute("UPDATE billing.subscriptions SET status = 'cancelled', cancelled_at = SYSUTCDATETIME() WHERE id = ?", sub["id"])
                t.execute("DELETE FROM billing.seat_assignments WHERE subscription_id = ?", sub["id"])
                audit.record(t, "platform.access.remove", actor=p.user_id, org_id=org_id, target_type="subscription", target_id=str(sub["id"]))
                return {"subscription_id": str(sub["id"]), "status": "cancelled"}
            q = quote(t, str(data.get("plan_id") or ""), int(data.get("seats") or 0), str(org["billing_mode"]), require_active=False)
            if q["product_id"].lower() != product_id.lower():
                raise BillingError("That plan belongs to a different product.")
            if sub is None:
                start = _now()
                sub_id = str(t.scalar(
                    "INSERT INTO billing.subscriptions (organization_id, product_id, plan_id, seats, billing_mode, monthly_amount_paise, currency, "
                    "price_snapshot_json, current_period_start, current_period_end, created_by) OUTPUT INSERTED.id VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    org_id, q["product_id"], q["plan_id"], q["seats"], q["billing_mode"], q["subtotal_paise"], q["currency"], snapshot(q),
                    start, add_month(start), p.user_id,
                ))
                if q["credits_per_month"]:
                    ledger(t, org_id, int(q["credits_per_month"]), "owner_grant", actor=p.user_id, note=f"{q['product_name']} access granted")
                for cap in t.all("SELECT capability_key FROM governance.capabilities WHERE risk = ? AND status = 'active'", DEFAULT_RISK):
                    if not t.scalar("SELECT 1 FROM governance.organization_capabilities WHERE organization_id = ? AND capability_key = ?",
                                    org_id, cap["capability_key"]):
                        t.execute("INSERT INTO governance.organization_capabilities (organization_id, capability_key, granted_by) VALUES (?, ?, ?)",
                                  org_id, cap["capability_key"], p.user_id)
                admin = t.scalar("SELECT TOP 1 ur.user_id FROM iam.user_roles ur JOIN iam.roles r ON r.id = ur.role_id "
                                 "WHERE ur.organization_id = ? AND r.role_key = 'company_admin'", org_id)
                if admin:
                    t.execute("INSERT INTO billing.seat_assignments (subscription_id, user_id, assigned_by) VALUES (?, ?, ?)", sub_id, admin, p.user_id)
            else:
                sub_id = str(sub["id"])
                used = int(t.scalar("SELECT COUNT(*) FROM billing.seat_assignments WHERE subscription_id = ?", sub_id))
                if q["seats"] < used:
                    raise BillingError(f"{used} users hold a seat. The company admin must free seats first.")
                t.execute("UPDATE billing.subscriptions SET plan_id = ?, seats = ?, monthly_amount_paise = ?, price_snapshot_json = ?, status = 'active' "
                          "WHERE id = ?", q["plan_id"], q["seats"], q["subtotal_paise"], snapshot(q), sub_id)
            audit.record(t, "platform.access.set", actor=p.user_id, org_id=org_id, target_type="subscription", target_id=sub_id,
                         detail={"plan": q["plan_name"], "seats": q["seats"]})
        return {"subscription_id": sub_id, "status": "active", "quote": q}

    # ------------------------------------------------------------------- usage
    def record_usage(self, p: Principal, *, product_key: str, event_type: str, credits: int, input_tokens: int = 0,
                     output_tokens: int = 0, cost_paise: int = 0, model: str = "", metadata: Optional[str] = None) -> int:
        """Charge credits against the user's allocation. Returns credits left. Raises when out of credits."""
        org_id = p.require_org()
        with self.db.tx() as t:
            if credits > 0 and t.execute(
                "UPDATE billing.credit_allocations SET consumed = consumed + ?, updated_at = SYSUTCDATETIME() "
                "WHERE organization_id = ? AND user_id = ? AND allocated - consumed >= ?",
                credits, org_id, p.user_id, credits,
            ) == 0:
                raise BillingError("You're out of credits. Ask your company admin for more.")
            t.execute(
                "INSERT INTO billing.usage_events (organization_id, user_id, product_key, event_type, model_name, input_tokens, output_tokens, "
                "credits, cost_paise, metadata_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                org_id, p.user_id, product_key, event_type, model or None, input_tokens, output_tokens, credits, cost_paise, metadata,
            )
            left = t.scalar("SELECT allocated - consumed FROM billing.credit_allocations WHERE organization_id = ? AND user_id = ?", org_id, p.user_id)
        return int(left or 0)
