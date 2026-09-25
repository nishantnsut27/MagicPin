from tests.conftest import load_category, push_category, push_merchant


def test_healthz_shape(client):
    body = client.get("/v1/healthz").json()
    assert body["status"] == "ok"
    assert isinstance(body["uptime_seconds"], int)
    assert body["uptime_seconds"] >= 0
    assert set(body["contexts_loaded"].keys()) == {"category", "merchant", "customer", "trigger"}


def test_healthz_counts_reflect_pushes(client):
    for slug in ["dentists", "salons", "restaurants", "gyms", "pharmacies"]:
        push_category(client, load_category(slug))
    push_merchant(client, {"merchant_id": "m_a", "category_slug": "dentists"})
    push_merchant(client, {"merchant_id": "m_b", "category_slug": "gyms"})
    body = client.get("/v1/healthz").json()
    assert body["contexts_loaded"] == {"category": 5, "merchant": 2, "customer": 0, "trigger": 0}


def test_metadata_shape(client, settings):
    body = client.get("/v1/metadata").json()
    assert body["team_name"] == settings.team_name
    assert body["team_members"] == list(settings.team_members)
    assert body["model"] == settings.model_label
    assert body["approach"] == settings.approach
    assert body["contact_email"] == settings.contact_email
    assert body["version"] == settings.app_version
    assert "submitted_at" in body


def test_teardown_wipes_state(client, dentist_category):
    push_category(client, dentist_category)
    assert client.get("/v1/healthz").json()["contexts_loaded"]["category"] == 1
    response = client.post("/v1/teardown")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["torn_down"] is True
    assert client.get("/v1/healthz").json()["contexts_loaded"] == {
        "category": 0,
        "merchant": 0,
        "customer": 0,
        "trigger": 0,
    }


def test_teardown_get_also_works(client):
    response = client.get("/v1/teardown")
    assert response.status_code == 200
    assert response.json()["torn_down"] is True


def test_teardown_clears_conversations_and_engagements(client):
    from tests.conftest import reply

    reply(client, "conv_td", "m_001_test", "Ok lets do it", turn=2)
    client.post("/v1/teardown")
    state = client.app.state.vera
    assert state.conversations.count() == 0
    assert state.engagements.is_opted_out("m_001_test") is False
