"""Payment providers. Only the auto-approve provider exists for now: every charge succeeds
immediately. Replace it with a real gateway (Razorpay, Stripe) by implementing ``charge``."""
from __future__ import annotations

import secrets
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class ChargeResult:
    provider: str
    reference: str
    status: str  # succeeded | failed | pending


class PaymentProvider(Protocol):
    name: str

    def charge(self, *, invoice_number: str, amount_paise: int, currency: str, customer_email: str) -> ChargeResult: ...


class AutoApprovePaymentProvider:
    name = "auto_approve"

    def charge(self, *, invoice_number: str, amount_paise: int, currency: str, customer_email: str) -> ChargeResult:
        return ChargeResult(self.name, f"auto_{secrets.token_hex(10)}", "succeeded")


def default_provider() -> PaymentProvider:
    return AutoApprovePaymentProvider()
