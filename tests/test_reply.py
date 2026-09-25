from tests.conftest import push_category, push_merchant, push_trigger, reply, tick

QUALIFYING = ["would you", "do you", "can you tell", "what if", "how about"]
ACTIONING = ["done", "sending", "draft", "here", "confirm", "proceed", "next"]

CANNED = "Thank you for contacting us! Our team will respond shortly."


def test_commitment_on_unknown_conversation(client):
    body = reply(client, "conv_intent_1", "m_001_test", "Ok lets do it. Whats next?", turn=2)
    assert body["action"] == "send"
    lowered = body["body"].lower()
    assert any(w in lowered for w in ACTIONING)
    assert not any(w in lowered for w in QUALIFYING)
    assert body["cta"]


def test_commitment_after_tick_executes_artifact(client, dentist_category, seed_merchants, seed_triggers):
    merchant = seed_merchants[0]
    trigger = seed_triggers[2]
    push_category(client, dentist_category)
    push_merchant(client, merchant)
    push_trigger(client, trigger)
    actions = tick(client, [trigger["id"]])["actions"]
    conversation_id = actions[0]["conversation_id"]
    body = reply(client, conversation_id, merchant["merchant_id"], "Ok lets do it", turn=2)
    assert body["action"] == "send"
    lowered = body["body"].lower()
    assert "done" in lowered
    assert not any(w in lowered for w in QUALIFYING)


def test_hostile_opt_out_ends_and_suppresses(client, dentist_category, seed_merchants, seed_triggers):
    merchant = seed_merchants[0]
    trigger = seed_triggers[2]
    push_category(client, dentist_category)
    push_merchant(client, merchant)
    push_trigger(client, trigger)
    body = reply(client, "conv_hostile", merchant["merchant_id"], "Stop messaging me. This is useless spam.", turn=2)
    assert body["action"] == "end"
    state = client.app.state.vera
    assert state.engagements.is_opted_out(merchant["merchant_id"]) is True
    assert tick(client, [trigger["id"]])["actions"] == []


def test_auto_reply_sequence_send_wait_end(client):
    results = []
    for i in range(1, 5):
        results.append(reply(client, f"conv_auto_{i}", "m_001_test", CANNED, turn=i + 1))
    assert [r["action"] for r in results] == ["send", "wait", "end", "end"]


def test_verbatim_repetition_treated_as_auto_reply(client):
    message = "What is the price?"
    first = reply(client, "conv_rep_1", "m_001_test", message, turn=2)
    assert first["action"] == "send"
    second = reply(client, "conv_rep_2", "m_001_test", message, turn=2)
    assert second["action"] == "send"
    third = reply(client, "conv_rep_3", "m_001_test", message, turn=2)
    assert third["action"] == "send"
    fourth = reply(client, "conv_rep_4", "m_001_test", message, turn=2)
    assert fourth["action"] in ("wait", "end")


def test_question_gets_send(client):
    body = reply(client, "conv_q1", "m_001_test", "How much does the cleaning cost?", turn=2)
    assert body["action"] == "send"
    assert body["body"].strip()
    assert body["cta"]


def test_delay_waits_with_mapped_seconds(client):
    body = reply(client, "conv_d1", "m_001_test", "Call me next week", turn=2)
    assert body["action"] == "wait"
    assert body["wait_seconds"] == 604800


def test_delay_tomorrow(client):
    body = reply(client, "conv_d2", "m_001_test", "I am busy, ping me tomorrow", turn=2)
    assert body["action"] == "wait"
    assert body["wait_seconds"] == 86400


def test_objection_then_wait_on_repeat(client):
    first = reply(client, "conv_obj", "m_001_test", "This is too expensive", turn=2)
    assert first["action"] == "send"
    second = reply(client, "conv_obj", "m_001_test", "Still too expensive for me", turn=3)
    assert second["action"] == "wait"


def test_reject_hard_ends(client):
    body = reply(client, "conv_rj", "m_001_test", "No thanks, not interested", turn=2)
    assert body["action"] == "end"


def test_ended_conversation_is_idempotent(client):
    reply(client, "conv_end", "m_001_test", "No thanks, not interested", turn=2)
    again = reply(client, "conv_end", "m_001_test", "Wait, come back", turn=3)
    assert again["action"] == "end"


def test_turn_cap_ends(client):
    body = reply(client, "conv_turn", "m_001_test", "Sounds good", turn=5)
    assert body["action"] == "end"


def test_opt_out_persists_for_merchant(client):
    reply(client, "conv_opt", "m_001_test", "Stop messaging me please", turn=2)
    later = reply(client, "conv_later", "m_001_test", "Ok lets do it", turn=2)
    assert later["action"] == "end"


def test_unknown_conversation_creates_state(client):
    reply(client, "conv_new_state", "m_001_test", "Ok lets do it", turn=2)
    conversation = client.app.state.vera.conversations.get("conv_new_state")
    assert conversation is not None
    assert conversation.merchant_id == "m_001_test"


def test_reply_on_tick_conversation_resolves_context(client, dentist_category, seed_merchants, seed_triggers):
    merchant = seed_merchants[0]
    trigger = seed_triggers[2]
    push_category(client, dentist_category)
    push_merchant(client, merchant)
    push_trigger(client, trigger)
    actions = tick(client, [trigger["id"]])["actions"]
    conversation_id = actions[0]["conversation_id"]
    body = reply(client, conversation_id, merchant["merchant_id"], "How much does the cleaning cost?", turn=2)
    assert body["action"] == "send"
    assert body["body"]


def test_reply_deterministic(client_factory):
    outputs = []
    for client in client_factory():
        outputs.append(
            [
                reply(client, "conv_i1", "m_001_test", "Ok lets do it. Whats next?", turn=2),
                reply(client, "conv_i2", "m_001_test", CANNED, turn=2),
                reply(client, "conv_i3", "m_001_test", CANNED, turn=2),
            ]
        )
    assert outputs[0] == outputs[1]


def test_invalid_from_role_rejected(client):
    response = client.post(
        "/v1/reply",
        json={
            "conversation_id": "conv_bad_role",
            "merchant_id": "m_001_test",
            "customer_id": None,
            "from_role": "system",
            "message": "hello",
            "received_at": "2026-09-25T10:06:00Z",
            "turn_number": 2,
        },
    )
    assert response.status_code == 400
    assert response.json()["reason"] == "invalid_from_role"


def test_empty_message_rejected(client):
    response = client.post(
        "/v1/reply",
        json={
            "conversation_id": "conv_empty",
            "merchant_id": "m_001_test",
            "customer_id": None,
            "from_role": "merchant",
            "message": "   ",
            "received_at": "2026-09-25T10:06:00Z",
            "turn_number": 2,
        },
    )
    assert response.status_code == 400
