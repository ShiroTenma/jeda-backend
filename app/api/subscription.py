from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.deps import require_authenticated_user
from app.db import (
    activate_subscription,
    cancel_subscription,
    change_subscription_plan,
    get_subscription,
    reactivate_subscription,
)
from app.schemas.subscription import (
    SubscriptionActivateRequest,
    SubscriptionChangeRequest,
    SubscriptionReactivateRequest,
    SubscriptionResponse,
)

router = APIRouter(prefix="/api/subscription", tags=["subscription"])


def _run_mutation(fn: Callable[[], dict[str, Any]], message: str) -> SubscriptionResponse:
    """Execute a subscription state transition and translate validation failures to HTTP 400."""
    try:
        sub = fn()
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return SubscriptionResponse(**sub, message=message)


@router.get("/status", response_model=SubscriptionResponse)
def subscription_status(user: dict = Depends(require_authenticated_user)) -> SubscriptionResponse:
    sub = get_subscription(user["id"])
    return SubscriptionResponse(**sub, message="Current subscription status")


@router.post("/activate", response_model=SubscriptionResponse)
def activate(
    payload: SubscriptionActivateRequest,
    user: dict = Depends(require_authenticated_user),
) -> SubscriptionResponse:
    return _run_mutation(
        lambda: activate_subscription(user["id"], payload.plan_cycle),
        "Shield+ Pro activated successfully",
    )


@router.post("/change", response_model=SubscriptionResponse)
def change(
    payload: SubscriptionChangeRequest,
    user: dict = Depends(require_authenticated_user),
) -> SubscriptionResponse:
    return _run_mutation(
        lambda: change_subscription_plan(user["id"], payload.plan_cycle),
        "Subscription plan updated",
    )


@router.post("/cancel", response_model=SubscriptionResponse)
def cancel(user: dict = Depends(require_authenticated_user)) -> SubscriptionResponse:
    return _run_mutation(
        lambda: cancel_subscription(user["id"]),
        "Subscription cancelled and reverted to Free tier",
    )


@router.post("/reactivate", response_model=SubscriptionResponse)
def reactivate(
    payload: SubscriptionReactivateRequest,
    user: dict = Depends(require_authenticated_user),
) -> SubscriptionResponse:
    return _run_mutation(
        lambda: reactivate_subscription(user["id"], payload.plan_cycle),
        "Shield+ Pro reactivated successfully",
    )
