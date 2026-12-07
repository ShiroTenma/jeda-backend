import pytest
from fastapi.testclient import TestClient

from app.db import get_connection, init_db
from app.main import app


@pytest.fixture(autouse=True)
def clean_db():
    init_db()
    with get_connection() as conn:
        conn.execute("DELETE FROM subscriptions")
        conn.execute("DELETE FROM sessions")
        conn.execute("DELETE FROM users")
        conn.commit()
    yield


client = TestClient(app)


def _register_and_headers(email: str = "subuser@example.com") -> dict[str, str]:
    res = client.post(
        "/api/auth/register",
        json={"email": email, "name": "Sub Tester", "password": "password123"},
    )
    assert res.status_code == 201
    token = res.json()["token"]
    return {"Authorization": f"Bearer {token}"}


def test_subscription_full_lifecycle():
    headers = _register_and_headers()

    # 1. Initial status is FREE / none (UC-13)
    status_res = client.get("/api/subscription/status", headers=headers)
    assert status_res.status_code == 200
    assert status_res.json()["tier"] == "FREE"
    assert status_res.json()["status"] == "none"

    # 2. Activate Pro plan (UC-14)
    act_res = client.post("/api/subscription/activate", json={"plan_cycle": "monthly"}, headers=headers)
    assert act_res.status_code == 200
    assert act_res.json()["tier"] == "SHIELD_PLUS"
    assert act_res.json()["billing_cycle"] == "monthly"
    assert act_res.json()["status"] == "active"

    # Duplicate activate fails
    dup_act = client.post("/api/subscription/activate", json={"plan_cycle": "annual"}, headers=headers)
    assert dup_act.status_code == 400

    # User profile reflects SHIELD_PLUS
    me_res = client.get("/api/auth/me", headers=headers)
    assert me_res.json()["tier"] == "SHIELD_PLUS"
    assert me_res.json()["billing_cycle"] == "monthly"

    # 3. Change plan cycle monthly -> annual (UC-15)
    chg_res = client.post("/api/subscription/change", json={"plan_cycle": "annual"}, headers=headers)
    assert chg_res.status_code == 200
    assert chg_res.json()["billing_cycle"] == "annual"

    # Same cycle rejected
    same_chg = client.post("/api/subscription/change", json={"plan_cycle": "annual"}, headers=headers)
    assert same_chg.status_code == 400

    # 4. Cancel subscription reverts to FREE (UC-16)
    can_res = client.post("/api/subscription/cancel", headers=headers)
    assert can_res.status_code == 200
    assert can_res.json()["tier"] == "FREE"
    assert can_res.json()["status"] == "cancelled"

    # Cannot change plan while cancelled
    chg_cancelled = client.post("/api/subscription/change", json={"plan_cycle": "monthly"}, headers=headers)
    assert chg_cancelled.status_code == 400

    # 5. Reactivate / Resubscribe (UC-17)
    re_res = client.post("/api/subscription/reactivate", json={}, headers=headers)
    assert re_res.status_code == 200
    assert re_res.json()["tier"] == "SHIELD_PLUS"
    assert re_res.json()["billing_cycle"] == "annual"
    assert re_res.json()["status"] == "active"


def test_subscription_requires_auth():
    assert client.get("/api/subscription/status").status_code == 401
    assert client.post("/api/subscription/activate", json={"plan_cycle": "monthly"}).status_code == 401
    assert client.post("/api/subscription/cancel").status_code == 401


def test_subscription_edge_cases_and_expired_reactivation():
    from app.db import get_subscription

    headers = _register_and_headers("edge_sub@example.com")

    # Cannot reactivate when status is "none"
    re_none = client.post("/api/subscription/reactivate", json={}, headers=headers)
    assert re_none.status_code == 400

    # Invalid billing cycle rejected by schema validation (422)
    bad_cycle = client.post("/api/subscription/activate", json={"plan_cycle": "weekly"}, headers=headers)
    assert bad_cycle.status_code == 422

    # Activate academic plan -> cancel -> duplicate cancel rejected
    assert client.post("/api/subscription/activate", json={"plan_cycle": "academic"}, headers=headers).status_code == 200
    assert client.post("/api/subscription/cancel", headers=headers).status_code == 200
    assert client.post("/api/subscription/cancel", headers=headers).status_code == 400

    # Simulate "expired" with "none" billing_cycle in SQLite -> reactivate defaults to "monthly"
    with get_connection() as conn:
        conn.execute("UPDATE subscriptions SET status = 'expired', billing_cycle = 'none'")
        conn.commit()
    re_default = client.post("/api/subscription/reactivate", json={}, headers=headers)
    assert re_default.status_code == 200
    assert re_default.json()["billing_cycle"] == "monthly"
    assert re_default.json()["status"] == "active"

    # Cancel and reactivate with explicit plan_cycle override ("annual")
    assert client.post("/api/subscription/cancel", headers=headers).status_code == 200
    re_override = client.post("/api/subscription/reactivate", json={"plan_cycle": "annual"}, headers=headers)
    assert re_override.status_code == 200
    assert re_override.json()["billing_cycle"] == "annual"

    # Nonexistent user raises ValueError in DB layer
    with pytest.raises(ValueError, match="User not found"):
        get_subscription("nonexistent_user_id")
