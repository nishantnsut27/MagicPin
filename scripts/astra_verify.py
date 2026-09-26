"""Bounded local dataset verification, live samples and submission preflight.

Run from repository root: python -X utf8 scripts/astra_verify.py local|live|preflight
Never emits credentials. Live mode attempts at most five spaced requests.
"""
import argparse
from collections import Counter
from dataclasses import replace
import json
from pathlib import Path
import re
import statistics
import subprocess
import sys
import time
import tracemalloc

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient
from app.config import load_settings
from app.main import create_app
from app.core.validation import safe_public_text

NOW = "2026-04-26T10:05:00Z"


def dataset(expanded=False):
    root = ROOT / ("expanded" if expanded else "dataset")
    result = {"category": [json.loads(p.read_text(encoding="utf-8")) for p in sorted((root / "categories").glob("*.json"))]}
    for scope in ("merchant", "customer", "trigger"):
        if expanded:
            result[scope] = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((root / (scope + "s")).glob("*.json"))]
        else:
            result[scope] = json.loads((root / (scope + "s_seed.json")).read_text(encoding="utf-8"))[scope + "s"]
    return result


def load(client, data):
    timings = []
    for scope, items in data.items():
        key = {"category": "slug", "merchant": "merchant_id", "customer": "customer_id", "trigger": "id"}[scope]
        for item in items:
            start = time.perf_counter()
            result = client.post("/v1/context", json={"scope": scope, "context_id": item[key], "version": 1, "payload": item, "delivered_at": NOW})
            assert result.status_code == 200 and result.json()["accepted"], (scope, item[key], result.text)
            timings.append((time.perf_counter() - start) * 1000)
    return timings


def summary(values):
    return {"samples": len(values), "median_ms": round(statistics.median(values), 2), "max_ms": round(max(values), 2)}


def canonical(settings, data):
    pairs = json.loads((ROOT / "expanded/test_pairs.json").read_text(encoding="utf-8"))["pairs"]
    counts, suppressed = Counter(), []
    for pair in pairs:
        merchant = next(m for m in data["merchant"] if m["merchant_id"] == pair["merchant_id"])
        trigger = next(t for t in data["trigger"] if t["id"] == pair["trigger_id"])
        category = next(c for c in data["category"] if c["slug"] == merchant["category_slug"])
        customer = [c for c in data["customer"] if c["customer_id"] == pair.get("customer_id")]
        with TestClient(create_app(settings)) as client:
            load(client, {"category": [category], "merchant": [merchant], "customer": customer, "trigger": [trigger]})
            response = client.post("/v1/tick", json={"now": NOW, "available_triggers": [trigger["id"]]})
            assert response.status_code == 200
            batch = response.json()["actions"]
            assert len(batch) <= 1
            if batch:
                action = batch[0]
                assert action["merchant_id"] == pair["merchant_id"] and action["customer_id"] == pair.get("customer_id")
                assert safe_public_text(action["body"], category)
                counts[action["send_as"]] += 1
            else:
                suppressed.append(pair["test_id"])
    print(json.dumps({"canonical_pairs": len(pairs), "actions": dict(counts), "suppressed": suppressed, "contract_result": "PASS"}), flush=True)


def local():
    settings = replace(load_settings(), composer_backend="fallback")
    for expanded in (False, True):
        tracemalloc.start()
        with TestClient(create_app(settings)) as client:
            data = dataset(expanded)
            pushes = load(client, data)
            health = []
            for _ in range(100):
                start = time.perf_counter()
                assert client.get("/v1/healthz").status_code == 200
                health.append((time.perf_counter() - start) * 1000)
            tick_times, reply_times, actions, counts = [], [], [], Counter()
            tids = [t["id"] for t in data["trigger"]]
            for _ in range(len(tids) + 1):
                start = time.perf_counter()
                response = client.post("/v1/tick", json={"now": NOW, "available_triggers": tids})
                tick_times.append((time.perf_counter() - start) * 1000)
                assert response.status_code == 200
                batch = response.json()["actions"]
                assert len(batch) <= 20
                if not batch:
                    break
                for action in batch:
                    assert safe_public_text(action["body"])
                    assert action["template_params"] == [action["body"]]
                    assert not any(a["trigger_id"] == action["trigger_id"] for a in actions)
                    actions.append(action)
                    counts[action["send_as"]] += 1
                    start = time.perf_counter()
                    response = client.post("/v1/reply", json={"conversation_id": action["conversation_id"], "merchant_id": action["merchant_id"],
                        "customer_id": action["customer_id"], "from_role": "customer" if action["customer_id"] else "merchant", "message": "No thanks", "turn_number": 2})
                    assert response.status_code == 200 and response.json()["action"] == "end"
                    reply_times.append((time.perf_counter() - start) * 1000)
            state = client.app.state.vera
            unsent = []
            sent = {a["trigger_id"] for a in actions}
            for trigger in data["trigger"]:
                if trigger["id"] not in sent:
                    unsent.append({"kind": trigger["kind"], "scope": trigger.get("scope"), "id": trigger["id"]})
            memory = tracemalloc.get_traced_memory()
            assert actions and counts["vera"] and counts["merchant_on_behalf"]
            client.post("/v1/teardown")
            assert not any(client.get("/v1/healthz").json()["contexts_loaded"].values())
            print(json.dumps({"dataset": "expanded" if expanded else "seed", "loaded": {k: len(v) for k,v in data.items()}, "actions": dict(counts),
                "context": summary(pushes), "health": summary(health), "tick": summary(tick_times), "reply": summary(reply_times),
                "memory_current_peak_mib": [round(v/1024**2, 2) for v in memory], "unsent": unsent, "result": "PASS"}, ensure_ascii=False), flush=True)
        tracemalloc.stop()
        if expanded:
            canonical(settings, data)


def live():
    settings = replace(load_settings(), composer_backend="groq")
    if not settings.groq_api_key:
        print("UNVERIFIED: GROQ_API_KEY unavailable")
        return
    with TestClient(create_app(settings)) as client:
        data = dataset()
        load(client, data)
        state = client.app.state.vera
        # Distinct categories and both audiences, using actual seed decisions.
        kinds = ("research_digest", "wedding_package_followup", "active_planning_intent", "customer_lapsed_hard", "chronic_refill_due")
        for i, kind in enumerate(kinds):
            if i:
                time.sleep(12)
            trigger = next(t for t in data["trigger"] if t["kind"] == kind)
            start = time.perf_counter()
            response = client.post("/v1/tick", json={"now": NOW, "available_triggers": [trigger["id"]]})
            elapsed = time.perf_counter() - start
            assert response.status_code == 200
            composer = state.composer
            print(json.dumps({"kind": kind, "seconds": round(elapsed, 3), "model": settings.groq_model, "transport": composer.client.last_error or "ok",
                "metrics": dict(composer.metrics), "actions": [{"body": a["body"], "cta": a["cta"], "send_as": a["send_as"]} for a in response.json()["actions"]]}, ensure_ascii=False), flush=True)
            if composer.client.last_error in ("http_429", "rate_limit_cooldown"):
                print("Stopped live sampling after rate limit; no retries.")
                break


def preflight():
    settings = load_settings()
    def git(*args):
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, check=True).stdout
    tracked = git("ls-files", "-z").decode().split("\0")
    working = git("ls-files", "--cached", "--others", "--exclude-standard", "-z").decode().split("\0")
    # Match real-shaped tokens, not variable names, placeholders or test keys.
    pattern = re.compile(rb"gsk_[A-Za-z0-9]{30,}|sk-proj-[A-Za-z0-9_-]{30,}")
    secret = settings.groq_api_key.encode() if settings.groq_api_key else None
    findings = []
    for name in working:
        if name and (ROOT / name).is_file():
            content = (ROOT / name).read_bytes()
            if pattern.search(content) or (secret and secret in content):
                findings.append(name)
    history = git("log", "--all", "-p", "--format=")
    history_hit = bool(pattern.search(history) or (secret and secret in history))
    ignored = subprocess.run(["git", "check-ignore", "-q", ".env"], cwd=ROOT).returncode == 0
    assert not findings and not history_hit and ignored and ".env" not in tracked, "Secret scan failed; inspect privately"
    missing = []
    if not settings.team_members: missing.append("VERA_TEAM_MEMBERS")
    if not settings.contact_email or settings.contact_email.endswith("@example.com"): missing.append("VERA_CONTACT_EMAIL")
    if not settings.submitted_at: missing.append("VERA_SUBMITTED_AT")
    print(json.dumps({"tracked_files_scanned": len([n for n in tracked if n]), "working_files_scanned": len([n for n in working if n]), "secret_findings": findings, "history_secret_finding": history_hit,
        "env_ignored": ignored, "key_available": bool(secret), "metadata_missing": missing, "model": settings.groq_model,
        "public_deployment": "UNVERIFIED"}), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("local", "live", "preflight"))
    args = parser.parse_args()
    {"local": local, "live": live, "preflight": preflight}[args.mode]()
