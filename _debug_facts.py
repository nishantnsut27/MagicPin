"""Debug: why do non-recall kinds produce no actions in the sanity harness?"""
from app.config import load_settings
from app.core.trigger_engine import _trigger_facts, _humans
from tests.conftest import load_seed

triggers = load_seed("triggers_seed.json")["triggers"]
for kind in ("perf_dip", "competitor_opened", "winback_eligible", "gbp_unverified", "supply_alert"):
    trigger = next(t for t in triggers if t["kind"] == kind)
    try:
        facts = _trigger_facts(trigger, kind)
        print(f"{kind}: facts={facts}")
    except Exception as e:
        print(f"{kind}: EXCEPTION {type(e).__name__}: {e}")
