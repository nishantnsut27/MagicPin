from fastapi.testclient import TestClient

import app.main as main_module
from app.core.validation import KNOWN_CTAS

from tests.conftest import push_category, push_merchant, push_trigger, tick


def test_valid_trigger_produces_valid_action(client, dentist_category, seed_merchants, seed_triggers):
    merchant = seed_merchants[0]
    trigger = seed_triggers[2]
    assert trigger["kind"] == "recall_due"
    push_category(client, dentist_category)
    push_merchant(client, merchant)
    push_trigger(client, trigger)
    result = tick(client, [trigger["id"]])
    assert len(result["actions"]) == 1
    action = result["actions"][0]
    assert action["conversation_id"].startswith("conv_")
    assert action["merchant_id"] == merchant["merchant_id"]
    assert action["send_as"] in ("vera", "merchant_on_behalf")
    assert action["trigger_id"] == trigger["id"]
    assert action["template_name"].startswith("vera_")
    assert isinstance(action["template_params"], list) and action["template_params"]
    assert action["body"].strip()
    assert action["cta"] in KNOWN_CTAS
    assert action["suppression_key"] == trigger["suppression_key"]
    assert action["rationale"].strip()
    assert "http" not in action["body"].lower()


def test_customer_scoped_trigger_sets_send_as_and_customer(client, dentist_category, seed_merchants, seed_triggers):
    merchant = seed_merchants[0]
    trigger = next(t for t in seed_triggers if t["scope"] == "customer")
    push_category(client, dentist_category)
    push_merchant(client, merchant)
    push_trigger(client, trigger)
    result = tick(client, [trigger["id"]])
    action = result["actions"][0]
    assert action["send_as"] == "merchant_on_behalf"
    assert action["customer_id"] == trigger["customer_id"]


def test_unknown_trigger_id_ignored(client):
    result = tick(client, ["trg_does_not_exist"])
    assert result["actions"] == []


def test_empty_trigger_list_valid(client):
    result = tick(client, [])
    assert result["actions"] == []


def test_action_limit_enforced(client, settings, app, dentist_category, seed_merchants):
    limited = main_module.create_app(
        type(settings)(**{**settings.__dict__, "max_actions_per_tick": 2})
    )
    with TestClient(limited) as tc:
        push_category(tc, dentist_category)
        for merchant, trigger in [(seed_merchants[0], None), (seed_merchants[1], None), (seed_merchants[2], None)]:
            push_merchant(tc, merchant)
        trigger_ids = []
        for i, merchant in enumerate(seed_merchants[:3]):
            trigger = {
                "id": f"trg_limit_{i}",
                "scope": "merchant",
                "kind": "perf_dip",
                "source": "internal",
                "merchant_id": merchant["merchant_id"],
                "customer_id": None,
                "payload": {"delta_pct": -i - 1},
                "urgency": 5 - i,
                "suppression_key": f"limit_key_{i}",
                "expires_at": "2026-12-31T00:00:00Z",
            }
            push_trigger(tc, trigger)
            trigger_ids.append(trigger["id"])
        result = tick(tc, trigger_ids)
        assert len(result["actions"]) == 2
        urgencies = [a for a in result["actions"]]
        assert urgencies[0]["merchant_id"] == seed_merchants[0]["merchant_id"]


def test_conversation_ids_unique_within_tick(client, dentist_category, seed_merchants):
    push_category(client, dentist_category)
    trigger_ids = []
    for i, merchant in enumerate(seed_merchants[:3]):
        push_merchant(client, merchant)
        trigger = {
            "id": f"trg_unique_{i}",
            "scope": "merchant",
            "kind": "research_digest",
            "source": "external",
            "merchant_id": merchant["merchant_id"],
            "customer_id": None,
            "payload": {"placeholder": True, "metric_or_topic": "research_digest"},
            "urgency": 2,
            "suppression_key": f"digest_key_{i}",
            "expires_at": "2026-12-31T00:00:00Z",
        }
        push_trigger(client, trigger)
        trigger_ids.append(trigger["id"])
    result = tick(client, trigger_ids)
    ids = [a["conversation_id"] for a in result["actions"]]
    assert len(ids) == 3
    assert len(set(ids)) == 3


def test_tick_deterministic(client_factory, dentist_category, seed_merchants, seed_triggers):
    trigger = seed_triggers[2]
    outputs = []
    for client in client_factory():
        push_category(client, dentist_category)
        push_merchant(client, seed_merchants[0])
        push_trigger(client, trigger)
        result = tick(client, [trigger["id"]])
        outputs.append(result["actions"])
    assert outputs[0] == outputs[1]


def test_one_merchant_facing_action_per_merchant_per_tick(client, dentist_category, seed_merchants):
    push_category(client, dentist_category)
    merchant = seed_merchants[0]
    push_merchant(client, merchant)
    ids = []
    for i in range(3):
        trigger = {
            "id": f"trg_multi_{i}",
            "scope": "merchant",
            "kind": "perf_dip",
            "source": "internal",
            "merchant_id": merchant["merchant_id"],
            "customer_id": None,
            "payload": {"delta_pct": -i - 1},
            "urgency": 4,
            "suppression_key": f"multi_key_{i}",
            "expires_at": "2026-12-31T00:00:00Z",
        }
        push_trigger(client, trigger)
        ids.append(trigger["id"])
    result = tick(client, ids)
    merchant_actions = [a for a in result["actions"] if a["send_as"] == "vera" and a["merchant_id"] == merchant["merchant_id"]]
    assert len(merchant_actions) == 1
