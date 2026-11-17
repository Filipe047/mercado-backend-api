import os
import tempfile
import json
from types import SimpleNamespace
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

# Configure isolated test-only runtime before application modules create Settings/Engine.
_TEST_DB_DIR = Path(tempfile.mkdtemp(prefix="mercado-test-"))
os.environ["DATABASE_URL"] = f"sqlite:///{_TEST_DB_DIR / 'tests.sqlite'}"
os.environ["SEED_ON_STARTUP"] = "true"
os.environ["SECRET_KEY"] = "test-only-secret-key-at-least-32-bytes-long"
os.environ["ADMIN_EMAIL"] = "admin@mercado.demo"
os.environ["ADMIN_PASSWORD"] = "unit-test-admin-password-not-for-deployment-9!"
os.environ["AI_PROVIDER"] = "rules"
os.environ["AI_API_KEY"] = ""
os.environ["SMTP_HOST"] = ""
os.environ["SMTP_USER"] = ""
os.environ["SMTP_PASSWORD"] = ""
os.environ["MARKETING_WORKER_ENABLED"] = "false"

@pytest.fixture(scope="session")
def client():
    from app.main import app
    with TestClient(app) as test_client:
        yield test_client

@pytest.fixture
def auth_headers(client):
    response = client.post("/api/v1/auth/login", json={
        "email": "admin@mercado.demo",
        "password": "unit-test-admin-password-not-for-deployment-9!",
    })
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['accessToken']}"}

@pytest.fixture(autouse=True)
def fake_marketing_provider(monkeypatch):
    """Marketing tests never call an external LLM, even if a developer has local credentials."""
    from app.services import marketing

    class FakeProvider:
        name = "test-fake"

        def complete(self, *, system_prompt, history, tools):
            context = json.loads(history[-1]["content"])
            candidates = context.get("candidateProducts", [])
            product_ids = [item["productId"] for item in candidates[:1]]
            return SimpleNamespace(
                text=json.dumps({
                    "subject": "Uma sugestão para si",
                    "body": "Veja uma opção que combina com o seu histórico de compras.",
                    "recommendedProductIds": product_ids,
                }, ensure_ascii=False),
                tool_calls=[],
            )

        def close(self):
            pass

    monkeypatch.setattr(marketing, "create_provider", lambda _settings: FakeProvider())

@pytest.fixture(autouse=True)
def clear_worker_lease_after_test():
    yield
    from app.db.session import SessionLocal
    from app.models.entities import MarketingWorkerLease
    with SessionLocal() as db:
        lease = db.get(MarketingWorkerLease, "global")
        if lease:
            lease.owner_token = None
            lease.lease_expires_at = None
            db.commit()
