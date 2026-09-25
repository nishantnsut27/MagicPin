import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATASET_DIR = PROJECT_ROOT / "dataset"


def load_seed(filename: str) -> dict:
    return json.loads((DATASET_DIR / filename).read_text(encoding="utf-8"))


def load_category(slug: str) -> dict:
    return json.loads((DATASET_DIR / "categories" / f"{slug}.json").read_text(encoding="utf-8"))


@pytest.fixture()
def settings() -> Settings:
    return Settings(
        host="testserver",
        port=0,
        log_level="warning",
        environment="test",
        groq_api_key="",
        groq_model="test-model",
        groq_base_url="http://localhost",
        groq_timeout_seconds=1.0,
        team_name="Test Team",
        team_members=("Tester One", "Tester Two"),
        model_label="test-model-label",
        approach="test approach",
        contact_email="test@example.com",
        app_version="0.2.0-test",
        submitted_at="",
        max_actions_per_tick=20,
        max_context_payload_bytes=500 * 1024,
        composer_backend="fallback",
    )


@pytest.fixture()
def app(settings: Settings):
    return create_app(settings)


@pytest.fixture()
def client(app) -> TestClient:
    return TestClient(app)


@pytest.fixture()
def client_factory(settings: Settings):
    def factory():
        return [TestClient(create_app(settings)) for _ in range(2)]

    return factory


@pytest.fixture()
def dentist_category() -> dict:
    return load_category("dentists")


@pytest.fixture()
def seed_merchants() -> list[dict]:
    return load_seed("merchants_seed.json")["merchants"]


@pytest.fixture()
def seed_triggers() -> list[dict]:
    return load_seed("triggers_seed.json")["triggers"]


@pytest.fixture()
def seed_customers() -> list[dict]:
    return load_seed("customers_seed.json")["customers"]


TEST_NOW = "2026-04-26T10:00:00Z"


def push_category(client: TestClient, category: dict) -> dict:
    response = client.post(
        "/v1/context",
        json={
            "scope": "category",
            "context_id": category["slug"],
            "version": 1,
            "payload": category,
            "delivered_at": TEST_NOW,
        },
    )
    assert response.status_code == 200
    return response.json()


def push_merchant(client: TestClient, merchant: dict, version: int = 1) -> dict:
    response = client.post(
        "/v1/context",
        json={
            "scope": "merchant",
            "context_id": merchant["merchant_id"],
            "version": version,
            "payload": merchant,
            "delivered_at": TEST_NOW,
        },
    )
    assert response.status_code == 200
    return response.json()


def push_trigger(client: TestClient, trigger: dict, version: int = 1) -> dict:
    response = client.post(
        "/v1/context",
        json={
            "scope": "trigger",
            "context_id": trigger["id"],
            "version": version,
            "payload": trigger,
            "delivered_at": TEST_NOW,
        },
    )
    assert response.status_code == 200
    return response.json()


def push_customer(client: TestClient, customer: dict, version: int = 1) -> dict:
    response = client.post(
        "/v1/context",
        json={
            "scope": "customer",
            "context_id": customer["customer_id"],
            "version": version,
            "payload": customer,
            "delivered_at": TEST_NOW,
        },
    )
    assert response.status_code == 200
    return response.json()


def tick(client: TestClient, trigger_ids: list[str], now: str = "2026-04-26T10:05:00Z") -> dict:
    response = client.post("/v1/tick", json={"now": now, "available_triggers": trigger_ids})
    assert response.status_code == 200
    return response.json()


def reply(
    client: TestClient,
    conversation_id: str,
    merchant_id: str,
    message: str,
    turn: int = 2,
    from_role: str = "merchant",
) -> dict:
    response = client.post(
        "/v1/reply",
        json={
            "conversation_id": conversation_id,
            "merchant_id": merchant_id,
            "customer_id": None,
            "from_role": from_role,
            "message": message,
            "received_at": "2026-04-26T10:06:00Z",
            "turn_number": turn,
        },
    )
    assert response.status_code == 200
    return response.json()
