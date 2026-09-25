import json
import sys
import time

from app.config import load_settings
from app.core.groq_composer import GroqComposer
from app.services.groq import GroqClient

from tests.test_groq_composer import base_trigger, make_decision
from tests.conftest import load_category, load_seed


def main() -> None:
    settings = load_settings()
    if not settings.groq_api_key:
        print("NO_GROQ_KEY")
        sys.exit(2)
    client = GroqClient(
        api_key=settings.groq_api_key,
        model=settings.groq_model,
        base_url=settings.groq_base_url,
        timeout_seconds=settings.groq_timeout_seconds,
    )
    composer = GroqComposer(client)
    merchant = load_seed("merchants_seed.json")["merchants"][0]
    category = load_category("dentists")
    decision = make_decision(merchant, base_trigger(), category)
    start = time.time()
    action = composer.compose_proactive(decision, "conv_smoke_proactive", "2026-04-26T10:00:00Z")
    elapsed = time.time() - start
    print("MODEL:", settings.groq_model)
    print("PROACTIVE_LATENCY_S:", round(elapsed, 2))
    print("PROACTIVE_BODY:", action["body"])
    print("PROACTIVE_RATIONALE:", action["rationale"])
    print("CLIENT_LAST_ERROR:", client.last_error or "none")


if __name__ == "__main__":
    main()
