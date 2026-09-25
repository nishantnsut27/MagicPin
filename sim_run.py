import sys
import threading
import time

import uvicorn

import judge_simulator as js

from app.main import app


class DummyLLM:
    def name(self):
        return "none"

    def complete(self, prompt, system=""):
        return ""


def main() -> None:
    scenario = sys.argv[1] if len(sys.argv) > 1 else "all"
    config = uvicorn.Config(app, host="127.0.0.1", port=8000, log_level="warning")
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
    js.BOT_URL = "http://127.0.0.1:8000"
    judge = js.JudgeSimulator(DummyLLM())
    ok = judge.run(scenario)
    server.should_exit = True
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
