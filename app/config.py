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
    team_name: str
    team_members: tuple
    model_label: str
    approach: str
    contact_email: str
    app_version: str
    submitted_at: str
    max_actions_per_tick: int
    max_context_payload_bytes: int
    composer_backend: str

    def __post_init__(self) -> None:
        if self.composer_backend not in ("fallback", "groq"):
            raise ValueError("VERA_COMPOSER must be fallback or groq")
        if not 0 < self.groq_timeout_seconds <= 6:
            raise ValueError("GROQ_TIMEOUT_SECONDS must be between 0 and 6")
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
        groq_model=_env("GROQ_MODEL", "openai/gpt-oss-120b"),
        groq_base_url=_env("GROQ_BASE_URL", "https://api.groq.com/openai/v1"),
        groq_timeout_seconds=float(_env("GROQ_TIMEOUT_SECONDS", "6.0")),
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
