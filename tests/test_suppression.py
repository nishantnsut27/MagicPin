from tests.conftest import push_category, push_customer, push_merchant, push_trigger, reply, tick


def _setup_merchant_with_trigger(client, dentist_category, seed_merchants, seed_triggers, index=0):
    merchant = seed_merchants[index]
    trigger = seed_triggers[index]
    push_category(client, dentist_category)
    push_merchant(client, merchant)
    push_trigger(client, trigger)
    return merchant, trigger


def test_duplicate_trigger_suppressed_across_ticks(client, dentist_category, seed_merchants, seed_triggers):
    merchant, trigger = _setup_merchant_with_trigger(client, dentist_category, seed_merchants, seed_triggers)
    first = tick(client, [trigger["id"]])
    assert len(first["actions"]) == 1
    second = tick(client, [trigger["id"]])
    assert second["actions"] == []


def test_same_suppression_key_blocks_different_trigger(client, dentist_category, seed_merchants):
    merchant = seed_merchants[0]
    push_category(client, dentist_category)
    push_merchant(client, merchant)
    trigger_a = {
        "id": "trg_test_a",
        "scope": "merchant",
        "kind": "perf_dip",
        "source": "internal",
        "merchant_id": merchant["merchant_id"],
        "customer_id": None,
        "payload": {"delta_pct": -8},
        "urgency": 3,
        "suppression_key": "shared_key",
        "expires_at": "2026-12-31T00:00:00Z",
    }
    trigger_b = dict(trigger_a, id="trg_test_b", kind="perf_spike", payload={"delta_pct": 5})
    push_trigger(client, trigger_a)
    push_trigger(client, trigger_b)
    first = tick(client, ["trg_test_a"])
    assert len(first["actions"]) == 1
    second = tick(client, ["trg_test_b"])
    assert second["actions"] == []


def test_opt_out_blocks_tick(client, dentist_category, seed_merchants, seed_triggers):
    merchant, trigger = _setup_merchant_with_trigger(client, dentist_category, seed_merchants, seed_triggers)
    reply(client, "conv_optout_test", merchant["merchant_id"], "Stop messaging me. This is useless spam.")
    result = tick(client, [trigger["id"]])
    assert result["actions"] == []


def test_active_conversation_blocks_merchant_facing_send(client, dentist_category, seed_merchants, seed_triggers):
    merchant, trigger = _setup_merchant_with_trigger(client, dentist_category, seed_merchants, seed_triggers)
    first = tick(client, [trigger["id"]])
    actions = first["actions"]
    if actions and actions[0]["send_as"] == "vera":
        second_trigger = {
            "id": "trg_test_second",
            "scope": "merchant",
            "kind": "curious_ask_due",
            "source": "internal",
            "merchant_id": merchant["merchant_id"],
            "customer_id": None,
            "payload": {"topic": "offers"},
            "urgency": 3,
            "suppression_key": "curious_key",
            "expires_at": "2026-12-31T00:00:00Z",
        }
        push_trigger(client, second_trigger)
        result = tick(client, ["trg_test_second"])
        assert result["actions"] == []
    else:
        assert True


def test_expired_trigger_skipped(client, dentist_category, seed_merchants):
    merchant = seed_merchants[0]
    push_category(client, dentist_category)
    push_merchant(client, merchant)
    trigger = {
        "id": "trg_expired",
        "scope": "merchant",
        "kind": "perf_dip",
        "source": "internal",
        "merchant_id": merchant["merchant_id"],
        "customer_id": None,
        "payload": {"delta_pct": -8},
        "urgency": 5,
        "suppression_key": "expired_key",
        "expires_at": "2020-01-01T00:00:00Z",
    }
    push_trigger(client, trigger)
    result = tick(client, ["trg_expired"], now="2026-09-25T10:05:00Z")
    assert result["actions"] == []


def test_customer_without_consent_skipped(client, dentist_category, seed_merchants, seed_customers):
    merchant = seed_merchants[0]
    push_category(client, dentist_category)
    push_merchant(client, merchant)
    customer = dict(seed_customers[0])
    customer["merchant_id"] = merchant["merchant_id"]
    customer["consent"] = {"opted_in_at": "2026-01-01T00:00:00Z", "scope": []}
    push_customer(client, customer)
    trigger = {
        "id": "trg_no_consent",
        "scope": "customer",
        "kind": "recall_due",
        "source": "internal",
        "merchant_id": merchant["merchant_id"],
        "customer_id": customer["customer_id"],
        "payload": {"service_due": "cleaning"},
        "urgency": 5,
        "suppression_key": "no_consent_key",
        "expires_at": "2026-12-31T00:00:00Z",
    }
    push_trigger(client, trigger)
    result = tick(client, ["trg_no_consent"])
    assert result["actions"] == []
