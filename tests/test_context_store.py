from app.stores.context_store import ContextStore


def make_payload(marker: str) -> dict:
    return {"slug": "dentists", "marker": marker}


def test_first_apply_accepted():
    store = ContextStore()
    accepted, current = store.apply("category", "dentists", 1, make_payload("a"), "2026-01-01T00:00:00Z")
    assert accepted is True
    assert current is None


def test_newer_version_replaces():
    store = ContextStore()
    store.apply("category", "dentists", 1, make_payload("a"), "2026-01-01T00:00:00Z")
    accepted, current = store.apply("category", "dentists", 2, make_payload("b"), "2026-01-01T01:00:00Z")
    assert accepted is True
    stored = store.get("category", "dentists")
    assert stored.version == 2
    assert stored.payload["marker"] == "b"
    assert stored.delivered_at == "2026-01-01T01:00:00Z"


def test_stale_version_rejected():
    store = ContextStore()
    store.apply("category", "dentists", 3, make_payload("c"), "2026-01-01T00:00:00Z")
    accepted, current = store.apply("category", "dentists", 2, make_payload("old"), "2026-01-01T01:00:00Z")
    assert accepted is False
    assert current == 3
    assert store.get("category", "dentists").payload["marker"] == "c"


def test_same_version_rejected():
    store = ContextStore()
    store.apply("category", "dentists", 1, make_payload("a"), "2026-01-01T00:00:00Z")
    accepted, current = store.apply("category", "dentists", 1, make_payload("dup"), "2026-01-01T02:00:00Z")
    assert accepted is False
    assert current == 1
    assert store.get("category", "dentists").payload["marker"] == "a"


def test_scopes_are_isolated():
    store = ContextStore()
    store.apply("category", "dentists", 1, {"kind": "category"}, "2026-01-01T00:00:00Z")
    store.apply("merchant", "dentists", 5, {"kind": "merchant"}, "2026-01-01T00:00:00Z")
    assert store.get("category", "dentists").version == 1
    assert store.get("merchant", "dentists").version == 5


def test_counts_and_clear():
    store = ContextStore()
    store.apply("category", "dentists", 1, {}, "t")
    store.apply("category", "salons", 1, {}, "t")
    store.apply("merchant", "m_001", 1, {}, "t")
    assert store.counts() == {"category": 2, "merchant": 1, "customer": 0, "trigger": 0}
    store.clear()
    assert store.counts() == {"category": 0, "merchant": 0, "customer": 0, "trigger": 0}


def test_entity_lookups():
    store = ContextStore()
    merchant = {"merchant_id": "m_001_x", "category_slug": "dentists"}
    customer = {"customer_id": "c_001", "merchant_id": "m_001_x"}
    trigger = {"id": "trg_1", "merchant_id": "m_001_x"}
    category = {"slug": "dentists"}
    store.apply("merchant", "m_001_x", 1, merchant, "t")
    store.apply("customer", "c_001", 1, customer, "t")
    store.apply("trigger", "trg_1", 1, trigger, "t")
    store.apply("category", "dentists", 1, category, "t")
    assert store.merchant("m_001_x") == merchant
    assert store.customer("c_001") == customer
    assert store.trigger("trg_1") == trigger
    assert store.category("dentists") == category
    assert store.category_for_merchant("m_001_x") == category
    assert store.category_for_merchant("m_missing") is None
    assert store.payload("trigger", "missing") is None
    assert store.version_of("trigger", "missing") is None
    assert store.ids_of_scope("category") == ["dentists"]
