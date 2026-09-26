import threading
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Optional


@dataclass
class StoredContext:
    scope: str
    context_id: str
    version: int
    payload: dict[str, Any]
    delivered_at: str


class ContextStore:
    def __init__(self) -> None:
        self._data: dict[tuple[str, str], StoredContext] = {}
        self._lock = threading.Lock()
        self._counts = {"category": 0, "merchant": 0, "customer": 0, "trigger": 0}

    def apply(
        self,
        scope: str,
        context_id: str,
        version: int,
        payload: dict[str, Any],
        delivered_at: str,
    ) -> tuple[bool, Optional[int]]:
        with self._lock:
            key = (scope, context_id)
            existing = self._data.get(key)
            if existing is not None:
                if version < existing.version:
                    return False, existing.version
                if version == existing.version:
                    return True, existing.version
            self._data[key] = StoredContext(
                scope=scope,
                context_id=context_id,
                version=version,
                payload=deepcopy(payload),
                delivered_at=delivered_at,
            )
            if existing is None and scope in self._counts:
                self._counts[scope] += 1
            return True, None

    def get(self, scope: str, context_id: str) -> Optional[StoredContext]:
        with self._lock:
            return deepcopy(self._data.get((scope, context_id)))

    def payload(self, scope: str, context_id: str) -> Optional[dict[str, Any]]:
        stored = self.get(scope, context_id)
        return stored.payload if stored else None

    def version_of(self, scope: str, context_id: str) -> Optional[int]:
        stored = self.get(scope, context_id)
        return stored.version if stored else None

    def merchant(self, merchant_id: str) -> Optional[dict[str, Any]]:
        return self.payload("merchant", merchant_id)

    def customer(self, customer_id: str) -> Optional[dict[str, Any]]:
        return self.payload("customer", customer_id)

    def trigger(self, trigger_id: str) -> Optional[dict[str, Any]]:
        return self.payload("trigger", trigger_id)

    def category(self, slug: str) -> Optional[dict[str, Any]]:
        return self.payload("category", slug)

    def category_for_merchant(self, merchant_id: str) -> Optional[dict[str, Any]]:
        merchant = self.merchant(merchant_id)
        if not merchant:
            return None
        return self.category(merchant.get("category_slug", ""))

    def counts(self) -> dict[str, int]:
        with self._lock:
            return dict(self._counts)

    def ids_of_scope(self, scope: str) -> list[str]:
        with self._lock:
            return [cid for (scope_, cid) in self._data if scope_ == scope]

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
            self._counts = dict.fromkeys(self._counts, 0)
