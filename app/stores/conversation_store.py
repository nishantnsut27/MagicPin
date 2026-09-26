import re
import threading
from datetime import datetime, timedelta, timezone
from dataclasses import dataclass, field
from typing import Any, Optional

STATUS_ACTIVE = "active"
STATUS_WAITING = "waiting"
STATUS_ENDED = "ended"


@dataclass
class Conversation:
    conversation_id: str
    merchant_id: str
    customer_id: Optional[str]
    trigger_id: Optional[str]
    send_as: str
    status: str = STATUS_ACTIVE
    turns: list[dict[str, Any]] = field(default_factory=list)
    bot_bodies: list[str] = field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""
    meta: dict[str, Any] = field(default_factory=dict)

    def is_open(self) -> bool:
        return self.status in (STATUS_ACTIVE, STATUS_WAITING)


class ConversationStore:
    def __init__(self) -> None:
        self._data: dict[str, Conversation] = {}
        self._seq = 0
        self._lock = threading.Lock()

    def new_conversation_id(self, now_iso: str, merchant_id: str, kind: str) -> str:
        with self._lock:
            self._seq += 1
            seq = self._seq
        merchant_short = "".join((merchant_id or "unknown").split("_")[:2])
        kind_short = re.sub(r"[^a-z0-9]+", "_", (kind or "event").lower()).strip("_")[:24]
        day = (now_iso or "")[:10].replace("-", "")
        return f"conv_{seq:04d}_{merchant_short}_{kind_short}_{day}"

    def create(self, conversation: Conversation) -> Conversation:
        with self._lock:
            if conversation.conversation_id in self._data:
                raise ValueError("conversation already exists")
            self._data[conversation.conversation_id] = conversation
            return conversation

    def get(self, conversation_id: str) -> Optional[Conversation]:
        with self._lock:
            return self._data.get(conversation_id)

    def get_or_create(
        self,
        conversation_id: str,
        merchant_id: Optional[str],
        customer_id: Optional[str],
        trigger_id: Optional[str],
        send_as: str,
        timestamp: str,
    ) -> tuple[Conversation, bool]:
        with self._lock:
            existing = self._data.get(conversation_id)
            if existing is not None:
                return existing, False
            conversation = Conversation(
                conversation_id=conversation_id,
                merchant_id=merchant_id or "",
                customer_id=customer_id,
                trigger_id=trigger_id,
                send_as=send_as,
                status=STATUS_ACTIVE,
                created_at=timestamp,
                updated_at=timestamp,
            )
            self._data[conversation_id] = conversation
            return conversation, True

    def record_inbound(self, conversation: Conversation, from_role: str, message: str, timestamp: str) -> None:
        with self._lock:
            conversation.turns.append({"from": from_role, "message": message, "at": timestamp})
            conversation.updated_at = timestamp
            if conversation.status == STATUS_WAITING:
                conversation.status = STATUS_ACTIVE

    def record_outbound(self, conversation: Conversation, response: dict[str, Any], timestamp: str) -> None:
        with self._lock:
            action = response.get("action")
            conversation.turns.append({"from": "bot", "response": response, "at": timestamp})
            conversation.updated_at = timestamp
            if action == "send":
                body = response.get("body", "")
                if body:
                    conversation.bot_bodies.append(body)
                conversation.status = STATUS_ACTIVE
            elif action == "wait":
                conversation.status = STATUS_WAITING
                conversation.meta["last_wait_seconds"] = response.get("wait_seconds")
                try:
                    now = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
                    conversation.meta["wait_until"] = (now + timedelta(seconds=response.get("wait_seconds", 3600))).isoformat()
                except ValueError:
                    pass
            elif action == "end":
                conversation.status = STATUS_ENDED

    def set_meta(self, conversation: Conversation, key: str, value: Any) -> None:
        with self._lock:
            conversation.meta[key] = value

    def active_for_merchant(self, merchant_id: str, send_as: Optional[str] = None) -> Optional[Conversation]:
        with self._lock:
            for conversation in self._data.values():
                if conversation.merchant_id != merchant_id or not conversation.is_open():
                    continue
                if send_as is None or conversation.send_as == send_as:
                    return conversation
            return None

    def active_for_customer(self, merchant_id: str, customer_id: str) -> Optional[Conversation]:
        with self._lock:
            for conversation in self._data.values():
                if (
                    conversation.merchant_id == merchant_id
                    and conversation.customer_id == customer_id
                    and conversation.send_as == "merchant_on_behalf"
                    and conversation.is_open()
                ):
                    return conversation
            return None

    def count(self) -> int:
        with self._lock:
            return len(self._data)

    def expire_waits(self, timestamp: str) -> None:
        now = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        with self._lock:
            for conversation in self._data.values():
                until = conversation.meta.get("wait_until")
                if conversation.status == STATUS_WAITING and until and datetime.fromisoformat(until) <= now:
                    # A later trigger can start a new ID; consumed triggers remain suppressed.
                    conversation.status = STATUS_ENDED

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
            self._seq = 0
