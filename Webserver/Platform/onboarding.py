"""Company applications: apply, review by the product owner, then purchase."""
from __future__ import annotations

import json
import re
import secrets
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from Webserver.Platform import audit
from Webserver.Platform.billing import BillingService, slugify
from Webserver.Platform.db import PlatformDB, Tx
from Webserver.Platform.rbac import Principal
from Webserver.Platform.security import PasswordHasher, password_problem

_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,24}$")
_PHONE = re.compile(r"^\+?[0-9 ()\-]{7,20}$")
_URL = re.compile(r"^https?://[^\s]{3,290}$")
SIZES = ("1-10", "11-50", "51-200", "201-1000", "1000+")
REVENUE = ("<1cr", "1-10cr", "10-100cr", "100-500cr", "500cr+")
SENSITIVITY = ("public", "internal", "confidential", "regulated")
TIMELINE = ("now", "1_3_months", "3_6_months", "exploring")


class OnboardingError(ValueError):
    pass


def _s(d: Dict[str, Any], key: str, limit: int, required: bool = False, label: str = "") -> Optional[str]:
    v = str(d.get(key) or "").strip()[:limit]
    if required and not v:
        raise OnboardingError(f"Enter {label or key.replace('_', ' ')}.")
    return v or None


def _email(v: Optional[str], label: str) -> str:
    e = (v or "").strip().lower()
    if not _EMAIL.match(e):
        raise OnboardingError(f"Enter a valid {label} email.")
    return e


def _phone(v: Optional[str], label: str, required: bool = False) -> Optional[str]:
    if not v:
        if required:
            raise OnboardingError(f"Enter the {label} phone number.")
        return None
    if not _PHONE.match(v):
        raise OnboardingError(f"The {label} phone number doesn't look valid.")
    return v


def _choice(v: Any, allowed: tuple, label: str) -> str:
    s = str(v or "")
    if s not in allowed:
        raise OnboardingError(f"Choose {label}.")
    return s


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class OnboardingService:
    def __init__(self, db: PlatformDB) -> None:
        self.db = db

    def apply(self, data: Dict[str, Any], *, ip: str) -> Dict[str, Any]:
        company = data.get("company") or {}
        ceo = data.get("ceo") or {}
        admin = data.get("admin") or {}
        survey = data.get("survey") or {}

        name = _s(company, "name", 160, True, "the company name")
        website = _s(company, "website", 300)
        if website and not _URL.match(website):
            raise OnboardingError("The website must start with http:// or https://.")
        org = {
            "name": name,
            "legal_name": _s(company, "legal_name", 200, True, "the registered company name"),
            "registration_number": _s(company, "registration_number", 40),
            "tax_id": _s(company, "tax_id", 20),
            "industry": _s(company, "industry", 80, True, "the industry"),
            "website": website,
            "company_size": _choice(company.get("company_size"), SIZES, "the company size"),
            "annual_revenue_band": _choice(company.get("annual_revenue_band"), REVENUE, "the annual revenue band"),
            "phone": _phone(_s(company, "phone", 20), "company", True),
            "address_line": _s(company, "address_line", 300, True, "the address"),
            "city": _s(company, "city", 80, True, "the city"),
            "state_region": _s(company, "state_region", 80, True, "the state"),
            "postal_code": _s(company, "postal_code", 12, True, "the PIN code"),
            "country_code": (str(company.get("country_code") or "IN").upper()[:2]),
        }
        ceo_row = {
            "full_name": _s(ceo, "full_name", 120, True, "the CEO's name"),
            "designation": _s(ceo, "designation", 80) or "CEO",
            "email": _email(_s(ceo, "email", 254), "CEO"),
            "phone": _phone(_s(ceo, "phone", 20), "CEO"),
            "linkedin_url": _s(ceo, "linkedin_url", 300),
        }
        admin_name = _s(admin, "full_name", 120, True, "your name")
        admin_email = _email(_s(admin, "email", 254), "work")
        password = str(admin.get("password") or "")
        problem = password_problem(password, admin_email, admin_name or "")
        if problem:
            raise OnboardingError(problem)

        products = [str(x) for x in (survey.get("products") or [])][:10]
        features = [str(x) for x in (survey.get("features") or [])][:40]
        if not products:
            raise OnboardingError("Pick at least one product you're interested in.")
        try:
            users = int(survey.get("expected_users") or 0)
        except (TypeError, ValueError):
            users = 0
        if users < 1 or users > 100000:
            raise OnboardingError("Enter how many people will use FinKosh.")
        billing = _choice(survey.get("billing_preference"), ("self_managed", "owner_managed"), "who manages AI spend")
        sv = {
            "products_json": json.dumps(products),
            "features_json": json.dumps(features),
            "expected_users": users,
            "billing_preference": billing,
            "primary_goal": _s(survey, "primary_goal", 500, True, "your main goal"),
            "current_tools": _s(survey, "current_tools", 500),
            "data_sources": _s(survey, "data_sources", 500),
            "data_sensitivity": _choice(survey.get("data_sensitivity"), SENSITIVITY, "how sensitive your data is"),
            "timeline": _choice(survey.get("timeline"), TIMELINE, "when you want to start"),
            "heard_from": _s(survey, "heard_from", 120),
        }

        with self.db.tx() as t:
            if t.scalar("SELECT 1 FROM iam.users WHERE email = ?", admin_email):
                PasswordHasher.burn_time(password)
                raise OnboardingError("An account with this email already exists. Sign in instead.")
            known = {r["product_key"] for r in t.all("SELECT product_key FROM catalog.products WHERE status = 'active'")}
            bad = [p for p in products if p not in known]
            if bad:
                raise OnboardingError("Pick products from the list.")
            known_f = {r["feature_key"] for r in t.all("SELECT feature_key FROM catalog.features")}
            sv["features_json"] = json.dumps([f for f in features if f in known_f])
            number = self._application_number(t)
            org_id = str(t.scalar(
                "INSERT INTO tenancy.organizations (name, slug, status, billing_mode, industry, country_code, tax_id, contact_email, "
                "application_number, legal_name, registration_number, website, company_size, annual_revenue_band, phone, "
                "address_line, city, state_region, postal_code, submitted_at) OUTPUT INSERTED.id "
                "VALUES (?, ?, 'pending_verification', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, SYSUTCDATETIME())",
                org["name"], slugify(org["name"] or "company"), billing, org["industry"], org["country_code"], org["tax_id"], admin_email,
                number, org["legal_name"], org["registration_number"], org["website"], org["company_size"], org["annual_revenue_band"],
                org["phone"], org["address_line"], org["city"], org["state_region"], org["postal_code"],
            ))
            uid = str(t.scalar(
                "INSERT INTO iam.users (email, display_name, password_hash) OUTPUT INSERTED.id VALUES (?, ?, ?)",
                admin_email, admin_name, PasswordHasher.hash_password(password),
            ))
            t.execute("INSERT INTO tenancy.memberships (organization_id, user_id, job_title, created_by) VALUES (?, ?, ?, ?)",
                      org_id, uid, _s(admin, "designation", 80) or "Company admin", uid)
            role = t.scalar("SELECT id FROM iam.roles WHERE role_key = 'company_admin' AND organization_id IS NULL")
            t.execute("INSERT INTO iam.user_roles (user_id, role_id, organization_id, granted_by) VALUES (?, ?, ?, ?)", uid, role, org_id, uid)
            BillingService._create_member_role(t, org_id)
            t.execute(
                "INSERT INTO tenancy.organization_contacts (organization_id, contact_role, full_name, designation, email, phone, linkedin_url) "
                "VALUES (?, 'ceo', ?, ?, ?, ?, ?)",
                org_id, ceo_row["full_name"], ceo_row["designation"], ceo_row["email"], ceo_row["phone"], ceo_row["linkedin_url"],
            )
            t.execute(
                "INSERT INTO tenancy.organization_contacts (organization_id, contact_role, full_name, designation, email, phone) "
                "VALUES (?, 'admin', ?, ?, ?, ?)",
                org_id, admin_name, _s(admin, "designation", 80), admin_email, _phone(_s(admin, "phone", 20), "your"),
            )
            cols = ["organization_id", *sv.keys()]
            t.execute(f"INSERT INTO tenancy.onboarding_surveys ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})", org_id, *sv.values())
            audit.record(t, "onboarding.apply", actor=uid, org_id=org_id, target_type="organization", target_id=org_id, ip=ip,
                         detail={"application_number": number, "products": products, "expected_users": users})
        return {"organization_id": org_id, "application_number": number, "email": admin_email}

    @staticmethod
    def _application_number(t: Tx) -> str:
        for _ in range(8):
            n = f"FKA-{_now():%y%m}-{secrets.token_hex(3).upper()}"
            if not t.scalar("SELECT 1 FROM tenancy.organizations WHERE application_number = ?", n):
                return n
        raise OnboardingError("Couldn't create an application number. Try again.")

    def application(self, t: Tx, org_id: str) -> Dict[str, Any]:
        org = t.one(
            "SELECT id, name, legal_name, registration_number, tax_id, industry, website, company_size, annual_revenue_band, phone, "
            "address_line, city, state_region, postal_code, country_code, status, billing_mode, contact_email, application_number, "
            "submitted_at, verified_at, review_note, created_at FROM tenancy.organizations WHERE id = ?",
            org_id,
        )
        if org is None:
            raise OnboardingError("Company not found.")
        contacts = t.all("SELECT contact_role, full_name, designation, email, phone, linkedin_url FROM tenancy.organization_contacts "
                         "WHERE organization_id = ? ORDER BY contact_role", org_id)
        survey = t.one("SELECT * FROM tenancy.onboarding_surveys WHERE organization_id = ?", org_id)
        if survey:
            survey = {**survey, "products": json.loads(survey.pop("products_json")), "features": json.loads(survey.pop("features_json"))}
            survey.pop("organization_id", None)
        return {"organization": {**org, "id": str(org["id"])}, "contacts": contacts, "survey": survey}

    def my_application(self, p: Principal) -> Dict[str, Any]:
        p.require("org.application.read")
        with self.db.tx() as t:
            return self.application(t, p.require_org())

    def list_applications(self, p: Principal, status: str = "pending_verification") -> List[Dict[str, Any]]:
        p.require("platform.applications.review")
        if status not in ("pending_verification", "rejected", "active", "all"):
            raise OnboardingError("Unknown status.")
        with self.db.tx() as t:
            rows = t.all(
                "SELECT o.id, o.name, o.application_number, o.industry, o.company_size, o.city, o.status, o.submitted_at, o.contact_email, "
                "s.expected_users, s.products_json, s.timeline, c.full_name AS ceo_name "
                "FROM tenancy.organizations o LEFT JOIN tenancy.onboarding_surveys s ON s.organization_id = o.id "
                "LEFT JOIN tenancy.organization_contacts c ON c.organization_id = o.id AND c.contact_role = 'ceo' "
                "WHERE o.application_number IS NOT NULL AND (? = 'all' OR o.status = ?) ORDER BY o.submitted_at DESC",
                status, status,
            )
        return [{**{k: v for k, v in r.items() if k != "products_json"}, "id": str(r["id"]),
                 "products": json.loads(r["products_json"] or "[]")} for r in rows]

    def review(self, p: Principal, org_id: str, approve: bool, note: str) -> None:
        p.require("platform.applications.review")
        note = (note or "").strip()[:500]
        if not approve and not note:
            raise OnboardingError("Say why the application is rejected; the company will see it.")
        with self.db.tx() as t:
            status = t.scalar("SELECT status FROM tenancy.organizations WITH (UPDLOCK) WHERE id = ?", org_id)
            if status is None:
                raise OnboardingError("Company not found.")
            if status not in ("pending_verification", "rejected"):
                raise OnboardingError("This application has already been approved.")
            t.execute(
                "UPDATE tenancy.organizations SET status = ?, verified_at = ?, verified_by = ?, review_note = ?, updated_at = SYSUTCDATETIME() WHERE id = ?",
                "active" if approve else "rejected", _now() if approve else None, p.user_id if approve else None, note or None, org_id,
            )
            audit.record(t, "platform.application.review", actor=p.user_id, org_id=org_id, target_type="organization", target_id=org_id,
                         detail={"approved": approve, "note": note})
