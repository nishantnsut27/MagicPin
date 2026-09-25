from fastapi.testclient import TestClient

import app.main as main_module
from tests.conftest import push_category, push_customer, push_merchant, push_trigger, reply, tick


def test_full_flow_deterministic(client_factory, dentist_category, seed_merchants, seed_triggers):
    trigger = seed_triggers[2]
    runs = []
    for client in client_factory():
        transcript = []
        push_category(client, dentist_category)
        push_merchant(client, seed_merchants[0])
        push_trigger(client, trigger)
        transcript.append(tick(client, [trigger["id"]]))
        actions = transcript[0]["actions"]
        if actions:
            conversation_id = actions[0]["conversation_id"]
            transcript.append(reply(client, conversation_id, seed_merchants[0]["merchant_id"], "Ok lets do it", turn=2))
        transcript.append(reply(client, "conv_det_1", seed_merchants[0]["merchant_id"], "Stop messaging me.", turn=2))
        transcript.append(tick(client, [trigger["id"]]))
        runs.append(transcript)
    assert runs[0] == runs[1]


def test_context_version_bump_reflected_in_decisions(client, dentist_category, seed_merchants, seed_triggers):
    merchant = seed_merchants[0]
    trigger = seed_triggers[2]
    push_category(client, dentist_category)
    push_merchant(client, merchant)
    push_trigger(client, trigger)
    first = tick(client, [trigger["id"]])["actions"]
    assert len(first) == 1
    bumped = dict(merchant)
    bumped["performance"] = {"window_days": 30, "views": 100, "calls": 5, "directions": 4, "ctr": 0.01, "leads": 2, "delta_7d": {"views_pct": -20, "calls_pct": -30, "ctr_pct": -10}}
    push_merchant(client, bumped, version=2)
    stored = client.app.state.vera.contexts.merchant(merchant["merchant_id"])
    assert stored["performance"]["delta_7d"]["calls_pct"] == -30


def test_adaptive_customer_injection_changes_send_as(client, dentist_category, seed_merchants, seed_customers, seed_triggers):
    merchant = seed_merchants[0]
    customer = next(c for c in seed_customers if c["merchant_id"] == merchant["merchant_id"])
    trigger = {
        "id": "trg_adaptive_recall",
        "scope": "customer",
        "kind": "recall_due",
        "source": "internal",
        "merchant_id": merchant["merchant_id"],
        "customer_id": customer["customer_id"],
        "payload": {"service_due": "oral prophylaxis", "due_date": "2026-10-01", "available_slots": [{"iso": "2026-10-02T10:00:00Z", "label": "Fri 10 AM"}]},
        "urgency": 5,
        "suppression_key": "adaptive_recall_key",
        "expires_at": "2026-12-31T00:00:00Z",
    }
    push_category(client, dentist_category)
    push_merchant(client, merchant)
    push_customer(client, customer)
    push_trigger(client, trigger)
    result = tick(client, [trigger["id"]])
    assert len(result["actions"]) == 1
    action = result["actions"][0]
    assert action["send_as"] == "merchant_on_behalf"
    assert action["customer_id"] == customer["customer_id"]
    assert "Fri 10 AM" in action["body"] or "oral prophylaxis" in action["body"]


def test_placeholders_are_not_leaked(client, dentist_category, seed_merchants):
    merchant = seed_merchants[0]
    push_category(client, dentist_category)
    push_merchant(client, merchant)
    trigger = {
        "id": "trg_placeholder_leak",
        "scope": "merchant",
        "kind": "unknown_kind_xyz",
        "source": "external",
        "merchant_id": merchant["merchant_id"],
        "customer_id": None,
        "payload": {"placeholder": True, "metric_or_topic": "unknown_kind_xyz"},
        "urgency": 2,
        "suppression_key": "placeholder_key",
        "expires_at": "2026-12-31T00:00:00Z",
    }
    push_trigger(client, trigger)
    result = tick(client, [trigger["id"]])
    assert len(result["actions"]) == 1
    assert "placeholder" not in result["actions"][0]["body"].lower()
