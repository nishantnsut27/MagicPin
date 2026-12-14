import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    host: str
    port: int
    log_level: str
    environment: str
    groq_api_key: str = field(repr=False)
    groq_model: str
    groq_base_url: str
    groq_timeout_seconds: float
    groq_api_key_2: str = field(default="", repr=False)
    groq_api_key_3: str = field(default="", repr=False)
    groq_max_concurrency: int = 3
    openrouter_api_key: str = field(default="", repr=False)
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    jev_model: str = "typesafe/jev-router"
    jev_timeout_seconds: float = 2.5
    jev_enabled: bool = True
    team_name: str = "Nishant Raj"
    team_members: tuple = ("Nishant Raj",)
    model_label: str = "deterministic-decision-layer+groq"
    approach: str = ""
    contact_email: str = "nishant.raj.ug23@nsut.ac.in"
    app_version: str = "0.4.0"
    submitted_at: str = ""
    max_actions_per_tick: int = 20
    max_context_payload_bytes: int = 500 * 1024
    composer_backend: str = "fallback"

    @property
    def groq_api_keys(self) -> tuple[str, ...]:
        seen: set[str] = set()
        keys: list[str] = []
        for candidate in (self.groq_api_key, self.groq_api_key_2, self.groq_api_key_3):
            value = (candidate or "").strip()
            if value and value not in seen:
                seen.add(value)
                keys.append(value)
        return tuple(keys)

    def __post_init__(self) -> None:
        if self.composer_backend not in ("fallback", "groq"):
            raise ValueError("VERA_COMPOSER must be fallback or groq")
        if not 0 < self.groq_timeout_seconds <= 6:
            raise ValueError("GROQ_TIMEOUT_SECONDS must be between 0 and 6")
        if not 1 <= self.groq_max_concurrency <= 8:
            raise ValueError("GROQ_MAX_CONCURRENCY must be between 1 and 8")
        if not 0 < self.jev_timeout_seconds <= 6:
            raise ValueError("JEV_TIMEOUT_SECONDS must be between 0 and 6")
        if not 1 <= self.max_actions_per_tick <= 20:
            raise ValueError("VERA_MAX_ACTIONS_PER_TICK must be between 1 and 20")
        if not 1 <= self.max_context_payload_bytes <= 500 * 1024:
            raise ValueError("VERA_MAX_CONTEXT_BYTES exceeds the challenge limit")


def _load_env_file() -> None:
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if not env_path.exists():
        return
    try:
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value
    except OSError:
        pass


def _env(key: str, default: str) -> str:
    return os.environ.get(key, default)


def load_settings() -> Settings:
    _load_env_file()
    return Settings(
        host=_env("VERA_HOST", "0.0.0.0"),
        port=int(_env("PORT", _env("VERA_PORT", "8000"))),
        log_level=_env("VERA_LOG_LEVEL", "info"),
        environment=_env("VERA_ENV", "development"),
        groq_api_key=_env("GROQ_API_KEY", ""),
        groq_api_key_2=_env("GROQ_API_KEY_2", ""),
        groq_api_key_3=_env("GROQ_API_KEY_3", ""),
        groq_model=_env("GROQ_MODEL", "openai/gpt-oss-120b"),
        groq_base_url=_env("GROQ_BASE_URL", "https://api.groq.com/openai/v1"),
        groq_timeout_seconds=float(_env("GROQ_TIMEOUT_SECONDS", "6.0")),
        groq_max_concurrency=int(_env("GROQ_MAX_CONCURRENCY", "3")),
        openrouter_api_key=_env("OPENROUTER_API_KEY", ""),
        openrouter_base_url=_env("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"),
        jev_model=_env("JEV_MODEL", "typesafe/jev-router"),
        jev_timeout_seconds=float(_env("JEV_TIMEOUT_SECONDS", "2.5")),
        jev_enabled=_env("JEV_ENABLED", "true").strip().lower() in ("1", "true", "yes", "on"),
        team_name=_env("VERA_TEAM_NAME", "Nishant Raj"),
        team_members=tuple(x.strip() for x in _env("VERA_TEAM_MEMBERS", "Nishant Raj").split(",") if x.strip()),
        model_label=_env("VERA_MODEL_LABEL", "deterministic-decision-layer+groq"),
        approach=_env(
            "VERA_APPROACH",
            "Deterministic trigger and reply decision layer over pushed contexts; grounded fact selection with provenance; LLM used only for language realization.",
        ),
        contact_email=_env("VERA_CONTACT_EMAIL", "nishant.raj.ug23@nsut.ac.in"),
        app_version=_env("VERA_APP_VERSION", "0.4.0"),
        submitted_at=_env("VERA_SUBMITTED_AT", ""),
        max_actions_per_tick=int(_env("VERA_MAX_ACTIONS_PER_TICK", "20")),
        max_context_payload_bytes=int(_env("VERA_MAX_CONTEXT_BYTES", str(500 * 1024))),
        composer_backend=_env("VERA_COMPOSER", "fallback"),
    )
