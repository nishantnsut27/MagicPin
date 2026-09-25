"""Targeted verification: customer-facing CTA override + salutation + yes-boundary fix.
Runs in fallback mode (deterministic, no Groq dependency)."""
from fastapi.testclient import TestClient

from app.config import load_settings
from app.main import create_app
from tests.conftest import (
    load_category,
    load_seed,
    push_category,
    push_customer,
    push_merchant,
    push_trigger,
    reply,
    tick,
)

settings = load_settings()
print(f"COMPOSER={settings.composer_backend}")
app = create_app(settings)
with TestClient(app) as client:
    state = app.state.vera
    categories = {slug: load_category(slug) for slug in ("dentists", "salons", "restaurants", "gyms", "pharmacies")}
    merchants = load_seed("merchants_seed.json")["merchants"]
    customers = load_seed("customers_seed.json")["customers"]
    triggers = load_seed("triggers_seed.json")["triggers"]

    # 1. Customer-facing customer_lapsed_hard (gyms) — audience-correct CTA expected
    trigger = next(t for t in triggers if t["kind"] == "customer_lapsed_hard")
    merchant = next(m for m in merchants if m["merchant_id"] == trigger["merchant_id"])
    customer = next(c for c in customers if c["customer_id"] == trigger["customer_id"])
    state.wipe()
    push_category(client, categories[merchant["category_slug"]])
    push_merchant(client, merchant)
    push_customer(client, customer)
    push_trigger(client, trigger)
    result = tick(client, [trigger["id"]])
    for action in result["actions"]:
        print(f"\n[{trigger['kind']}] send_as={action['send_as']} cta={action['cta']}")
        print(f"  BODY: {action['body']}")

    # 2. Salutation placeholder fix (restaurants trigger with owner present)
    trigger = next(t for t in triggers if t["kind"] == "competitor_opened")
    merchant = next(m for m in merchants if m["merchant_id"] == trigger["merchant_id"])
    state.wipe()
    push_category(client, categories[merchant["category_slug"]])
    push_merchant(client, merchant)
    push_trigger(client, trigger)
    result = tick(client, [trigger["id"]])
    for action in result["actions"]:
        print(f"\n[{trigger['kind']}] send_as={action['send_as']}")
        print(f"  BODY: {action['body']}")
        assert "{" not in action["body"], "RAW PLACEHOLDER LEAKED"

    # 3. Off-topic question no longer misrouted to commitment (yes-boundary fix)
    state.wipe()
    push_category(client, categories["restaurants"])
    push_merchant(client, next(m for m in merchants if m["category_slug"] == "restaurants"))
    response = reply(client, "conv_offtopic_check", merchants[0]["merchant_id"], "Who won the cricket match yesterday?", turn=2)
    print(f"\n[off-topic question] action={response['action']}")
    print(f"  BODY: {response.get('body', '')[:100]}")
    assert "Done — I've drafted" not in str(response.get("body", "")), "STILL MISROUTED TO COMMITMENT"
    print("\nALL TARGETED CHECKS PASS")
