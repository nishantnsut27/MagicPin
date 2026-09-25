"""Phase 4 inspection harness: drives the REAL app path (stores + trigger engine +
GroqComposer with live Groq) across all seed triggers and reply intents.
Prints every composed message for rubric evaluation. Never prints the API key."""
import sys
import time

from fastapi.testclient import TestClient

from app.config import load_settings
from app.main import create_app
from tests.conftest import (
    TEST_NOW,
    load_category,
    load_seed,
    push_category,
    push_customer,
    push_merchant,
    push_trigger,
    reply,
    tick,
)


def main() -> None:
    settings = load_settings()
    print(f"COMPOSER={settings.composer_backend} MODEL={settings.groq_model} TIMEOUT={settings.groq_timeout_seconds}s")
    if settings.composer_backend != "groq" or not settings.groq_api_key:
        print("NOT_IN_GROQ_MODE")
        sys.exit(2)
    app = create_app(settings)
    with TestClient(app) as client:
        state = app.state.vera

        # Wrap the real GroqClient to count live calls and measure latency.
        real_client = state.composer.client
        stats = {"calls": 0, "latency": 0.0, "errors": []}
        original = real_client.complete_json

        def counting(system, user, temperature=0.0):
            start = time.time()
            result = original(system, user, temperature)
            stats["calls"] += 1
            stats["latency"] += time.time() - start
            if real_client.last_error:
                stats["errors"].append(real_client.last_error)
            return result

        real_client.complete_json = counting

        categories = {slug: load_category(slug) for slug in ("dentists", "salons", "restaurants", "gyms", "pharmacies")}
        merchants = load_seed("merchants_seed.json")["merchants"]
        customers = load_seed("customers_seed.json")["customers"]
        triggers = load_seed("triggers_seed.json")["triggers"]
        customers_by_merchant = {}
        for c in customers:
            customers_by_merchant.setdefault(c["merchant_id"], []).append(c)

        print(f"\n=== PROACTIVE PATH: {len(triggers)} seed triggers, one fresh tick each ===")
        for trigger in triggers:
            state.wipe()
            kind = trigger["kind"]
            merchant_id = trigger["merchant_id"]
            merchant = next((m for m in merchants if m["merchant_id"] == merchant_id), None)
            if merchant is None:
                print(f"\n[{kind}] SKIP — merchant {merchant_id} not in seeds")
                continue
            category = categories[merchant["category_slug"]]
            push_category(client, category)
            push_merchant(client, merchant)
            customer = None
            if trigger.get("customer_id"):
                customer = next(
                    (c for c in customers_by_merchant.get(merchant_id, []) if c["customer_id"] == trigger["customer_id"]),
                    None,
                )
                if customer:
                    push_customer(client, customer)
            push_trigger(client, trigger)
            start = time.time()
            result = tick(client, [trigger["id"]])
            elapsed = time.time() - start
            actions = result.get("actions", [])
            if not actions:
                print(f"\n[{kind}] NO ACTION (suppressed/skipped) tick={elapsed:.2f}s")
                continue
            for action in actions:
                print(f"\n[{kind}] category={merchant['category_slug']} send_as={action['send_as']} "
                      f"cta={action['cta']} tick={elapsed:.2f}s")
                print(f"  merchant={merchant.get('identity', {}).get('name', merchant_id)} "
                      f"customer={action.get('customer_id') or '-'}")
                print(f"  BODY: {action['body']}")
                print(f"  RATIONALE: {action['rationale']}")

        print(f"\n=== REPLY PATH: intent spot checks (unknown conversation, like simulator) ===")
        state.wipe()
        merchant = merchants[0]
        category = categories[merchant["category_slug"]]
        push_category(client, category)
        push_merchant(client, merchant)
        cases = [
            ("conv_acc", "Ok lets do it. Whats next?", "acceptance/commitment"),
            ("conv_q", "How much does the cleaning cost?", "question"),
            ("conv_obj", "Too expensive for us right now.", "objection"),
            ("conv_delay", "Call me next week.", "delay"),
            ("conv_off", "Who won the cricket match yesterday?", "off-topic"),
            ("conv_reject", "Not interested, thanks.", "rejection"),
            ("conv_hostile", "Stop messaging me. This is useless spam.", "hostile/opt-out"),
        ]
        for conv_id, message, label in cases:
            start = time.time()
            response = reply(client, conv_id, merchant["merchant_id"], message, turn=2)
            elapsed = time.time() - start
            action = response.get("action")
            body = response.get("body", response.get("rationale", ""))
            print(f"\n[{label}] action={action} ({elapsed:.2f}s)")
            print(f"  BODY: {body}")

        # Auto-reply sequence: 3 identical canned messages
        print("\n=== AUTO-REPLY SEQUENCE (3 identical canned messages) ===")
        canned = "Thank you for contacting us! Our team will respond shortly."
        for i, turn in enumerate((2, 3, 4), start=1):
            response = reply(client, f"conv_auto_inspect", merchant["merchant_id"], canned, turn=turn)
            print(f"  turn {i}: action={response.get('action')} body={response.get('body', '')[:80]}")

        print(f"\n=== STATS: groq_calls={stats['calls']} total_latency={stats['latency']:.1f}s "
              f"avg={stats['latency'] / max(stats['calls'], 1):.2f}s errors={stats['errors'] or 'none'}")


if __name__ == "__main__":
    main()
