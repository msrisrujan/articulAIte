"""Application settings.

All values come from environment variables prefixed ``ARTICULAITE_`` (see ``.env.example``).
Nothing here is a secret: the app runs on the user's own Claude plan sign-in, which
the unmodified Claude Code binary manages. The app never reads, stores or forwards
Claude credentials.
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class AgentRole(StrEnum):
    """Logical agent roles from spec section 6.1."""

    SESSION_PLANNER = "session_planner"
    INTERVIEWER = "interviewer"
    ARTICULATION_JUDGE = "articulation_judge"
    DOMAIN_JUDGE = "domain_judge"
    PRESENTATION_JUDGE = "presentation_judge"
    COACH = "coach"
    LEARNING_PLANNER = "learning_planner"
    SMOKE = "smoke"


class GatewayMode(StrEnum):
    """Which agent gateway the app uses.

    ``mock`` never calls a model and is the default so a fresh checkout works with
    no sign-in. ``sdk`` uses the Claude Agent SDK with the user's plan sign-in. ``api``
    calls a model API the user configured (``api_provider``).
    """

    MOCK = "mock"
    SDK = "sdk"
    API = "api"


class ApiProvider(StrEnum):
    """Which wire format the ``api`` gateway speaks."""

    ANTHROPIC = "anthropic"  # the Claude API (Messages)
    OPENAI_COMPATIBLE = "openai_compatible"  # OpenAI, OpenRouter, Ollama, LM Studio, vLLM, ...


# Where each provider is reached when no base URL is set.
DEFAULT_API_BASE_URL = {
    ApiProvider.ANTHROPIC: "https://api.anthropic.com",
    ApiProvider.OPENAI_COMPATIBLE: "https://api.openai.com/v1",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ARTICULAITE_", env_file=".env", extra="ignore")

    # Network: localhost only by default (spec section 11, 13).
    host: str = "127.0.0.1"
    port: int = 8765
    allowed_origins: list[str] = Field(
        default_factory=lambda: ["http://127.0.0.1:5173", "http://localhost:5173"]
    )

    # Data lives outside git; directories are created 0700.
    data_dir: Path = REPO_ROOT / "data"

    # `make start`: the backend also serves the built UI, so the app is one local
    # address. Off for `make dev`, where Vite serves the UI.
    serve_ui: bool = False
    ui_dir: Path = REPO_ROOT / "frontend" / "dist"

    gateway_mode: GatewayMode = GatewayMode.MOCK

    # Model per role. Empty string means "use the SDK default"; we never hardcode
    # guessed model names (spec section 6).
    model_default: str = ""
    # Lighter model for the interviewer and articulation judge (owner decision,
    # 2026-12-10); `sonnet` is Claude Code's own alias, so no model id is guessed here.
    model_overrides: dict[str, str] = Field(
        default_factory=lambda: {"interviewer": "sonnet", "articulation_judge": "sonnet"}
    )

    # The `api` gateway (ADR 0012). Nothing here is used in `mock` or `sdk` mode.
    api_provider: ApiProvider = ApiProvider.OPENAI_COMPATIBLE
    # Empty: the provider's public endpoint. For a local server, for example
    # http://127.0.0.1:11434/v1 (Ollama) or http://127.0.0.1:1234/v1 (LM Studio).
    api_base_url: str = ""
    # Optional. Without it the provider's own client looks for its usual variable
    # (ANTHROPIC_API_KEY or OPENAI_API_KEY); a local server usually needs none.
    api_key: SecretStr | None = None
    # The model every role uses unless `api_model_overrides` names another one.
    api_model: str = ""
    api_model_overrides: dict[str, str] = Field(default_factory=dict)
    # `json_schema` asks the provider to follow the answer's JSON schema. `json_object`
    # only asks for JSON and puts the schema in the instructions, for servers that reject
    # schemas. The app checks every answer against the full schema either way.
    api_structured_output: Literal["json_schema", "json_object"] = "json_schema"
    api_max_output: int = Field(default=8000, ge=256, le=128000)
    # Optional prices (US dollars per million tokens) so the usage caps can count real
    # cost. Unset: the cost is unknown and each call keeps its whole reservation.
    api_input_usd_per_mtok: float | None = Field(default=None, ge=0)
    api_output_usd_per_mtok: float | None = Field(default=None, ge=0)

    # Per-call limits passed to the SDK.
    max_turns_default: int = 4
    call_timeout_s: float = 180.0

    # Usage caps. Under Max plan sign-in these are usage guards measured with the
    # SDK's cost *estimate*, not spending limits (see docs/ADR/0002).
    # Defaults from the 2026-12-10 spike: ~$0.007-0.027 estimated per interviewer-sized
    # call on the default model, ~4 calls per answered turn. Revisit with real judges (1a).
    session_usage_cap_usd: float = 2.00
    daily_usage_cap_usd: float = 10.00
    per_call_reserve_usd: float = 0.10
    usage_warn_fraction: float = 0.80
    # Per-call budget by role (also the amount reserved before the call). Judges and
    # the coach read a whole answer plus the rubric, so they get more headroom.
    role_budgets_usd: dict[str, float] = Field(
        default_factory=lambda: {
            "domain_judge": 0.40,
            "articulation_judge": 0.25,
            "presentation_judge": 0.40,
            "coach": 0.40,
            "session_planner": 0.25,
        }
    )

    # Local speech-to-text (spec 5.2). Downloaded once with `make models`.
    # `fixture` is a stand-in recognizer for automated browser tests only.
    stt_provider: Literal["faster_whisper", "fixture"] = "faster_whisper"
    stt_model: str = "small.en"
    stt_compute_type: str = "int8"

    # Question playback uses the browser's speech voices (macOS system voices in Safari
    # and Chrome). These are preferences the UI reads; nothing is synthesized server-side.
    auto_read_questions: bool = False
    tts_voice: str = ""
    tts_rate: float = 1.0
    # Hands-free turns: the question is read, the microphone opens by itself and the
    # answer ends after this many seconds of silence. Browser-side only.
    # Voice for questions: "auto" uses the natural voice made on this computer (Kokoro,
    # `make voices`) when it is installed, else the browser's voices (ADR 0010).
    voice_engine: Literal["auto", "browser", "local"] = "auto"
    tts_kokoro_voice: str = "af_heart"
    # `fixture` makes short silent clips for automated browser tests only.
    tts_provider: Literal["kokoro", "fixture"] = "kokoro"
    hands_free: bool = False
    hands_free_pause_s: float = 3.0

    # Optional: delete recordings (not transcripts or scores) this many days after an
    # answer. None keeps them until you delete them.
    audio_retention_days: int | None = None

    @field_validator("usage_warn_fraction")
    @classmethod
    def _fraction(cls, v: float) -> float:
        if not 0 < v < 1:
            raise ValueError("usage_warn_fraction must be between 0 and 1")
        return v

    # Derived paths -----------------------------------------------------------
    @property
    def db_path(self) -> Path:
        return self.data_dir / "articulaite.sqlite3"

    @property
    def media_dir(self) -> Path:
        return self.data_dir / "media"

    @property
    def models_dir(self) -> Path:
        return self.data_dir / "models"

    @property
    def agent_sandbox_dir(self) -> Path:
        """Empty working directory for every SDK call (no project files, no CLAUDE.md)."""
        return self.data_dir / "agent-sandbox"

    @property
    def sdk_transcript_dir(self) -> Path:
        """App-owned folder the SDK's session transcripts are redirected to.

        Used only when ``isolate_sdk_config`` is on; see ADR 0002 for why login and
        transcript isolation interact.
        """
        return self.data_dir / "sdk-config"

    isolate_sdk_config: bool = False

    def budget_for(self, role: AgentRole) -> float:
        return self.role_budgets_usd.get(role.value, self.per_call_reserve_usd)

    def model_for(self, role: AgentRole) -> str | None:
        if self.gateway_mode is GatewayMode.API:
            name = self.api_model_overrides.get(role.value) or self.api_model
        else:
            name = self.model_overrides.get(role.value) or self.model_default
        return name or None

    def api_endpoint(self) -> str:
        """The base URL the `api` gateway calls."""
        return self.api_base_url.strip().rstrip("/") or DEFAULT_API_BASE_URL[self.api_provider]

    def api_host(self) -> str:
        """The host part of the endpoint, safe to show (a URL may carry a password)."""
        from urllib.parse import urlsplit

        parts = urlsplit(self.api_endpoint())
        host = parts.hostname or ""
        return f"{host}:{parts.port}" if parts.port else host

    def ensure_dirs(self) -> None:
        for d in (
            self.data_dir,
            self.media_dir,
            self.models_dir,
            self.agent_sandbox_dir,
            self.sdk_transcript_dir,
        ):
            d.mkdir(parents=True, exist_ok=True)
            try:
                d.chmod(0o700)
            except OSError:  # pragma: no cover - platform dependent
                pass


@lru_cache
def get_settings() -> Settings:
    return Settings()
