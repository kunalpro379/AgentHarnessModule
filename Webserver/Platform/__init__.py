"""FinKosh platform layer (domain-free): companies, RBAC, catalog, billing, credits and audit.

Data lives in the FinKosh SQL Server database created by DB/setup.py.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from Webserver.Platform.admin_rbac import AdminRbacService
from Webserver.Platform.auth import AuthService
from Webserver.Platform.billing import BillingService
from Webserver.Platform.catalog import CatalogService
from Webserver.Platform.db import PlatformDB
from Webserver.Platform.organizations import OrganizationService
from Webserver.Platform.onboarding import OnboardingService
from Webserver.Platform.owner import OwnerService


@dataclass
class Platform:
    db: PlatformDB
    auth: AuthService
    catalog: CatalogService
    billing: BillingService
    orgs: OrganizationService
    owner: OwnerService
    onboarding: OnboardingService
    admin_rbac: AdminRbacService


_platform: Optional[Platform] = None


def get_platform() -> Platform:
    global _platform
    if _platform is None:
        db = PlatformDB()
        _platform = Platform(
            db,
            AuthService(db),
            CatalogService(db),
            BillingService(db),
            OrganizationService(db),
            OwnerService(db),
            OnboardingService(db),
            AdminRbacService(db),
        )
    return _platform
