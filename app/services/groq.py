import json
import time
import urllib.error
import urllib.request
from typing import Any


class GroqClient:
    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str = "https://api.groq.com/openai/v1",
        timeout_seconds: float = 6.0,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.last_error: str = ""
        self._cooldown_until = 0.0

    def complete_json(self, system: str, user: str, temperature: float = 0.0) -> dict[str, Any]:
        self.last_error = ""
        if time.monotonic() < self._cooldown_until:
            self.last_error = "rate_limit_cooldown"
            return {}
        if not self.api_key:
            self.last_error = "missing_api_key"
            return {}
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps(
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
            ).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
                # Cloudflare in front of api.groq.com blocks the default
                # "Python-urllib/x.y" User-Agent (HTTP 403, body "error code: 1010").
                "User-Agent": "vera-engagement-engine/1.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            self.last_error = f"http_{exc.code}"
            if exc.code == 429:
                self._cooldown_until = time.monotonic() + 60.0
            return {}
        except urllib.error.URLError as exc:
            self.last_error = "url_error"
            return {}
        except TimeoutError:
            self.last_error = "timeout"
            return {}
        except (json.JSONDecodeError, UnicodeDecodeError):
            self.last_error = "malformed_response"
            return {}
        except OSError as exc:
            self.last_error = "connection_error"
            return {}
        try:
            content = payload["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            self.last_error = "unexpected_payload_shape"
            return {}
        if not isinstance(content, str) or not content.strip():
            self.last_error = "empty_output"
            return {}
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError:
            self.last_error = "malformed_content"
            return {}
        if not isinstance(parsed, dict):
            self.last_error = "content_not_object"
            return {}
        return parsed
