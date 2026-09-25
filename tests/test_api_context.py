from tests.conftest import TEST_NOW, load_category, push_category, push_customer, push_merchant, push_trigger


def test_push_accepted(client, dentist_category):
    body = push_category(client, dentist_category)
    assert body["accepted"] is True
    assert body["ack_id"] == f"ack_category_{dentist_category['slug']}_v1"
    assert body["stored_at"] == TEST_NOW


def test_push_same_version_conflict(client, dentist_category):
    push_category(client, dentist_category)
    response = client.post(
        "/v1/context",
        json={
            "scope": "category",
            "context_id": dentist_category["slug"],
            "version": 1,
            "payload": dentist_category,
            "delivered_at": "2026-09-25T10:01:00Z",
        },
    )
    assert response.status_code == 409
    body = response.json()
    assert body["accepted"] is False
    assert body["reason"] == "stale_version"
    assert body["current_version"] == 1


def test_push_stale_version_conflict(client, dentist_category):
    push_category(client, dentist_category)
    client.post(
        "/v1/context",
        json={
            "scope": "category",
            "context_id": dentist_category["slug"],
            "version": 3,
            "payload": dentist_category,
        },
    )
    response = client.post(
        "/v1/context",
        json={"scope": "category", "context_id": dentist_category["slug"], "version": 2, "payload": dentist_category},
    )
    assert response.status_code == 409
    assert response.json()["current_version"] == 3


def test_push_newer_version_replaces(client, dentist_category):
    push_category(client, dentist_category)
    updated = dict(dentist_category)
    updated["digest"] = list(dentist_category.get("digest", [])) + [
        {"id": "d_new", "kind": "research", "title": "New study", "source": "JIDA Nov 2026, p.3", "summary": "s", "actionable": True}
    ]
    response = client.post(
        "/v1/context",
        json={
            "scope": "category",
            "context_id": dentist_category["slug"],
            "version": 2,
            "payload": updated,
            "delivered_at": "2026-09-25T10:02:00Z",
        },
    )
    assert response.status_code == 200
    assert response.json()["accepted"] is True
    stored = client.app.state.vera.contexts.get("category", dentist_category["slug"])
    assert stored.version == 2
    assert len(stored.payload["digest"]) == len(dentist_category["digest"]) + 1


def test_invalid_scope(client):
    response = client.post(
        "/v1/context",
        json={"scope": "inventory", "context_id": "x", "version": 1, "payload": {}},
    )
    assert response.status_code == 400
    body = response.json()
    assert body["accepted"] is False
    assert body["reason"] == "invalid_scope"


def test_malformed_json_body(client):
    response = client.post(
        "/v1/context",
        content=b"{not json",
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 400
    body = response.json()
    assert body["accepted"] is False
    assert body["reason"] == "invalid_request"


def test_missing_required_fields(client):
    response = client.post(
        "/v1/context",
        json={"scope": "category", "context_id": "dentists"},
    )
    assert response.status_code == 400
    assert response.json()["reason"] == "invalid_request"


def test_empty_context_id_rejected(client):
    response = client.post(
        "/v1/context",
        json={"scope": "category", "context_id": "", "version": 1, "payload": {}},
    )
    assert response.status_code == 400


def test_non_integer_version_rejected(client):
    response = client.post(
        "/v1/context",
        json={"scope": "category", "context_id": "dentists", "version": "abc", "payload": {}},
    )
    assert response.status_code == 400


def test_payload_too_large(client):
    response = client.post(
        "/v1/context",
        json={
            "scope": "category",
            "context_id": "big",
            "version": 1,
            "payload": {"blob": "x" * (501 * 1024)},
        },
    )
    assert response.status_code == 400
    assert response.json()["reason"] == "payload_too_large"


def test_context_not_in_health_when_invalid(client, dentist_category):
    push_category(client, dentist_category)
    client.post("/v1/context", json={"scope": "bogus", "context_id": "x", "version": 1, "payload": {}})
    counts = client.get("/v1/healthz").json()["contexts_loaded"]
    assert counts["category"] == 1


def test_all_four_scopes_accepted(client, dentist_category, seed_merchants, seed_customers, seed_triggers):
    push_category(client, dentist_category)
    push_merchant(client, seed_merchants[0])
    push_customer(client, seed_customers[0])
    push_trigger(client, seed_triggers[0])
    counts = client.get("/v1/healthz").json()["contexts_loaded"]
    assert counts == {"category": 1, "merchant": 1, "customer": 1, "trigger": 1}


def test_load_category_helper(dentist_category):
    assert dentist_category["slug"] == "dentists"
    assert "voice" in dentist_category
