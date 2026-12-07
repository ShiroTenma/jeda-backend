import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.db import init_db, get_connection

@pytest.fixture(autouse=True)
def clean_db():
    init_db()
    with get_connection() as conn:
        conn.execute("DELETE FROM sessions")
        conn.execute("DELETE FROM users")
        conn.commit()
    yield

client = TestClient(app)

def test_register_and_login_success():
    # 1. Register
    reg_res = client.post(
        "/api/auth/register",
        json={
            "email": "test@example.com",
            "name": "Alex",
            "password": "secretpassword123"
        }
    )
    assert reg_res.status_code == 201
    data = reg_res.json()
    assert "token" in data
    assert data["user"]["email"] == "test@example.com"
    assert data["user"]["name"] == "Alex"
    token = data["token"]

    # 2. Get Me
    me_res = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {token}"}
    )
    assert me_res.status_code == 200
    assert me_res.json()["email"] == "test@example.com"

    # 3. Duplicate registration fails
    dup_res = client.post(
        "/api/auth/register",
        json={
            "email": "test@example.com",
            "name": "Alex 2",
            "password": "anotherpassword"
        }
    )
    assert dup_res.status_code == 400

    # 4. Login with bad password fails
    bad_login = client.post(
        "/api/auth/login",
        json={
            "email": "test@example.com",
            "password": "wrongpassword"
        }
    )
    assert bad_login.status_code == 401

    # 5. Login with correct password succeeds
    good_login = client.post(
        "/api/auth/login",
        json={
            "email": "test@example.com",
            "password": "secretpassword123"
        }
    )
    assert good_login.status_code == 200
    login_token = good_login.json()["token"]
    assert login_token.startswith("jeda_sess_")

    # 6. Logout
    logout_res = client.post(
        "/api/auth/logout",
        headers={"Authorization": f"Bearer {login_token}"}
    )
    assert logout_res.status_code == 200

    # 7. Accessing me after logout fails
    after_logout = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {login_token}"}
    )
    assert after_logout.status_code == 401


def test_register_password_boundary_and_defaults():
    # BVA: password length 5 (< 6) rejected by Pydantic validation
    short_res = client.post(
        "/api/auth/register",
        json={"email": "short@example.com", "name": "Short", "password": "12345"},
    )
    assert short_res.status_code == 422

    # BVA: password length exactly 6 accepted + whitespace name defaults + email normalized
    exact_res = client.post(
        "/api/auth/register",
        json={"email": "  MixedCase@Example.COM ", "name": "   ", "password": "123456"},
    )
    assert exact_res.status_code == 201
    user = exact_res.json()["user"]
    assert user["email"] == "mixedcase@example.com"
    assert user["name"] == "Mindful Explorer"
    assert user["tier"] == "FREE"

    # Login succeeds with normalized lowercase lookup
    login_res = client.post(
        "/api/auth/login",
        json={"email": "MIXEDCASE@example.com", "password": "123456"},
    )
    assert login_res.status_code == 200


def test_session_expiry_and_constant_time_verification():
    import time
    from app.db import create_session, create_user, delete_session, get_user_by_session, verify_password, hash_password

    user = create_user("expiry@example.com", "Expiry Tester", "validpass123")
    token = create_session(user["id"], duration_days=30)
    assert get_user_by_session(token) is not None

    # Force session expiration to current timestamp boundary (expires_at <= now)
    with get_connection() as conn:
        conn.execute("UPDATE sessions SET expires_at = ? WHERE token = ?", (time.time() - 1.0, token))
        conn.commit()

    assert get_user_by_session(token) is None
    me_expired = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me_expired.status_code == 401

    # Verify PBKDF2 constant-time comparison and delete_session non-existent branch
    hashed, salt = hash_password("secret99")
    assert verify_password("secret99", salt, hashed) is True
    assert verify_password("wrongpass", salt, hashed) is False
    assert delete_session("jeda_sess_does_not_exist") is False


@pytest.mark.parametrize(
    "bad_email",
    [
        "not-an-email",
        "user@",
        "@example.com",
        "user@localhost",
        "a..b@example.com",
        "user@ex ample.com",
        "   ",
    ],
)
def test_register_rejects_invalid_email_format(bad_email):
    res = client.post(
        "/api/auth/register",
        json={"email": bad_email, "name": "Tester", "password": "password123"},
    )
    assert res.status_code == 422


def test_register_accepts_valid_trimmed_email_with_subdomains():
    res = client.post(
        "/api/auth/register",
        json={
            "email": "  Student.Name+jeda@mail.ugm.ac.id  ",
            "name": "Student",
            "password": "password123",
        },
    )
    assert res.status_code == 201
    assert res.json()["user"]["email"] == "student.name+jeda@mail.ugm.ac.id"
