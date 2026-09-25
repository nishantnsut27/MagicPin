"""Phase 5 sanity: humanized fallback prose for representative trigger kinds."""
import io
import json
from dataclasses import replace

from fastapi.testclient import TestClient

from app.config import load_settings
from app.main import create_app
from tests.conftest import load_seed, load_category, push_category, push_merchant, push_trigger, tick

config = load_settings()
settings = replace(config, composer_backend="fallback")
print(f"CONFIG_COMPOSER={config.composer_backend} -> RUN={settings.composer_backend}")
app = create_app(settings)
with TestClient(app) as client:
    state = app.state.vera
    merchants = load_seed("merchants_seed.json")["merchants"]
    triggers = load_seed("triggers_seed.json")["triggers"]
    categories = {}
    for m in merchants:
        slug = m["category_slug"]
        if slug not in categories:
            categories[slug] = load_category(slug)
    kinds = ("perf_dip", "competitor_opened", "winback_eligible", "gbp_unverified", "supply_alert",
             "category_seasonal", "renewal_due", "milestone_reached", "review_theme_emerged",
             "customer_lapsed_hard", "wedding_package_followup", "trial_followup", "dormant_with_vera",
             "cde_opportunity", "curious_ask_due", "festival_upcoming", "recall_due")
    for kind in kinds:
        trigger = next(t for t in triggers if t["kind"] == kind)
        merchant = next(m for m in merchants if m["merchant_id"] == trigger["merchant_id"])
        state.wipe()
        push_category(client, categories[merchant["category_slug"]])
        push_merchant(client, merchant)
        push_trigger(client, trigger)
        result = tick(client, [trigger["id"]])
        for action in result.get("actions", []):
            print(f"\n[{kind}]")
            print(f"  BODY: {action['body']}")
            if "{" in action["body"]:
                print("  !!! RAW PLACEHOLDER LEAK")
