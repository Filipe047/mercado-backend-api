import os
import pytest
from fastapi.testclient import TestClient

@pytest.fixture(scope="session")
def client(tmp_path_factory):
    database = tmp_path_factory.mktemp("mercado-api") / "tests.sqlite"
    os.environ["DATABASE_URL"] = f"sqlite:///{database}"
    os.environ["SEED_ON_STARTUP"] = "true"
    os.environ["SECRET_KEY"] = "test-only-secret-key-at-least-32-bytes-long"
    os.environ["ADMIN_EMAIL"] = "admin@mercado.demo"
    os.environ["ADMIN_PASSWORD"] = "unit-test-admin-password-not-for-deployment-9!"
    from app.main import app
    with TestClient(app) as test_client:
        yield test_client

@pytest.fixture
def auth_headers(client):
    response = client.post("/api/v1/auth/login", json={"email": "admin@mercado.demo", "password": "unit-test-admin-password-not-for-deployment-9!"})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['accessToken']}"}
