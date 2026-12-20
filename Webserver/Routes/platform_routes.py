"""FinKosh platform API: public catalog and checkout, sign-in, owner console, company console.

Security
  * Session: HttpOnly, SameSite=Strict cookie ``fk_platform`` holding a signed token for a
    server-side session row (revocable). Bearer tokens are accepted for API clients.
  * CSRF: cookie-authenticated writes must send ``X-Requested-With: finkosh``.
  * Authorization: every handler resolves the caller from the database and checks a named
    permission; company data is always scoped to the caller's own organization.
"""
from __future__ import annotations

from typing import Any, Callable, List, Optional

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from Webserver.Platform import get_platform
from Webserver.Platform.admin_rbac import AdminRbacError, ensure_default_org
from Webserver.Platform.auth import REMEMBER_TTL_S, AuthError
from Webserver.Platform.billing import BillingError
from Webserver.Platform.catalog import CatalogError
from Webserver.Platform.onboarding import OnboardingError
from Webserver.Platform.organizations import OrgError
from Webserver.Platform.owner import OwnerError
from Webserver.Platform.rbac import AccessDenied, NotAuthenticated, Principal
from Webserver.Middleware.auth_security import CSRF_HEADER, CSRF_VALUE, client_ip, cookie_secure, limiter

COOKIE = "fk_platform"
_UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


def _set_cookie(resp: Response, token: str, ttl: int) -> None:
    resp.set_cookie(COOKIE, token, max_age=ttl, httponly=True, secure=cookie_secure(), samesite="strict", path="/")
    resp.headers["Cache-Control"] = "no-store"


def _token(request: Request) -> tuple[Optional[str], bool]:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip(), False
    return request.cookies.get(COOKIE), True


def _guard(fn: Callable[[], Any]) -> Any:
    try:
        return fn()
    except NotAuthenticated as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except AccessDenied as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (AuthError, BillingError, CatalogError, OrgError, OwnerError, OnboardingError, AdminRbacError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def principal(request: Request) -> Principal:
    tok, from_cookie = _token(request)
    if not tok:
        raise HTTPException(status_code=401, detail="Sign in required.")
    if from_cookie and request.method in _UNSAFE and request.headers.get(CSRF_HEADER, "").lower() != CSRF_VALUE:
        raise HTTPException(status_code=403, detail="Missing CSRF header.")
    return _guard(lambda: get_platform().auth.resolve(tok))


def _limit(key: str, limit: int, window: float) -> None:
    ok, retry = limiter.check(key, limit, window)
    if not ok:
        raise HTTPException(status_code=429, detail=f"Too many attempts. Try again in {retry} s.", headers={"Retry-After": str(retry)})


# ------------------------------------------------------------------- bodies
class LoginBody(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)
    remember: bool = False


class SimpleSignupBody(BaseModel):
    email: str = Field(max_length=254)
    display_name: str = Field(max_length=120)
    password: str = Field(max_length=200)


class PasswordBody(BaseModel):
    current_password: str = Field(max_length=200)
    new_password: str = Field(max_length=200)


class QuoteBody(BaseModel):
    plan_id: str = Field(max_length=40)
    seats: int = Field(ge=1, le=100000)
    billing_mode: str = Field(default="self_managed", max_length=20)


class CompanyBody(BaseModel):
    name: str = Field(max_length=160)
    legal_name: str = Field(max_length=200)
    registration_number: str = Field(default="", max_length=40)
    tax_id: str = Field(default="", max_length=20)
    industry: str = Field(max_length=80)
    website: str = Field(default="", max_length=300)
    company_size: str = Field(max_length=20)
    annual_revenue_band: str = Field(max_length=20)
    phone: str = Field(max_length=20)
    address_line: str = Field(max_length=300)
    city: str = Field(max_length=80)
    state_region: str = Field(max_length=80)
    postal_code: str = Field(max_length=12)
    country_code: str = Field(default="IN", max_length=2)


class PersonBody(BaseModel):
    full_name: str = Field(max_length=120)
    designation: str = Field(default="", max_length=80)
    email: str = Field(max_length=254)
    phone: str = Field(default="", max_length=20)
    linkedin_url: str = Field(default="", max_length=300)


class AdminBody(PersonBody):
    password: str = Field(max_length=200)


class SurveyBody(BaseModel):
    products: List[str] = Field(max_length=10)
    features: List[str] = Field(default_factory=list, max_length=40)
    expected_users: int = Field(ge=1, le=100000)
    billing_preference: str = Field(max_length=20)
    primary_goal: str = Field(max_length=500)
    current_tools: str = Field(default="", max_length=500)
    data_sources: str = Field(default="", max_length=500)
    data_sensitivity: str = Field(max_length=20)
    timeline: str = Field(max_length=20)
    heard_from: str = Field(default="", max_length=120)


class RegisterBody(BaseModel):
    company: CompanyBody
    ceo: PersonBody
    admin: AdminBody
    survey: SurveyBody
    accept_terms: bool


class ReviewBody(BaseModel):
    approve: bool
    note: str = Field(default="", max_length=500)


class AccessBody(BaseModel):
    product_id: str = Field(max_length=40)
    plan_id: str = Field(default="", max_length=40)
    seats: int = Field(default=1, ge=1, le=100000)
    status: str = Field(default="active", max_length=20)


class SubscribeBody(BaseModel):
    plan_id: str = Field(max_length=40)
    seats: int = Field(ge=1, le=100000)


class SeatsBody(BaseModel):
    seats: int = Field(ge=1, le=100000)


class SeatAssignBody(BaseModel):
    user_id: str = Field(max_length=40)
    assigned: bool


class PackBody(BaseModel):
    pack_id: str = Field(max_length=40)


class AllocateBody(BaseModel):
    user_id: str = Field(max_length=40)
    credits: int = Field(ge=-10_000_000_000, le=10_000_000_000)
    note: str = Field(default="", max_length=300)


class UserBody(BaseModel):
    email: str = Field(default="", max_length=254)
    display_name: str = Field(default="", max_length=120)
    job_title: Optional[str] = Field(default=None, max_length=80)
    password: str = Field(default="", max_length=200)
    role_ids: Optional[List[str]] = None
    status: Optional[str] = Field(default=None, max_length=20)


class RoleBody(BaseModel):
    name: str = Field(max_length=80)
    description: str = Field(default="", max_length=300)
    permissions: List[str] = Field(default_factory=list, max_length=60)
    capabilities: List[str] = Field(default_factory=list, max_length=200)


class RequestBody(BaseModel):
    capability_key: str = Field(max_length=80)
    note: str = Field(default="", max_length=500)


class OrgUpdateBody(BaseModel):
    status: Optional[str] = Field(default=None, max_length=20)
    billing_mode: Optional[str] = Field(default=None, max_length=20)


class GrantsBody(BaseModel):
    capability_keys: List[str] = Field(max_length=500)


class OwnerCreditBody(BaseModel):
    credits: int = Field(gt=0, le=10_000_000_000)
    amount_paise: int = Field(default=0, ge=0, le=10_000_000_000_000)
    note: str = Field(default="", max_length=300)


class CapabilityBody(BaseModel):
    capability_key: str = Field(max_length=80)
    kind: str = Field(max_length=20)
    name: str = Field(max_length=120)
    description: str = Field(max_length=500)
    risk: str = Field(default="read", max_length=20)
    url: str = Field(default="", max_length=300)
    status: str = Field(default="active", max_length=20)


class DecisionBody(BaseModel):
    approve: bool


class ProductBody(BaseModel):
    name: Optional[str] = Field(default=None, max_length=120)
    tagline: Optional[str] = Field(default=None, max_length=200)
    description: Optional[str] = Field(default=None, max_length=2000)
    status: Optional[str] = Field(default=None, max_length=20)
    sort_order: Optional[int] = None


class TierBody(BaseModel):
    min_seats: int = Field(ge=1, le=100000)
    seat_price_paise: int = Field(ge=0, le=10_000_000_000)


class PlanBody(BaseModel):
    product_id: str = Field(default="", max_length=40)
    plan_key: str = Field(default="", max_length=40)
    name: str = Field(max_length=80)
    description: str = Field(default="", max_length=500)
    status: str = Field(default="draft", max_length=20)
    base_price_paise: int = Field(default=0, ge=0, le=10_000_000_000_000)
    seat_price_paise: int = Field(ge=0, le=10_000_000_000)
    min_seats: int = Field(default=1, ge=1, le=100000)
    max_seats: Optional[int] = Field(default=None, ge=1, le=100000)
    included_credits_per_seat: int = Field(default=0, ge=0, le=1_000_000_000)
    allow_self_managed: bool = True
    allow_owner_managed: bool = True
    is_featured: bool = False
    sort_order: int = 100
    features: List[str] = Field(default_factory=list, max_length=60)
    tiers: List[TierBody] = Field(default_factory=list, max_length=20)


class PackSaveBody(BaseModel):
    pack_key: str = Field(default="", max_length=40)
    name: str = Field(max_length=80)
    credits: int = Field(gt=0, le=10_000_000_000)
    price_paise: int = Field(ge=0, le=10_000_000_000_000)
    status: str = Field(default="active", max_length=20)


def create_platform_router() -> APIRouter:
    r = APIRouter(prefix="/platform", tags=["platform"])
    P = get_platform

    # ------------------------------------------------------------------ public
    @r.get("/health")
    def health():
        return {"database": P().db.ping()}

    @r.get("/catalog")
    def catalog():
        return _guard(lambda: P().catalog.public_catalog())

    @r.post("/quote")
    def quote(body: QuoteBody, request: Request):
        _limit(f"quote:{client_ip(request)}", 120, 60)
        return _guard(lambda: P().catalog.quote(body.plan_id, body.seats, body.billing_mode))

    @r.post("/register")
    def register(body: RegisterBody, request: Request, response: Response):
        if request.headers.get(CSRF_HEADER, "").lower() != CSRF_VALUE:
            raise HTTPException(status_code=403, detail="Missing CSRF header.")
        if not body.accept_terms:
            raise HTTPException(status_code=400, detail="Accept the terms to continue.")
        ip = client_ip(request)
        _limit(f"register:{ip}", 5, 3600)
        res = _guard(lambda: P().onboarding.apply(body.model_dump(), ip=ip))
        token, ttl, who = _guard(lambda: P().auth.login(body.admin.email, body.admin.password, remember=False, ip=ip,
                                                       ua=request.headers.get("user-agent", "")))
        _set_cookie(response, token, ttl)
        return {"user": who.public(), "application_number": res["application_number"], "organization_id": res["organization_id"]}

    # -------------------------------------------------------------------- auth
    @r.post("/auth/login")
    def login(body: LoginBody, request: Request, response: Response):
        ip = client_ip(request)
        _limit(f"login-ip:{ip}", 20, 300)
        _limit(f"login-email:{body.email.strip().lower()}", 10, 300)
        token, ttl, who = _guard(lambda: P().auth.login(body.email, body.password, remember=body.remember, ip=ip,
                                                       ua=request.headers.get("user-agent", "")))
        _set_cookie(response, token, REMEMBER_TTL_S if body.remember else ttl)
        return {"user": who.public()}

    @r.post("/auth/logout")
    def logout(request: Request, response: Response):
        tok, _ = _token(request)
        if tok:
            P().auth.logout(tok)
        response.delete_cookie(COOKIE, path="/", samesite="strict", httponly=True, secure=cookie_secure())
        return {"signed_out": True}

    @r.get("/auth/me")
    def me(request: Request, response: Response):
        response.headers["Cache-Control"] = "no-store"
        tok, _ = _token(request)
        if not tok:
            return {"user": None}
        try:
            return {"user": P().auth.resolve(tok).public()}
        except NotAuthenticated:
            response.delete_cookie(COOKIE, path="/")
            return {"user": None}

    @r.post("/auth/password")
    def change_password(body: PasswordBody, request: Request, response: Response):
        who = principal(request)
        _limit(f"pw:{who.user_id}", 10, 900)
        token, ttl = _guard(lambda: P().auth.change_password(who, body.current_password, body.new_password, ip=client_ip(request),
                                                             ua=request.headers.get("user-agent", "")))
        _set_cookie(response, token, ttl)
        return {"changed": True}

    @r.get("/auth/sessions")
    def my_sessions(request: Request):
        who = principal(request)
        return {"sessions": _guard(lambda: P().auth.sessions(who))}

    @r.delete("/auth/sessions/{session_id}")
    def end_session(session_id: str, request: Request):
        who = principal(request)
        _guard(lambda: P().auth.revoke_session(who, session_id))
        return {"ended": True}

    # ----------------------------------------------------------- company admin
    @r.get("/org/application")
    def org_application(request: Request):
        return _guard(lambda: P().onboarding.my_application(principal(request)))

    @r.get("/org/overview")
    def org_overview(request: Request):
        return _guard(lambda: P().orgs.overview(principal(request)))

    @r.get("/org/users")
    def org_users(request: Request):
        return {"users": _guard(lambda: P().orgs.list_users(principal(request)))}

    @r.post("/org/users")
    def org_create_user(body: UserBody, request: Request):
        return _guard(lambda: P().orgs.create_user(principal(request), body.model_dump()))

    @r.patch("/org/users/{user_id}")
    def org_update_user(user_id: str, body: UserBody, request: Request):
        data = body.model_dump(exclude_unset=True)
        _guard(lambda: P().orgs.update_user(principal(request), user_id, data))
        return {"saved": True}

    @r.post("/org/users/{user_id}/reset-password")
    def org_reset_password(user_id: str, request: Request):
        return {"temporary_password": _guard(lambda: P().orgs.reset_password(principal(request), user_id))}

    @r.get("/org/users/{user_id}/report")
    def org_user_report(user_id: str, request: Request, days: int = 30):
        return _guard(lambda: P().orgs.user_report(principal(request), user_id, days))

    @r.get("/org/roles")
    def org_roles(request: Request):
        return _guard(lambda: P().orgs.list_roles(principal(request)))

    @r.post("/org/roles")
    def org_create_role(body: RoleBody, request: Request):
        return {"id": _guard(lambda: P().orgs.save_role(principal(request), body.model_dump()))}

    @r.put("/org/roles/{role_id}")
    def org_update_role(role_id: str, body: RoleBody, request: Request):
        return {"id": _guard(lambda: P().orgs.save_role(principal(request), body.model_dump(), role_id))}

    @r.delete("/org/roles/{role_id}")
    def org_delete_role(role_id: str, request: Request):
        _guard(lambda: P().orgs.delete_role(principal(request), role_id))
        return {"deleted": True}

    @r.get("/org/capabilities")
    def org_capabilities(request: Request):
        return _guard(lambda: P().orgs.capabilities(principal(request)))

    @r.post("/org/capabilities/requests")
    def org_request_capability(body: RequestBody, request: Request):
        _guard(lambda: P().orgs.request_capability(principal(request), body.capability_key, body.note))
        return {"requested": True}

    @r.get("/org/usage")
    def org_usage(request: Request, days: int = 30):
        return _guard(lambda: P().orgs.usage(principal(request), days))

    @r.get("/org/invoices")
    def org_invoices(request: Request):
        return {"invoices": _guard(lambda: P().orgs.invoices(principal(request)))}

    @r.get("/org/credits/ledger")
    def org_ledger(request: Request):
        return {"entries": _guard(lambda: P().orgs.ledger(principal(request)))}

    @r.post("/org/subscriptions")
    def org_subscribe(body: SubscribeBody, request: Request):
        return _guard(lambda: P().billing.subscribe(principal(request), body.plan_id, body.seats))

    @r.patch("/org/subscriptions/{sub_id}/seats")
    def org_seats(sub_id: str, body: SeatsBody, request: Request):
        return _guard(lambda: P().billing.change_seats(principal(request), sub_id, body.seats))

    @r.post("/org/subscriptions/{sub_id}/assignments")
    def org_assign(sub_id: str, body: SeatAssignBody, request: Request):
        _guard(lambda: P().billing.assign_seat(principal(request), sub_id, body.user_id, body.assigned))
        return {"saved": True}

    @r.post("/org/credits/purchase")
    def org_buy_pack(body: PackBody, request: Request):
        return _guard(lambda: P().billing.buy_pack(principal(request), body.pack_id))

    @r.post("/org/credits/allocate")
    def org_allocate(body: AllocateBody, request: Request):
        return _guard(lambda: P().billing.allocate(principal(request), body.user_id, body.credits, body.note))

    # --------------------------------------------------------------- owner
    @r.get("/owner/overview")
    def owner_overview(request: Request):
        return _guard(lambda: P().owner.overview(principal(request)))

    @r.get("/owner/applications")
    def owner_applications(request: Request, status: str = "pending_verification"):
        return {"applications": _guard(lambda: P().onboarding.list_applications(principal(request), status))}

    @r.get("/owner/applications/{org_id}")
    def owner_application(org_id: str, request: Request):
        who = principal(request)

        def load():
            who.require("platform.applications.review")
            with P().db.tx() as t:
                return P().onboarding.application(t, org_id)

        return _guard(load)

    @r.post("/owner/applications/{org_id}/review")
    def owner_review(org_id: str, body: ReviewBody, request: Request):
        _guard(lambda: P().onboarding.review(principal(request), org_id, body.approve, body.note))
        return {"saved": True}

    @r.put("/owner/organizations/{org_id}/access")
    def owner_access(org_id: str, body: AccessBody, request: Request):
        return _guard(lambda: P().billing.owner_set_access(principal(request), org_id, body.model_dump()))

    @r.get("/owner/organizations")
    def owner_orgs(request: Request, q: str = ""):
        return {"organizations": _guard(lambda: P().owner.organizations(principal(request), q))}

    @r.get("/owner/organizations/{org_id}")
    def owner_org(org_id: str, request: Request):
        return _guard(lambda: P().owner.organization(principal(request), org_id))

    @r.patch("/owner/organizations/{org_id}")
    def owner_org_update(org_id: str, body: OrgUpdateBody, request: Request):
        _guard(lambda: P().owner.update_organization(principal(request), org_id, body.model_dump(exclude_none=True)))
        return {"saved": True}

    @r.put("/owner/organizations/{org_id}/capabilities")
    def owner_grants(org_id: str, body: GrantsBody, request: Request):
        _guard(lambda: P().owner.set_grants(principal(request), org_id, body.capability_keys))
        return {"saved": True}

    @r.post("/owner/organizations/{org_id}/credits")
    def owner_credit(org_id: str, body: OwnerCreditBody, request: Request):
        return _guard(lambda: P().billing.owner_grant(principal(request), org_id, body.credits, body.amount_paise, body.note))

    @r.get("/owner/capabilities")
    def owner_caps(request: Request):
        return _guard(lambda: P().owner.capabilities(principal(request)))

    @r.post("/owner/capabilities")
    def owner_cap_save(body: CapabilityBody, request: Request):
        return {"key": _guard(lambda: P().owner.save_capability(principal(request), body.model_dump()))}

    @r.post("/owner/capability-requests/{request_id}")
    def owner_decide(request_id: str, body: DecisionBody, request: Request):
        _guard(lambda: P().owner.decide_request(principal(request), request_id, body.approve))
        return {"saved": True}

    @r.get("/owner/catalog")
    def owner_catalog(request: Request):
        return _guard(lambda: P().catalog.owner_catalog(principal(request)))

    @r.patch("/owner/products/{product_id}")
    def owner_product(product_id: str, body: ProductBody, request: Request):
        _guard(lambda: P().catalog.update_product(principal(request), product_id, body.model_dump(exclude_none=True)))
        return {"saved": True}

    @r.post("/owner/plans")
    def owner_plan_create(body: PlanBody, request: Request):
        return {"id": _guard(lambda: P().catalog.save_plan(principal(request), body.model_dump()))}

    @r.put("/owner/plans/{plan_id}")
    def owner_plan_update(plan_id: str, body: PlanBody, request: Request):
        return {"id": _guard(lambda: P().catalog.save_plan(principal(request), body.model_dump(), plan_id))}

    @r.post("/owner/credit-packs")
    def owner_pack_create(body: PackSaveBody, request: Request):
        return {"id": _guard(lambda: P().catalog.save_pack(principal(request), body.model_dump()))}

    @r.put("/owner/credit-packs/{pack_id}")
    def owner_pack_update(pack_id: str, body: PackSaveBody, request: Request):
        return {"id": _guard(lambda: P().catalog.save_pack(principal(request), body.model_dump(), pack_id))}

    @r.get("/owner/audit")
    def owner_audit(request: Request, org_id: str = ""):
        return {"events": _guard(lambda: P().owner.audit_log(principal(request), org_id))}

    @r.get("/owner/superadmins")
    def owner_superadmins(request: Request):
        return {"superadmins": _guard(lambda: P().owner.superadmins(principal(request)))}

    @r.post("/owner/superadmins")
    def owner_create_superadmin(body: UserBody, request: Request):
        if not body.password:
            raise HTTPException(status_code=400, detail="password is required.")
        return _guard(lambda: P().owner.create_superadmin(
            principal(request),
            email=body.email,
            display_name=body.display_name,
            password=body.password,
        ))

    # ---------------------------------------------------------- simple signup
    @r.post("/auth/register", status_code=201)
    def simple_register(body: SimpleSignupBody, request: Request, response: Response):
        _limit(f"signup:{client_ip(request)}", 10, 300)
        from Webserver.Platform.security import PasswordHasher, password_problem
        import re as _re
        clean_email = body.email.strip().lower()
        if not _re.match(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,24}$", clean_email):
            raise HTTPException(status_code=400, detail="Invalid email address.")
        clean_name = body.display_name.strip()[:120]
        if not clean_name:
            raise HTTPException(status_code=400, detail="Display name is required.")
        prob = password_problem(body.password, clean_email, clean_name)
        if prob:
            raise HTTPException(status_code=400, detail=prob)

        def _create_pending():
            plat = P()
            with plat.db.tx() as t:
                if t.one("SELECT 1 FROM iam.users WHERE email = ?", clean_email):
                    raise AuthError("An account with that email already exists.")
                org = ensure_default_org(t)
                uid = t.scalar(
                    "INSERT INTO iam.users (email, display_name, password_hash, status, is_platform_user, must_change_password) "
                    "OUTPUT INSERTED.id VALUES (?, ?, ?, 'suspended', 0, 0)",
                    clean_email, clean_name, PasswordHasher.hash_password(body.password),
                )
                t.execute(
                    "INSERT INTO tenancy.memberships (organization_id, user_id, status) VALUES (?, ?, 'suspended')",
                    org, uid,
                )
                member_role = t.scalar("SELECT id FROM iam.roles WHERE role_key = 'member' AND organization_id IS NULL")
                if member_role:
                    t.execute(
                        "INSERT INTO iam.user_roles (user_id, role_id, organization_id) VALUES (?, ?, ?)",
                        uid, member_role, org,
                    )
            return {"pending_approval": True, "email": clean_email, "message": "Account created. Waiting for admin approval."}

        return _guard(_create_pending)

    # ------------------------------------------------------------ admin RBAC
    @r.get("/admin/users")
    def admin_list_users(request: Request):
        return {"users": _guard(lambda: P().admin_rbac.list_users(principal(request)))}

    @r.post("/admin/users", status_code=201)
    def admin_create_user(body: UserBody, request: Request):
        return _guard(lambda: P().admin_rbac.create_user(
            principal(request),
            email=body.email,
            display_name=body.display_name,
            job_title=body.job_title,
            password=body.password,
            role_ids=body.role_ids,
        ))

    @r.patch("/admin/users/{user_id}")
    def admin_update_user(user_id: str, body: UserPatchBody, request: Request):
        return _guard(lambda: P().admin_rbac.update_user(
            principal(request),
            user_id,
            status=body.status,
            role_ids=body.role_ids,
            display_name=body.display_name,
        ))

    @r.post("/admin/users/{user_id}/reset-password")
    def admin_reset_pw(user_id: str, request: Request):
        return _guard(lambda: P().admin_rbac.reset_password(principal(request), user_id))

    @r.get("/admin/roles")
    def admin_list_roles(request: Request):
        return _guard(lambda: P().admin_rbac.list_roles(principal(request)))

    @r.post("/admin/roles", status_code=201)
    def admin_create_role(body: RoleBody, request: Request):
        return _guard(lambda: P().admin_rbac.create_role(
            principal(request),
            role_key=body.role_key,
            name=body.name,
            description=body.description,
            permissions=body.permissions,
        ))

    @r.put("/admin/roles/{role_id}")
    def admin_update_role(role_id: str, body: RoleBody, request: Request):
        return _guard(lambda: P().admin_rbac.update_role(
            principal(request),
            role_id,
            name=body.name,
            description=body.description,
            permissions=body.permissions,
        ))

    return r


__all__ = ["create_platform_router", "principal", "COOKIE"]
