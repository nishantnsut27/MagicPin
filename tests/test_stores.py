from app.stores.conversation_store import Conversation, ConversationStore, STATUS_ACTIVE, STATUS_ENDED, STATUS_WAITING
from app.stores.engagement_store import EngagementStore, normalize_message


def make_conversation(cid: str = "conv_1") -> Conversation:
    return Conversation(
        conversation_id=cid,
        merchant_id="m_001_test",
        customer_id=None,
        trigger_id="trg_1",
        send_as="vera",
        created_at="2026-01-01T00:00:00Z",
        updated_at="2026-01-01T00:00:00Z",
    )


def test_conversation_create_and_get():
    store = ConversationStore()
    conversation = store.create(make_conversation())
    assert store.get("conv_1") is conversation
    assert store.get("missing") is None


def test_conversation_create_duplicate_raises():
    store = ConversationStore()
    store.create(make_conversation())
    try:
        store.create(make_conversation())
        assert False, "expected ValueError"
    except ValueError:
        pass


def test_get_or_create_existing_and_new():
    store = ConversationStore()
    store.create(make_conversation("conv_a"))
    conversation, created = store.get_or_create("conv_a", "m_001", None, None, "vera", "t")
    assert created is False
    assert conversation.merchant_id == "m_001_test"
    conversation, created = store.get_or_create("conv_b", None, None, None, "vera", "t")
    assert created is True
    assert conversation.merchant_id == ""
    assert conversation.status == STATUS_ACTIVE


def test_record_outbound_transitions():
    store = ConversationStore()
    conversation = store.create(make_conversation("conv_x"))
    store.record_outbound(conversation, {"action": "send", "body": "hello"}, "t1")
    assert conversation.status == STATUS_ACTIVE
    assert conversation.bot_bodies == ["hello"]
    store.record_outbound(conversation, {"action": "wait", "wait_seconds": 60}, "t2")
    assert conversation.status == STATUS_WAITING
    store.record_outbound(conversation, {"action": "end"}, "t3")
    assert conversation.status == STATUS_ENDED


def test_record_inbound_reactivates_waiting():
    store = ConversationStore()
    conversation = store.create(make_conversation("conv_w"))
    store.record_outbound(conversation, {"action": "wait", "wait_seconds": 60}, "t1")
    store.record_inbound(conversation, "merchant", "ok", "t2")
    assert conversation.status == STATUS_ACTIVE
    assert conversation.turns[-1] == {"from": "merchant", "message": "ok", "at": "t2"}


def test_active_for_merchant_and_customer():
    store = ConversationStore()
    assert store.active_for_merchant("m_001_test", "vera") is None
    store.create(make_conversation("conv_m"))
    assert store.active_for_merchant("m_001_test", "vera") is not None
    assert store.active_for_merchant("m_002_other", "vera") is None
    customer_conversation = make_conversation("conv_c")
    customer_conversation.send_as = "merchant_on_behalf"
    customer_conversation.customer_id = "c_1"
    store.create(customer_conversation)
    assert store.active_for_customer("m_001_test", "c_1") is not None
    assert store.active_for_customer("m_001_test", "c_2") is None


def test_new_conversation_id_unique_and_formatted():
    store = ConversationStore()
    ids = [store.new_conversation_id("2026-09-25T10:00:00Z", "m_001_drmeera_dentist_delhi", "recall_due") for _ in range(3)]
    assert len(set(ids)) == 3
    assert ids[0].startswith("conv_0001_m001_recall_due_20260925")


def test_conversation_count_and_clear():
    store = ConversationStore()
    store.create(make_conversation("conv_1"))
    store.create(make_conversation("conv_2"))
    assert store.count() == 2
    store.clear()
    assert store.count() == 0


def test_engagement_suppression_by_key_and_trigger():
    store = EngagementStore()
    assert store.is_suppressed("m1", "key1", "trg1") is False
    store.record_send("m1", "key1", "trg1", "body")
    assert store.is_suppressed("m1", "key1", None) is True
    assert store.is_suppressed("m1", None, "trg1") is True
    assert store.is_suppressed("m1", "key2", "trg2") is False
    assert store.is_suppressed("m2", "key1", "trg1") is False


def test_engagement_opt_out():
    store = EngagementStore()
    assert store.is_opted_out("m1") is False
    store.opt_out_merchant("m1")
    assert store.is_opted_out("m1") is True
    assert store.is_opted_out("m2") is False
    store.opt_out_customer("c1")
    assert store.is_opted_out("m2", "c1") is True


def test_inbound_counts():
    store = EngagementStore()
    normalized, count = store.record_inbound("m1", "Hello!  Price??")
    assert normalized == "hello price"
    assert count == 1
    _, count = store.record_inbound("m1", "hello   price")
    assert count == 2
    _, other = store.record_inbound("m1", "different message")
    assert other == 1


def test_auto_reply_streak():
    store = EngagementStore()
    assert store.bump_auto_reply("m1") == 1
    assert store.bump_auto_reply("m1") == 2
    store.reset_auto_reply("m1")
    assert store.bump_auto_reply("m1") == 1


def test_normalize_message():
    assert normalize_message("Hello, WORLD!!") == "hello world"
    assert normalize_message("  multiple   spaces  ") == "multiple spaces"
