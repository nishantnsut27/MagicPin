"""Reproducible HTTP harness around the unmodified supplied judge.

The scorer is deliberately offline; its heuristic scores are not quality evidence.
"""
import argparse
from dataclasses import replace
from datetime import datetime
import sys
import threading
import time

import uvicorn

import judge_simulator as js

from app.config import load_settings
from app.main import create_app

NOW = "2026-04-26T10:05:00Z"


class FixedClock(datetime):
    @classmethod
    def utcnow(cls):
        return cls(2026, 4, 26, 10, 5)


class LimitedClient:
    """At most five network attempts in a controlled simulator run."""
    def __init__(self, client):
        self.client = client
        self.calls = 0
        self.stopped = False
        self.model = client.model
        # The transport wrapper sleeps between requests before the composer
        # starts, so this class only enforces the hard total attempt limit.
        self.timeout_seconds = client.timeout_seconds

    def complete_json(self, *args, **kwargs):
        if self.stopped or self.calls >= 5:
            return {}
        self.calls += 1
        result = self.client.complete_json(*args, **kwargs)
        self.stopped = self.client.last_error in ("http_429", "rate_limit_cooldown")
        return result


class DummyLLM:
    def name(self):
        return "none"

    def complete(self, prompt, system=""):
        return ""


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", nargs="?", default="all")
    parser.add_argument("--backend", choices=("fallback", "groq"), default="fallback")
    parser.add_argument("--port", type=int, default=8017)
    args = parser.parse_args()
    settings = replace(load_settings(), composer_backend=args.backend)
    if args.backend == "groq" and not settings.groq_api_key:
        print("UNVERIFIED: GROQ_API_KEY unavailable")
        sys.exit(2)
    app = create_app(settings)
    if args.backend == "groq":
        app.state.vera.composer.client = LimitedClient(app.state.vera.composer.client)
    config = uvicorn.Config(app, host="127.0.0.1", port=args.port, log_level="warning", access_log=False)
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(50):
        if server.started:
            break
        time.sleep(0.2)
    if not server.started:
        print("SERVER FAILED TO START")
        sys.exit(2)
    js.BOT_URL = f"http://127.0.0.1:{args.port}"
    js.datetime = FixedClock
    failures = []
    original_fail = js.print_fail
    def record_failure(message):
        failures.append(message)
        original_fail(message)
    js.print_fail = record_failure
    class StrictClient(js.BotClient):
        def _request(self, method, path, timeout=30, body_dict=None):
            if args.backend == "groq" and path in ("/v1/tick", "/v1/reply"):
                time.sleep(12)
            data, err, latency = super()._request(method, path, timeout, body_dict)
            if err or not isinstance(data, dict) or data.get("accepted") is False:
                failures.append(f"{method} {path} failed")
            return data, err, latency
    class CompleteJudge(js.JudgeSimulator):
        def _warmup(self):
            if not super()._warmup():
                return False
            for cid, customer in self.dataset.customers.items():
                self.client.push_context("customer", cid, 1, customer)
            for mid, merchant in self.dataset.merchants.items():
                self.client.push_context("merchant", mid, 1, merchant)
            return not failures

        def _all(self):
            # Supplied "all" omits tick; include it before hostile opts out.
            return all(fn() for fn in (self._phase2_short, self._auto_reply, self._intent, self._hostile))
    try:
        print(f"Backend: {args.backend}; fixed clock: {NOW}; scoring: OFFLINE HEURISTIC ONLY")
        judge = CompleteJudge(DummyLLM())
        judge.client = StrictClient(js.BOT_URL)
        ok = judge.run(args.scenario) and not failures
        composer = app.state.vera.composer
        print("COMPOSER_METRICS:", dict(getattr(composer, "metrics", {})))
        if args.backend == "groq":
            print("LIVE_ATTEMPTS:", composer.client.calls)
            print("TRANSPORT_STATUS:", composer.client.client.last_error or "ok")
        print("HARNESS_RESULT:", "PASS" if ok else "FAIL")
    finally:
        server.should_exit = True
        thread.join(timeout=5)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
