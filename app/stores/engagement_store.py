import re
import threading
import unicodedata
from dataclasses import dataclass, field
from typing import Optional

MAX_RECENT = 32


@dataclass
class MerchantEngagement:
    suppression_keys: set[str] = field(default_factory=set)
    trigger_ids_sent: set[str] = field(default_factory=set)
    opt_out: bool = False
    recent_inbound: list[str] = field(default_factory=list)
    inbound_counts: dict[str, int] = field(default_factory=dict)
    auto_reply_streak: int = 0
    recent_bodies: list[str] = field(default_factory=list)


def normalize_message(message: str) -> str:
    lowered = unicodedata.normalize("NFKC", message).casefold().strip()
    lowered = lowered.replace("'", "").replace("’", "")
    lowered = "".join(c if (c.isalnum() or c.isspace() or unicodedata.category(c).startswith("M")) else " " for c in lowered)
    return re.sub(r"\s+", " ", lowered).strip()


class EngagementStore:
    def __init__(self) -> None:
        self._merchants: dict[str, MerchantEngagement] = {}
        self._opted_out_customers: set[str] = set()
        self._lock = threading.Lock()

    def _merchant(self, merchant_id: str) -> MerchantEngagement:
        with self._lock:
            engagement = self._merchants.get(merchant_id)
            if engagement is None:
                engagement = MerchantEngagement()
                self._merchants[merchant_id] = engagement
            return engagement

    def is_suppressed(self, merchant_id: str, suppression_key: Optional[str], trigger_id: Optional[str]) -> bool:
        engagement = self._merchant(merchant_id)
        with self._lock:
            if trigger_id and trigger_id in engagement.trigger_ids_sent:
                return True
            if suppression_key and suppression_key in engagement.suppression_keys:
                return True
            return False

    def record_send(
        self,
        merchant_id: str,
        suppression_key: Optional[str],
        trigger_id: Optional[str],
        body: str,
    ) -> None:
        engagement = self._merchant(merchant_id)
        with self._lock:
            if suppression_key:
                engagement.suppression_keys.add(suppression_key)
            if trigger_id:
                engagement.trigger_ids_sent.add(trigger_id)
            engagement.recent_bodies.append(body)
            if len(engagement.recent_bodies) > MAX_RECENT:
                engagement.recent_bodies.pop(0)

    def body_seen_for_merchant(self, merchant_id: str, body: str) -> bool:
        engagement = self._merchant(merchant_id)
        with self._lock:
            return body in engagement.recent_bodies

    def opt_out_merchant(self, merchant_id: str) -> None:
        engagement = self._merchant(merchant_id)
        with self._lock:
            engagement.opt_out = True

    def opt_out_customer(self, customer_id: str) -> None:
        with self._lock:
            self._opted_out_customers.add(customer_id)

    def is_opted_out(self, merchant_id: str, customer_id: Optional[str] = None) -> bool:
        engagement = self._merchant(merchant_id)
        with self._lock:
            if engagement.opt_out:
                return True
            if customer_id and customer_id in self._opted_out_customers:
                return True
            return False

    def record_inbound(self, merchant_id: str, message: str) -> tuple[str, int]:
        normalized = normalize_message(message)
        engagement = self._merchant(merchant_id)
        with self._lock:
            count = engagement.inbound_counts.get(normalized, 0) + 1
            engagement.inbound_counts[normalized] = count
            engagement.recent_inbound.append(normalized)
            if len(engagement.recent_inbound) > MAX_RECENT:
                oldest = engagement.recent_inbound.pop(0)
                engagement.inbound_counts[oldest] -= 1
                if engagement.inbound_counts[oldest] == 0:
                    del engagement.inbound_counts[oldest]
        return normalized, count

    def bump_auto_reply(self, merchant_id: str) -> int:
        engagement = self._merchant(merchant_id)
        with self._lock:
            engagement.auto_reply_streak += 1
            return engagement.auto_reply_streak

    def reset_auto_reply(self, merchant_id: str) -> None:
        engagement = self._merchant(merchant_id)
        with self._lock:
            engagement.auto_reply_streak = 0

    def clear(self) -> None:
        with self._lock:
            self._merchants.clear()
            self._opted_out_customers.clear()
