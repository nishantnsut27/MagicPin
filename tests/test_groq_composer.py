import json
import urllib.error
from typing import Any, Optional

import pytest

from app.config import Settings
from app.core.composer import FallbackComposer
from app.core.groq_composer import SYSTEM_PROMPT, GroqComposer
from app.core.trigger_engine import CTA_BY_KIND, FAMILY_BY_KIND, Decision, gather_facts
from app.core.validation import extract_numbers
from app.main import build_composer, create_app
from app.services.groq import GroqClient

from fastapi.testclient import TestClient

from tests.conftest import load_category, load_seed, push_category, push_merchant, push_trigger, reply, tick


class FakeGroqClient:
    def __init__(self, response: Optional[dict] = None, exc: Optional[Exception] = None) -> None:
        self.response = response
        self.exc = exc
        self.calls: list[dict[str, Any]] = []

    def complete_json(self, system: str, user: str, temperature: float = 0.0) -> dict[str, Any]:
        self.calls.append({"system": system, "user": user, "temperature": temperature})
        if self.exc is not None:
            raise self.exc
        return dict(self.response or {})


def groq_settings(settings: Settings, **overrides: Any) -> Settings:
    base = {**settings.__dict__, "composer_backend": "groq", "groq_api_key": "test-key"}
    base.update(overrides)
    return type(settings)(**base)


def make_decision(
    merchant: dict,
    trigger: dict,
    category: Optional[dict] = None,
    customer: Optional[dict] = None,
) -> Decision:
    kind = str(trigger.get("kind", "unknown"))
    facts = gather_facts(trigger, merchant, category, customer, kind)
    customer_id = (customer or {}).get("customer_id")
    scope = str(trigger.get("scope", "merchant"))
    return Decision(
        trigger=trigger,
        merchant=merchant,
        category=category,
        customer=customer,
        customer_context_present=customer is not None,
        customer_id=str(customer_id) if customer_id else None,
        kind=kind,
        family=FAMILY_BY_KIND.get(kind, "knowledge"),
        send_as="merchant_on_behalf" if (scope == "customer" and customer_id) else "vera",
        cta=CTA_BY_KIND.get(kind, "open_ended"),
        suppression_key=str(trigger.get("suppression_key") or "key"),
        facts=facts,
    )


def base_trigger(**payload_overrides: Any) -> dict:
    payload = {"service_due": "oral prophylaxis", "due_date": "2026-11-30", "last_service_date": "2026-05-01"}
    payload.update(payload_overrides)
    return {
        "id": "trg_test_recall",
        "scope": "merchant",
        "kind": "recall_due",
        "source": "internal",
        "merchant_id": "m_001_test",
        "customer_id": None,
        "payload": payload,
        "urgency": 4,
        "suppression_key": "recall_test_key",
        "expires_at": "2027-01-01T00:00:00Z",
    }


def groq_payload(body: str, rationale: str = "grounded message with one CTA") -> dict:
    return {"body": body, "rationale": rationale}


def test_missing_api_key_selects_fallback(settings: Settings):
    composer = build_composer(type(settings)(**{**settings.__dict__, "composer_backend": "groq", "groq_api_key": ""}))
    assert isinstance(composer, FallbackComposer)


def test_configured_key_selects_groq(settings: Settings):
    composer = build_composer(groq_settings(settings))
    assert isinstance(composer, GroqComposer)
    assert isinstance(composer.client, GroqClient)
    assert composer.client.api_key == "test-key"


def test_model_configurable(settings: Settings):
    composer = build_composer(groq_settings(settings, groq_model="model-alpha"))
    assert composer.client.model == "model-alpha"
    other = build_composer(groq_settings(settings, groq_model="model-beta"))
    assert other.client.model == "model-beta"


def test_groq_client_missing_key_short_circuits():
    client = GroqClient(api_key="", model="m")
    assert client.complete_json("s", "u") == {}
    assert client.last_error == "missing_api_key"


def test_groq_client_classifies_http_429(monkeypatch):
    client = GroqClient(api_key="k", model="m")

    def raise_429(request, timeout):
        raise urllib.error.HTTPError("http://groq", 429, "rate limited", None, None)

    monkeypatch.setattr("app.services.groq.urllib.request.urlopen", raise_429)
    assert client.complete_json("s", "u") == {}
    assert client.last_error == "http_429"


def test_groq_client_classifies_timeout(monkeypatch):
    client = GroqClient(api_key="k", model="m")

    def raise_timeout(request, timeout):
        raise TimeoutError()

    monkeypatch.setattr("app.services.groq.urllib.request.urlopen", raise_timeout)
    assert client.complete_json("s", "u") == {}
    assert client.last_error == "timeout"


def test_groq_client_classifies_malformed_content(monkeypatch):
    client = GroqClient(api_key="k", model="m")

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps({"choices": [{"message": {"content": "not json"}}]}).encode("utf-8")

    monkeypatch.setattr("app.services.groq.urllib.request.urlopen", lambda request, timeout: FakeResponse())
    assert client.complete_json("s", "u") == {}
    assert client.last_error == "malformed_content"


def test_groq_client_classifies_empty_output(monkeypatch):
    client = GroqClient(api_key="k", model="m")

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps({"choices": [{"message": {"content": "  "}}]}).encode("utf-8")

    monkeypatch.setattr("app.services.groq.urllib.request.urlopen", lambda request, timeout: FakeResponse())
    assert client.complete_json("s", "u") == {}
    assert client.last_error == "empty_output"


def test_valid_generation_used():
    composer = GroqComposer(FakeGroqClient(groq_payload("Dr. Meera, oral prophylaxis is due for Priya. Shall I book?")))
    decision = make_decision(load_seed("merchants_seed.json")["merchants"][0], base_trigger(), load_category("dentists"))
    action = composer.compose_proactive(decision, "conv_1", "2026-04-26T10:00:00Z")
    assert "oral prophylaxis is due" in action["body"]
    assert action["conversation_id"] == "conv_1"
    assert action["cta"] == decision.cta


def test_malformed_response_falls_back():
    composer = GroqComposer(FakeGroqClient({"body": 123, "rationale": 45}))
    decision = make_decision(load_seed("merchants_seed.json")["merchants"][0], base_trigger())
    action = composer.compose_proactive(decision, "conv_1", "now")
    assert action["body"]
    assert "body" not in [123]


def test_empty_response_falls_back():
    composer = GroqComposer(FakeGroqClient({}))
    decision = make_decision(load_seed("merchants_seed.json")["merchants"][0], base_trigger())
    action = composer.compose_proactive(decision, "conv_1", "now")
    assert action["body"].strip()


def test_client_exception_falls_back():
    composer = GroqComposer(FakeGroqClient(exc=TimeoutError()))
    decision = make_decision(load_seed("merchants_seed.json")["merchants"][0], base_trigger())
    action = composer.compose_proactive(decision, "conv_1", "now")
    assert action["body"].strip()


def test_leakage_rejected():
    composer = GroqComposer(FakeGroqClient(groq_payload("This simulator says you should book now.")))
    decision = make_decision(load_seed("merchants_seed.json")["merchants"][0], base_trigger(), load_category("dentists"))
    action = composer.compose_proactive(decision, "conv_1", "now")
    assert "simulator" not in action["body"].lower()


def test_overlong_body_rejected():
    composer = GroqComposer(FakeGroqClient(groq_payload("word " * 200)))
    decision = make_decision(load_seed("merchants_seed.json")["merchants"][0], base_trigger())
    action = composer.compose_proactive(decision, "conv_1", "now")
    assert len(action["body"]) <= 600


def test_supported_number_passes():
    composer = GroqComposer(FakeGroqClient(groq_payload("Your oral prophylaxis is due on 2026-11-30. Shall I book?")))
    decision = make_decision(load_seed("merchants_seed.json")["merchants"][0], base_trigger())
    action = composer.compose_proactive(decision, "conv_1", "now")
    assert "2026-11-30" in action["body"]


def test_unsupported_number_rejected():
    composer = GroqComposer(FakeGroqClient(groq_payload("Flat 499 rupees only, book now.")))
    decision = make_decision(load_seed("merchants_seed.json")["merchants"][0], base_trigger())
    action = composer.compose_proactive(decision, "conv_1", "now")
    assert "499" not in action["body"]


def test_no_numbers_without_claims_passes():
    composer = GroqComposer(FakeGroqClient(groq_payload("Quick check-in from the clinic side. Shall I share an update?")))
    decision = make_decision(load_seed("merchants_seed.json")["merchants"][0], base_trigger(payload={}))
    action = composer.compose_proactive(decision, "conv_1", "now")
    assert "Quick check-in" in action["body"]


def test_taboo_vocabulary_rejected():
    composer = GroqComposer(FakeGroqClient(groq_payload("This cleaning is guaranteed to be completely cure for you.")))
    decision = make_decision(load_seed("merchants_seed.json")["merchants"][0], base_trigger(), load_category("dentists"))
    action = composer.compose_proactive(decision, "conv_1", "now")
    lowered = action["body"].lower()
    assert "guaranteed" not in lowered


def test_allowed_vocabulary_passes():
    composer = GroqComposer(FakeGroqClient(groq_payload("Time for a fluoride varnish top-up for Priya. Shall I book?")))
    decision = make_decision(load_seed("merchants_seed.json")["merchants"][0], base_trigger(), load_category("dentists"))
    action = composer.compose_proactive(decision, "conv_1", "now")
    assert "fluoride varnish" in action["body"]


def test_brief_contains_merchant_personalization():
    fake = FakeGroqClient(groq_payload("Hello."))
    composer = GroqComposer(fake)
    merchant = load_seed("merchants_seed.json")["merchants"][0]
    decision = make_decision(merchant, base_trigger(), load_category("dentists"))
    composer.compose_proactive(decision, "conv_1", "now")
    brief = json.loads(fake.calls[0]["user"])
    owner = str(merchant["identity"]["owner_first_name"])
    assert brief["merchant"]["owner_first_name"] == owner
    assert brief["category"]["voice"]["vocab_taboo"]
    assert fake.calls[0]["system"] == SYSTEM_PROMPT
    assert fake.calls[0]["temperature"] == 0.0


def test_brief_handles_sparse_merchant():
    fake = FakeGroqClient(groq_payload("Hello from the clinic."))
    composer = GroqComposer(fake)
    merchant = {"merchant_id": "m_sparse", "category_slug": "dentists", "identity": {"name": "Sparse Clinic"}}
    decision = make_decision(merchant, base_trigger(), load_category("dentists"))
    action = composer.compose_proactive(decision, "conv_1", "now")
    brief = json.loads(fake.calls[0]["user"])
    assert "owner_first_name" not in brief["merchant"]
    assert brief["merchant"]["name"] == "Sparse Clinic"
    assert action["body"].strip()


def test_customer_brief_contains_language_and_consent():
    fake = FakeGroqClient(groq_payload("Hi Priya, quick reminder about your visit."))
    composer = GroqComposer(fake)
    merchant = load_seed("merchants_seed.json")["merchants"][0]
    customers = load_seed("customers_seed.json")["customers"]
    customer = next(c for c in customers if c["merchant_id"] == merchant["merchant_id"])
    trigger = base_trigger()
    trigger["scope"] = "customer"
    trigger["customer_id"] = customer["customer_id"]
    decision = make_decision(merchant, trigger, load_category("dentists"), customer)
    action = composer.compose_proactive(decision, "conv_1", "now")
    brief = json.loads(fake.calls[0]["user"])
    assert brief["customer"]["name"] == str(customer["identity"]["name"])
    assert brief["customer"]["consent_scopes"] == [str(s) for s in customer["consent"]["scope"]][:6]
    assert action["send_as"] == "merchant_on_behalf"
    assert action["customer_id"] == customer["customer_id"]


def test_reply_send_uses_generation():
    fake = FakeGroqClient(groq_payload("Done — sending the reminder to Priya now."))
    composer = GroqComposer(fake)
    from app.stores.conversation_store import Conversation

    conversation = Conversation(
        conversation_id="conv_reply_1",
        merchant_id="m_001_test",
        customer_id=None,
        trigger_id=None,
        send_as="vera",
        meta={"kind": "recall_due"},
    )
    response = composer.compose_reply("commitment", conversation, None, None, None, None, [], incoming_message="Ok lets do it")
    assert response["action"] == "send"
    assert "sending the reminder" in response["body"]


def test_reply_wait_end_skip_generation():
    fake = FakeGroqClient(groq_payload("should not be used"))
    composer = GroqComposer(fake)
    from app.stores.conversation_store import Conversation

    conversation = Conversation(conversation_id="c", merchant_id="m", customer_id=None, trigger_id=None, send_as="vera")
    wait = composer.compose_reply("opt_out", conversation, None, None, None, None, [])
    assert wait["action"] == "end"
    assert fake.calls == []
    auto_wait = composer.compose_reply("auto_reply", conversation, None, None, None, None, [], auto_reply_streak=2)
    assert auto_wait["action"] == "wait"
    assert fake.calls == []
    auto_end = composer.compose_reply("auto_reply", conversation, None, None, None, None, [], auto_reply_streak=3)
    assert auto_end["action"] == "end"
    assert fake.calls == []


def test_reply_generation_failure_falls_back():
    composer = GroqComposer(FakeGroqClient(exc=urllib.error.URLError("down")))
    from app.stores.conversation_store import Conversation

    conversation = Conversation(
        conversation_id="c2", merchant_id="m", customer_id=None, trigger_id=None, send_as="vera", meta={"kind": "recall_due"}
    )
    response = composer.compose_reply("commitment", conversation, None, None, None, None, [])
    assert response["action"] == "send"
    assert response["body"].strip()


def test_tick_uses_groq_generation(client, dentist_category, seed_merchants, seed_triggers):
    app = create_app(groq_settings(client.app.state.vera.settings))
    fake = FakeGroqClient(groq_payload("Dr. Meera, oral prophylaxis is due. Shall I book the opening?"))
    app.state.vera.composer.client = fake
    with TestClient(app) as groq_client:
        merchant = seed_merchants[0]
        trigger = seed_triggers[2]
        push_category(groq_client, dentist_category)
        push_merchant(groq_client, merchant)
        push_trigger(groq_client, trigger)
        result = tick(groq_client, [trigger["id"]])
        assert len(result["actions"]) == 1
        assert result["actions"][0]["body"] == "Dr. Meera, oral prophylaxis is due. Shall I book the opening?"
        assert len(fake.calls) == 1


def test_tick_falls_back_on_groq_failure(client, dentist_category, seed_merchants, seed_triggers):
    app = create_app(groq_settings(client.app.state.vera.settings))
    app.state.vera.composer.client = FakeGroqClient({})
    with TestClient(app) as groq_client:
        merchant = seed_merchants[0]
        trigger = seed_triggers[2]
        push_category(groq_client, dentist_category)
        push_merchant(groq_client, merchant)
        push_trigger(groq_client, trigger)
        result = tick(groq_client, [trigger["id"]])
        assert len(result["actions"]) == 1
        body = result["actions"][0]["body"]
        assert body.strip()
        assert body != "Dr. Meera, oral prophylaxis is due. Shall I book the opening?"


def test_reply_send_with_groq(client, settings, dentist_category, seed_merchants, seed_triggers):
    app = create_app(groq_settings(settings))
    fake = FakeGroqClient(groq_payload("Done — the reminder is queued. You will get a confirmation next."))
    app.state.vera.composer.client = fake
    with TestClient(app) as groq_client:
        push_merchant(groq_client, seed_merchants[0])
        body = reply(groq_client, "conv_groq_intent", seed_merchants[0]["merchant_id"], "Ok lets do it", turn=2)
        assert body["action"] == "send"
        assert "queued" in body["body"]
        assert len(fake.calls) == 1


def test_reply_wait_skips_generation(client, settings):
    app = create_app(groq_settings(settings))
    fake = FakeGroqClient(groq_payload("unused"))
    app.state.vera.composer.client = fake
    with TestClient(app) as groq_client:
        body = reply(groq_client, "conv_groq_delay", "m_001_test", "Call me next week", turn=2)
        assert body["action"] == "wait"
        assert fake.calls == []


def test_reply_end_skips_generation(client, settings):
    app = create_app(groq_settings(settings))
    fake = FakeGroqClient(groq_payload("unused"))
    app.state.vera.composer.client = fake
    with TestClient(app) as groq_client:
        body = reply(groq_client, "conv_groq_hostile", "m_001_test", "Stop messaging me. This is useless spam.", turn=2)
        assert body["action"] == "end"
        assert fake.calls == []


def test_auto_reply_generates_once_then_backs_off(client, settings):
    app = create_app(groq_settings(settings))
    fake = FakeGroqClient(groq_payload("No rush — just say go when you are free."))
    app.state.vera.composer.client = fake
    canned = "Thank you for contacting us! Our team will respond shortly."
    with TestClient(app) as groq_client:
        first = reply(groq_client, "conv_ar_1", "m_001_test", canned, turn=2)
        second = reply(groq_client, "conv_ar_2", "m_001_test", canned, turn=3)
        third = reply(groq_client, "conv_ar_3", "m_001_test", canned, turn=4)
        assert first["action"] == "send"
        assert second["action"] == "wait"
        assert third["action"] == "end"
        assert len(fake.calls) == 1


def test_extract_numbers_normalization():
    assert extract_numbers({"price": "₹1,299", "note": "12% drop"}) == {"1299", "12"}
    assert extract_numbers("no digits here") == set()
