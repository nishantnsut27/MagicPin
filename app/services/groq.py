from dataclasses import dataclass
from email.utils import parsedate_to_datetime
import json
import logging
import threading
import time
from typing import Any, Optional, Sequence
import urllib.error
import urllib.request

logger = logging.getLogger("vera.groq")

DEFAULT_429_COOLDOWN_SECONDS = 5.0
MAX_429_COOLDOWN_SECONDS = 60.0
DEFAULT_5XX_COOLDOWN_SECONDS = 2.0
CIRCUIT_FAILURE_THRESHOLD = 3
CIRCUIT_OPEN_SECONDS = 30.0
MIN_ATTEMPT_TIMEOUT_SECONDS = 0.25


def _parse_retry_after(value: Optional[str]) -> Optional[float]:
    if not value:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    try:
        seconds = float(raw)
        if seconds > 0:
            return min(MAX_429_COOLDOWN_SECONDS, max(1.0, seconds))
    except ValueError:
        pass
    try:
        target = parsedate_to_datetime(raw)
        delta = target.timestamp() - time.time()
        if delta > 0:
            return min(MAX_429_COOLDOWN_SECONDS, max(1.0, delta))
    except (TypeError, ValueError, OverflowError):
        pass
    return None


@dataclass
class KeyState:
    label: str
    api_key: str
    cooldown_until: float = 0.0
    circuit_open_until: float = 0.0
    consecutive_failures: int = 0
    total_requests: int = 0
    total_successes: int = 0
    total_failures: int = 0
    total_429s: int = 0
    last_error: str = ""
    last_latency_ms: float = 0.0

    def is_available(self, now: float) -> bool:
        return now >= self.cooldown_until and now >= self.circuit_open_until

    def status_dict(self, now: float) -> dict[str, Any]:
        return {
            "label": self.label,
            "available": self.is_available(now),
            "cooldown_remaining_s": round(max(0.0, self.cooldown_until - now), 2),
            "circuit_open_remaining_s": round(max(0.0, self.circuit_open_until - now), 2),
            "consecutive_failures": self.consecutive_failures,
            "total_requests": self.total_requests,
            "total_successes": self.total_successes,
            "total_failures": self.total_failures,
            "total_429s": self.total_429s,
            "last_error": self.last_error,
            "last_latency_ms": round(self.last_latency_ms, 1),
        }


class GroqClient:
    """OpenAI-compatible Groq client with sequential multi-key failover.

    Accepts either a single `api_key` (backward-compatible) or `api_keys`
    (Primary -> Secondary -> Tertiary). Credentials are never logged.
    """

    def __init__(
        self,
        api_key: str = "",
        model: str = "openai/gpt-oss-120b",
        base_url: str = "https://api.groq.com/openai/v1",
        timeout_seconds: float = 6.0,
        api_keys: Optional[Sequence[str]] = None,
        circuit_failure_threshold: int = CIRCUIT_FAILURE_THRESHOLD,
        circuit_open_seconds: float = CIRCUIT_OPEN_SECONDS,
    ) -> None:
        raw_keys: list[str] = []
        if api_keys:
            raw_keys.extend(api_keys)
        elif api_key:
            raw_keys.append(api_key)
        seen: set[str] = set()
        deduped: list[str] = []
        for candidate in raw_keys:
            cleaned = (candidate or "").strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                deduped.append(cleaned)

        self.api_key = deduped[0] if deduped else ""
        self._keys: list[KeyState] = [
            KeyState(label=f"groq_key_{idx + 1}", api_key=key)
            for idx, key in enumerate(deduped)
        ]
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = float(timeout_seconds)
        self.circuit_failure_threshold = max(1, int(circuit_failure_threshold))
        self.circuit_open_seconds = max(1.0, float(circuit_open_seconds))
        self.last_error: str = ""
        self.last_key_used: str = ""
        self.last_latency_ms: float = 0.0
        self._lock = threading.Lock()
        self._failover_count = 0

    def health_snapshot(self) -> dict[str, Any]:
        now = time.monotonic()
        with self._lock:
            return {
                "provider": "groq",
                "model": self.model,
                "configured_keys": len(self._keys),
                "available_keys": sum(1 for k in self._keys if k.is_available(now)),
                "failover_count": self._failover_count,
                "last_error": self.last_error,
                "last_key_used": self.last_key_used,
                "keys": [k.status_dict(now) for k in self._keys],
            }

    def _record_success(self, state: KeyState, latency_ms: float) -> None:
        with self._lock:
            state.total_successes += 1
            state.consecutive_failures = 0
            state.cooldown_until = 0.0
            state.circuit_open_until = 0.0
            state.last_error = ""
            state.last_latency_ms = latency_ms
            self.last_error = ""
            self.last_key_used = state.label
            self.last_latency_ms = latency_ms

    def _record_failure(
        self,
        state: KeyState,
        error: str,
        latency_ms: float,
        *,
        status_code: Optional[int] = None,
        retry_after: Optional[str] = None,
    ) -> None:
        now = time.monotonic()
        with self._lock:
            state.total_failures += 1
            state.consecutive_failures += 1
            state.last_error = error
            state.last_latency_ms = latency_ms
            self.last_error = error
            self.last_latency_ms = latency_ms

            if status_code == 429:
                state.total_429s += 1
                parsed = _parse_retry_after(retry_after)
                if parsed is not None:
                    cooldown = parsed
                else:
                    # Short exponential backoff capped below the old 60s freeze.
                    cooldown = min(
                        30.0,
                        DEFAULT_429_COOLDOWN_SECONDS * (2 ** min(state.consecutive_failures - 1, 3)),
                    )
                state.cooldown_until = max(state.cooldown_until, now + cooldown)
                logger.warning(
                    "groq_rate_limited key=%s cooldown_s=%.1f retry_after=%s",
                    state.label,
                    cooldown,
                    "header" if parsed is not None else "backoff",
                )
            elif status_code is not None and 500 <= status_code < 600:
                state.cooldown_until = max(state.cooldown_until, now + DEFAULT_5XX_COOLDOWN_SECONDS)
            elif error in ("timeout", "url_error", "connection_error"):
                state.cooldown_until = max(state.cooldown_until, now + DEFAULT_5XX_COOLDOWN_SECONDS)

            if state.consecutive_failures >= self.circuit_failure_threshold:
                state.circuit_open_until = max(state.circuit_open_until, now + self.circuit_open_seconds)
                logger.warning(
                    "groq_circuit_open key=%s failures=%d open_s=%.1f",
                    state.label,
                    state.consecutive_failures,
                    self.circuit_open_seconds,
                )

    def _call_single_key(
        self,
        state: KeyState,
        system: str,
        user: str,
        temperature: float,
        timeout: float,
    ) -> tuple[Optional[dict[str, Any]], bool, str, Optional[int], Optional[str], float]:
        """Returns (parsed_json_or_none, should_failover, error_code, http_status, retry_after, latency_ms)."""
        body_bytes = json.dumps(
            {
                "model": self.model,
                "temperature": temperature,
                "max_completion_tokens": 1024,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            }
        ).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=body_bytes,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {state.api_key}",
                # Cloudflare in front of api.groq.com blocks the default
                # "Python-urllib/x.y" User-Agent (HTTP 403, body "error code: 1010").
                "User-Agent": "vera-engagement-engine/1.0",
            },
            method="POST",
        )
        start = time.monotonic()
        with self._lock:
            state.total_requests += 1
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            latency_ms = (time.monotonic() - start) * 1000.0
            retry_after = exc.headers.get("Retry-After") if exc.headers else None
            should_failover = exc.code == 429 or 500 <= exc.code < 600 or exc.code in (401, 403)
            return None, should_failover, f"http_{exc.code}", exc.code, retry_after, latency_ms
        except urllib.error.URLError:
            latency_ms = (time.monotonic() - start) * 1000.0
            return None, True, "url_error", None, None, latency_ms
        except TimeoutError:
            latency_ms = (time.monotonic() - start) * 1000.0
            return None, True, "timeout", None, None, latency_ms
        except (json.JSONDecodeError, UnicodeDecodeError):
            latency_ms = (time.monotonic() - start) * 1000.0
            return None, False, "malformed_response", None, None, latency_ms
        except OSError:
            latency_ms = (time.monotonic() - start) * 1000.0
            return None, True, "connection_error", None, None, latency_ms

        latency_ms = (time.monotonic() - start) * 1000.0
        try:
            content = payload["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            return None, False, "unexpected_payload_shape", None, None, latency_ms
        if not isinstance(content, str) or not content.strip():
            return None, False, "empty_output", None, None, latency_ms
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError:
            return None, False, "malformed_content", None, None, latency_ms
        if not isinstance(parsed, dict):
            return None, False, "content_not_object", None, None, latency_ms
        return parsed, False, "", 200, None, latency_ms

    def complete_json(
        self,
        system: str,
        user: str,
        temperature: float = 0.0,
        deadline: Optional[float] = None,
    ) -> dict[str, Any]:
        with self._lock:
            self.last_error = ""
            keys_snapshot = list(self._keys)

        if not keys_snapshot:
            with self._lock:
                self.last_error = "missing_api_key"
            return {}

        now = time.monotonic()
        available = [state for state in keys_snapshot if state.is_available(now)]
        if not available:
            with self._lock:
                self.last_error = "rate_limit_cooldown"
            logger.info("groq_all_keys_cooling_down keys=%d", len(keys_snapshot))
            return {}

        last_err = ""
        for idx, state in enumerate(available):
            now = time.monotonic()
            remaining = (deadline - now) if deadline is not None else self.timeout_seconds
            if remaining < MIN_ATTEMPT_TIMEOUT_SECONDS:
                last_err = "deadline_exceeded"
                break
            # If failover keys remain, reserve a share of the budget so a slow
            # primary timeout does not starve secondary/tertiary attempts.
            keys_left = len(available) - idx
            if keys_left > 1 and deadline is not None:
                attempt_timeout = min(self.timeout_seconds, max(MIN_ATTEMPT_TIMEOUT_SECONDS, remaining * 0.6))
            else:
                attempt_timeout = min(self.timeout_seconds, remaining)

            if idx > 0:
                with self._lock:
                    self._failover_count += 1
                logger.info("groq_failover_attempt key=%s attempt=%d/%d", state.label, idx + 1, len(available))

            parsed, should_failover, err, status_code, retry_after, latency_ms = self._call_single_key(
                state, system, user, temperature, attempt_timeout
            )
            if parsed is not None:
                self._record_success(state, latency_ms)
                logger.info("groq_success key=%s latency_ms=%.1f", state.label, latency_ms)
                return parsed

            last_err = err
            self._record_failure(state, err, latency_ms, status_code=status_code, retry_after=retry_after)
            logger.warning(
                "groq_attempt_failed key=%s error=%s latency_ms=%.1f failover=%s",
                state.label,
                err,
                latency_ms,
                should_failover,
            )
            if not should_failover:
                break

        with self._lock:
            self.last_error = last_err or "all_keys_failed"
        return {}
