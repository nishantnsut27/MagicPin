from app.core.validation import sanitize_action_dict, sanitize_reply, sanitize_tick_actions, strip_urls


def test_strip_urls():
    assert strip_urls("Visit https://example.com/x today") == "Visit today"
    assert strip_urls("see www.magicpin.in/deal now") == "see now"
    assert strip_urls("http://a.b no spaces") == "no spaces"
    assert strip_urls("clean text") == "clean text"


def test_sanitize_action_missing_fields():
    assert sanitize_action_dict({"conversation_id": "c", "merchant_id": "m"}) is None
    assert sanitize_action_dict(
        {
            "conversation_id": "c",
            "merchant_id": "m",
            "send_as": "vera",
            "body": "   ",
            "cta": "open_ended",
            "rationale": "r",
        }
    ) is None


def test_sanitize_action_url_in_body():
    action = {
        "conversation_id": "c",
        "merchant_id": "m",
        "send_as": "vera",
        "body": "Check https://example.com now",
        "cta": "weird_cta",
        "rationale": "r",
    }
    clean = sanitize_action_dict(action)
    assert clean is not None
    assert "https" not in clean["body"]
    assert clean["cta"] == "open_ended"


def test_sanitize_tick_actions_limit_and_duplicates():
    def make_action(i: int) -> dict:
        return {
            "conversation_id": f"conv_{i}",
            "merchant_id": f"m_{i}",
            "send_as": "vera",
            "body": f"message {i}",
            "cta": "binary_yes_no",
            "rationale": "r",
        }

    actions = [make_action(i) for i in range(25)]
    clean = sanitize_tick_actions(actions, 20)
    assert len(clean) == 20
    duplicate = [make_action(1), make_action(1), make_action(2)]
    clean = sanitize_tick_actions(duplicate, 20)
    assert len(clean) == 2


def test_sanitize_reply_send_with_url():
    result = sanitize_reply(
        {"action": "send", "body": "Go to https://example.com please", "cta": "binary_yes_no", "rationale": "r"}
    )
    assert result["action"] == "send"
    assert "https" not in result["body"]


def test_sanitize_reply_empty_send_downgrades_to_wait():
    result = sanitize_reply({"action": "send", "body": "  ", "cta": "binary_yes_no", "rationale": "r"})
    assert result["action"] == "wait"
    assert result["wait_seconds"] > 0


def test_sanitize_reply_wait_bounds():
    result = sanitize_reply({"action": "wait", "wait_seconds": -5, "rationale": "r"})
    assert result["wait_seconds"] >= 1
    result = sanitize_reply({"action": "wait", "wait_seconds": "abc", "rationale": "r"})
    assert result["wait_seconds"] == 3600


def test_sanitize_reply_unknown_action_becomes_end():
    result = sanitize_reply({"action": "explode", "rationale": "r"})
    assert result["action"] == "end"
