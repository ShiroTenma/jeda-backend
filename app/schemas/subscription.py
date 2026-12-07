from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

BillingCycle = Literal["monthly", "annual", "academic"]


class SubscriptionActivateRequest(BaseModel):
    plan_cycle: BillingCycle = "monthly"


class SubscriptionChangeRequest(BaseModel):
    plan_cycle: BillingCycle


class SubscriptionReactivateRequest(BaseModel):
    plan_cycle: BillingCycle | None = None


class SubscriptionResponse(BaseModel):
    user_id: str
    tier: str
    billing_cycle: str
    status: str
    updated_at: float
    message: str
