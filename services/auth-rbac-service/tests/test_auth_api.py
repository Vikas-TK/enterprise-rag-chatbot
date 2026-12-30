from fastapi.testclient import TestClient


def test_healthcheck(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_register_and_duplicate_conflict(client: TestClient) -> None:
    payload = {
        "email": "Alice.HR@Company.com",
        "password": "StrongPassword123!",
        "role": "hr",
        "department": "human_resources",
    }

    create_resp = client.post("/api/auth/register", json=payload)
    assert create_resp.status_code == 201
    body = create_resp.json()
    assert body["email"] == "alice.hr@company.com"
    assert body["role"] == "hr"
    assert body["department"] == "human_resources"
    assert "user_id" in body
    assert "password_hash" not in body
    assert "password" not in body

    dup_resp = client.post("/api/auth/register", json=payload)
    assert dup_resp.status_code == 409


def test_register_rejects_invalid_role(client: TestClient) -> None:
    response = client.post(
        "/api/auth/register",
        json={
            "email": "bob@company.com",
            "password": "StrongPassword123!",
            "role": "superadmin",
            "department": "engineering",
        },
    )
    assert response.status_code == 422


def test_login_success_and_invalid_credentials(client: TestClient) -> None:
    client.post(
        "/api/auth/register",
        json={
            "email": "finance@company.com",
            "password": "FinanceSecret!99",
            "role": "finance",
            "department": "accounting",
        },
    )

    login_resp = client.post(
        "/api/auth/login",
        json={"email": "finance@company.com", "password": "FinanceSecret!99"},
    )
    assert login_resp.status_code == 200
    data = login_resp.json()
    assert data["token_type"] == "bearer"
    assert data["role"] == "finance"
    assert data["department"] == "accounting"
    assert isinstance(data["access_token"], str) and len(data["access_token"]) > 20

    wrong_pw_resp = client.post(
        "/api/auth/login",
        json={"email": "finance@company.com", "password": "wrong-password"},
    )
    assert wrong_pw_resp.status_code == 401

    unknown_user_resp = client.post(
        "/api/auth/login",
        json={"email": "nobody@company.com", "password": "FinanceSecret!99"},
    )
    assert unknown_user_resp.status_code == 401


def test_me_requires_valid_bearer_token(client: TestClient) -> None:
    register_resp = client.post(
        "/api/auth/register",
        json={
            "email": "emp@company.com",
            "password": "EmployeePass!42",
            "role": "employee",
            "department": "sales",
        },
    )
    registered_user_id = register_resp.json()["user_id"]

    login_resp = client.post(
        "/api/auth/login",
        json={"email": "emp@company.com", "password": "EmployeePass!42"},
    )
    token = login_resp.json()["access_token"]

    me_resp = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert me_resp.status_code == 200
    assert me_resp.json() == {
        "user_id": registered_user_id,
        "email": "emp@company.com",
        "role": "employee",
        "department": "sales",
    }

    missing_resp = client.get("/api/auth/me")
    assert missing_resp.status_code == 401

    invalid_resp = client.get(
        "/api/auth/me",
        headers={"Authorization": "Bearer invalid.jwt.token"},
    )
    assert invalid_resp.status_code == 401
