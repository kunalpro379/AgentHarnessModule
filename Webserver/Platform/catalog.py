"""Products, plans and the pricing engine.

All amounts are integer paise. A quote is computed only on the server, from the database,
and the accepted quote is stored on the subscription.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Optional

from Webserver.Platform import audit
from Webserver.Platform.db import PlatformDB, Tx
from Webserver.Platform.rbac import Principal

_KEY = re.compile(r"^[a-z][a-z0-9_]{1,39}$")


class CatalogError(ValueError):
    pass


def tax_bps() -> int:
    """Tax rate in basis points (default 1800 = 18% GST). Set FINKOSH_TAX_BPS to change."""
    try:
        v = int(os.environ.get("FINKOSH_TAX_BPS", "1800"))
    except ValueError:
        v = 1800
    return max(0, min(v, 5000))


def _plan_row(t: Tx, plan_id: str) -> Dict[str, Any]:
    p = t.one(
        "SELECT pl.*, pr.product_key, pr.name AS product_name, pr.status AS product_status "
        "FROM catalog.plans pl JOIN catalog.products pr ON pr.id = pl.product_id WHERE pl.id = ?",
        plan_id,
    )
    if p is None:
        raise CatalogError("Plan not found.")
    return p


def seat_price(t: Tx, plan: Dict[str, Any], seats: int) -> int:
    tier = t.one(
        "SELECT TOP 1 seat_price_paise FROM catalog.plan_seat_tiers WHERE plan_id = ? AND min_seats <= ? ORDER BY min_seats DESC",
        plan["id"], seats,
    )
    return int(tier["seat_price_paise"]) if tier else int(plan["seat_price_paise"])


def quote(t: Tx, plan_id: str, seats: int, billing_mode: str, *, require_active: bool = True) -> Dict[str, Any]:
    plan = _plan_row(t, plan_id)
    if require_active and (plan["status"] != "active" or plan["product_status"] != "active"):
        raise CatalogError("This plan is not available.")
    seats = int(seats)
    if seats < int(plan["min_seats"]) or (plan["max_seats"] is not None and seats > int(plan["max_seats"])):
        hi = f" to {plan['max_seats']}" if plan["max_seats"] is not None else " or more"
        raise CatalogError(f"This plan is for {plan['min_seats']}{hi} users.")
    if billing_mode not in ("self_managed", "owner_managed"):
        raise CatalogError("Choose who manages AI spend.")
    if billing_mode == "self_managed" and not plan["allow_self_managed"]:
        raise CatalogError("This plan's AI spend is managed by FinKosh.")
    if billing_mode == "owner_managed" and not plan["allow_owner_managed"]:
        raise CatalogError("This plan's AI spend is managed by your company.")
    per_seat = seat_price(t, plan, seats)
    lines = []
    if int(plan["base_price_paise"]):
        lines.append({"label": f"{plan['product_name']} {plan['name']} platform fee", "quantity": 1,
                      "unit_paise": int(plan["base_price_paise"]), "amount_paise": int(plan["base_price_paise"])})
    lines.append({"label": f"{plan['name']} users", "quantity": seats, "unit_paise": per_seat, "amount_paise": per_seat * seats})
    subtotal = sum(line["amount_paise"] for line in lines)
    tax = subtotal * tax_bps() // 10000
    return {
        "plan_id": str(plan["id"]),
        "plan_name": plan["name"],
        "product_id": str(plan["product_id"]),
        "product_key": plan["product_key"],
        "product_name": plan["product_name"],
        "seats": seats,
        "billing_mode": billing_mode,
        "currency": plan["currency"],
        "seat_price_paise": per_seat,
        "list_seat_price_paise": int(plan["seat_price_paise"]),
        "lines": lines,
        "subtotal_paise": subtotal,
        "tax_bps": tax_bps(),
        "tax_paise": tax,
        "total_paise": subtotal + tax,
        "credits_per_month": seats * int(plan["included_credits_per_seat"]),
        "interval": "month",
    }


class CatalogService:
    def __init__(self, db: PlatformDB) -> None:
        self.db = db

    # ------------------------------------------------------------------ public
    def public_catalog(self) -> Dict[str, Any]:
        with self.db.tx() as t:
            return self._catalog(t, public=True)

    def _catalog(self, t: Tx, *, public: bool) -> Dict[str, Any]:
        cond = "WHERE status = 'active'" if public else ""
        products = t.all(f"SELECT id, product_key, name, tagline, description, status, sort_order FROM catalog.products {cond} ORDER BY sort_order, name")
        features = t.all("SELECT feature_key, name, description, audience, category FROM catalog.features ORDER BY sort_order")
        pf = t.all("SELECT product_id, feature_key FROM catalog.product_features")
        plans = t.all(f"SELECT * FROM catalog.plans {cond} ORDER BY sort_order, seat_price_paise")
        plan_ids = [str(p["id"]) for p in plans]
        tiers: List[Dict[str, Any]] = []
        plan_feats: List[Dict[str, Any]] = []
        if plan_ids:
            marks = ",".join("?" for _ in plan_ids)
            tiers = t.all(f"SELECT plan_id, min_seats, seat_price_paise FROM catalog.plan_seat_tiers WHERE plan_id IN ({marks}) ORDER BY min_seats", *plan_ids)
            plan_feats = t.all(f"SELECT plan_id, feature_key FROM catalog.plan_features WHERE plan_id IN ({marks})", *plan_ids)
        packs = t.all(f"SELECT id, pack_key, name, credits, price_paise, currency, status FROM catalog.credit_packs {cond} ORDER BY price_paise")
        out = []
        for pr in products:
            pid = str(pr["id"])
            out.append({
                **{k: (str(v) if k == "id" else v) for k, v in pr.items()},
                "features": [x["feature_key"] for x in pf if str(x["product_id"]) == pid],
                "plans": [
                    {
                        **{k: (str(v) if k in ("id", "product_id") else v)
                           for k, v in pl.items() if k not in ("created_at", "updated_at")},
                        "tiers": [{"min_seats": x["min_seats"], "seat_price_paise": x["seat_price_paise"]} for x in tiers if str(x["plan_id"]) == str(pl["id"])],
                        "features": [x["feature_key"] for x in plan_feats if str(x["plan_id"]) == str(pl["id"])],
                    }
                    for pl in plans if str(pl["product_id"]) == pid
                ],
            })
        return {"products": out, "features": features, "credit_packs": [{**p, "id": str(p["id"])} for p in packs], "tax_bps": tax_bps()}

    def quote(self, plan_id: str, seats: int, billing_mode: str) -> Dict[str, Any]:
        with self.db.tx() as t:
            return quote(t, plan_id, seats, billing_mode)

    # ------------------------------------------------------------------- owner
    def owner_catalog(self, p: Principal) -> Dict[str, Any]:
        p.require("platform.catalog.manage")
        with self.db.tx() as t:
            return self._catalog(t, public=False)

    def update_product(self, p: Principal, product_id: str, fields: Dict[str, Any]) -> None:
        p.require("platform.catalog.manage")
        allowed = {k: v for k, v in fields.items() if k in ("name", "tagline", "description", "status", "sort_order") and v is not None}
        if "status" in allowed and allowed["status"] not in ("draft", "active", "retired"):
            raise CatalogError("Unknown status.")
        if not allowed:
            return
        with self.db.tx() as t:
            sets = ", ".join(f"{k} = ?" for k in allowed)
            if t.execute(f"UPDATE catalog.products SET {sets}, updated_at = SYSUTCDATETIME() WHERE id = ?", *allowed.values(), product_id) == 0:
                raise CatalogError("Product not found.")
            audit.record(t, "catalog.product.update", actor=p.user_id, target_type="product", target_id=product_id, detail=allowed)

    def save_plan(self, p: Principal, data: Dict[str, Any], plan_id: Optional[str] = None) -> str:
        """Create (plan_id None) or update a plan, with its features and seat tiers."""
        p.require("platform.catalog.manage")
        key = str(data.get("plan_key") or "").strip().lower()
        if not plan_id and not _KEY.match(key):
            raise CatalogError("Plan key: lowercase letters, digits and underscores, starting with a letter.")
        vals = {
            "name": str(data.get("name") or "").strip()[:80],
            "description": (str(data.get("description") or "").strip()[:500] or None),
            "status": str(data.get("status") or "draft"),
            "base_price_paise": int(data.get("base_price_paise") or 0),
            "seat_price_paise": int(data.get("seat_price_paise") or 0),
            "min_seats": int(data.get("min_seats") or 1),
            "max_seats": (int(data["max_seats"]) if data.get("max_seats") not in (None, "", 0) else None),
            "included_credits_per_seat": int(data.get("included_credits_per_seat") or 0),
            "allow_self_managed": 1 if data.get("allow_self_managed", True) else 0,
            "allow_owner_managed": 1 if data.get("allow_owner_managed", True) else 0,
            "is_featured": 1 if data.get("is_featured") else 0,
            "sort_order": int(data.get("sort_order") or 100),
        }
        if not vals["name"]:
            raise CatalogError("Give the plan a name.")
        if vals["status"] not in ("draft", "active", "retired"):
            raise CatalogError("Unknown status.")
        tiers = sorted({int(x["min_seats"]): int(x["seat_price_paise"]) for x in (data.get("tiers") or [])}.items())
        if any(m < 1 or price < 0 for m, price in tiers):
            raise CatalogError("Seat tiers need a minimum of 1 user and a non-negative price.")
        features = [str(f) for f in (data.get("features") or [])]
        with self.db.tx() as t:
            if plan_id:
                product_id = t.scalar("SELECT product_id FROM catalog.plans WHERE id = ?", plan_id)
                if product_id is None:
                    raise CatalogError("Plan not found.")
                sets = ", ".join(f"{k} = ?" for k in vals)
                t.execute(f"UPDATE catalog.plans SET {sets}, updated_at = SYSUTCDATETIME() WHERE id = ?", *vals.values(), plan_id)
            else:
                product_id = str(data.get("product_id") or "")
                if not t.scalar("SELECT 1 FROM catalog.products WHERE id = ?", product_id):
                    raise CatalogError("Product not found.")
                cols = ["product_id", "plan_key", *vals.keys()]
                plan_id = str(t.scalar(
                    f"INSERT INTO catalog.plans ({', '.join(cols)}) OUTPUT INSERTED.id VALUES ({', '.join('?' for _ in cols)})",
                    product_id, key, *vals.values(),
                ))
            offered = {r["feature_key"] for r in t.all("SELECT feature_key FROM catalog.product_features WHERE product_id = ?", product_id)}
            bad = [f for f in features if f not in offered]
            if bad:
                raise CatalogError(f"Not offered by this product: {', '.join(bad)}")
            t.execute("DELETE FROM catalog.plan_features WHERE plan_id = ?", plan_id)
            for f in features:
                t.execute("INSERT INTO catalog.plan_features (plan_id, feature_key) VALUES (?, ?)", plan_id, f)
            t.execute("DELETE FROM catalog.plan_seat_tiers WHERE plan_id = ?", plan_id)
            for m, price in tiers:
                t.execute("INSERT INTO catalog.plan_seat_tiers (plan_id, min_seats, seat_price_paise) VALUES (?, ?, ?)", plan_id, m, price)
            audit.record(t, "catalog.plan.save", actor=p.user_id, target_type="plan", target_id=plan_id,
                         detail={**vals, "features": features, "tiers": tiers})
        return plan_id

    def save_pack(self, p: Principal, data: Dict[str, Any], pack_id: Optional[str] = None) -> str:
        p.require("platform.catalog.manage")
        name = str(data.get("name") or "").strip()[:80]
        credits, price = int(data.get("credits") or 0), int(data.get("price_paise") or 0)
        status = str(data.get("status") or "active")
        if not name or credits <= 0 or price < 0 or status not in ("active", "retired"):
            raise CatalogError("A credit pack needs a name, credits above zero and a price.")
        with self.db.tx() as t:
            if pack_id:
                if t.execute("UPDATE catalog.credit_packs SET name = ?, credits = ?, price_paise = ?, status = ? WHERE id = ?",
                             name, credits, price, status, pack_id) == 0:
                    raise CatalogError("Credit pack not found.")
            else:
                key = str(data.get("pack_key") or "").strip().lower()
                if not _KEY.match(key):
                    raise CatalogError("Pack key: lowercase letters, digits and underscores.")
                pack_id = str(t.scalar(
                    "INSERT INTO catalog.credit_packs (pack_key, name, credits, price_paise, status) OUTPUT INSERTED.id VALUES (?, ?, ?, ?, ?)",
                    key, name, credits, price, status,
                ))
            audit.record(t, "catalog.pack.save", actor=p.user_id, target_type="credit_pack", target_id=pack_id,
                         detail={"name": name, "credits": credits, "price_paise": price, "status": status})
        return pack_id


def snapshot(q: Dict[str, Any]) -> str:
    return json.dumps(q, ensure_ascii=False, default=str)
