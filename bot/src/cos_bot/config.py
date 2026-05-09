"""Bot configuration — read from environment via pydantic-settings."""

from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../infra/.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ── Telegram ──
    tg_bot_token: str = Field(..., alias="TG_BOT_TOKEN", description="from @BotFather")
    allowed_tg_user_id: int = Field(..., alias="ALLOWED_TG_USER_ID")

    # ── Paperclip — board-token for MVP (Phase 2.x).
    # MVP uses BOARD-level token because agent-key scope was insufficient
    # for arbitrary-assignee issue creation. Audit log will show actor=board.
    # Revisit: switch back to a CEO agent-key once we resolve scope semantics.
    paperclip_url: str = Field("http://paperclip:3100", alias="PAPERCLIP_URL")
    paperclip_board_token: str = Field(..., alias="PAPERCLIP_BOARD_TOKEN")

    # ── Paperclip identity targets (for issue creation in P2.3) ──
    # Required env: company UUID and the CEO agent's UUID. No defaults — those
    # are deployment-specific and must be supplied via .env.
    paperclip_company_id: str = Field(..., alias="PAPERCLIP_COMPANY_ID")
    maya_agent_id: str = Field(..., alias="PAPERCLIP_MAYA_AGENT_ID")
    issue_prefix: str = Field("PER", alias="PAPERCLIP_ISSUE_PREFIX")
    paperclip_public_url: str = Field(..., alias="PAPERCLIP_PUBLIC_URL")

    # ── OpenAI (Whisper STT, P2.5) ──
    openai_api_key: str = Field("", alias="OPENAI_API_KEY")
    openai_whisper_model: str = Field("whisper-1", alias="OPENAI_WHISPER_MODEL")
    whisper_language: str = Field("ru", alias="WHISPER_LANGUAGE")
    # Max bytes accepted from TG before we reject voice. OpenAI Whisper hard
    # cap is 25 MB; we leave 1 MB headroom to account for ffmpeg overhead.
    voice_max_bytes: int = Field(24_000_000, alias="VOICE_MAX_BYTES")

    # ── Logging ──
    log_level: str = Field("INFO", alias="LOG_LEVEL")

    # ── /healthz server ──
    healthz_host: str = Field("0.0.0.0", alias="HEALTHZ_HOST")
    healthz_port: int = Field(8080, alias="HEALTHZ_PORT")

    # ── State (file-based, no DB for MVP) ──
    state_file: str = Field("/state/bot-state.json", alias="STATE_FILE")

    # ── Polling cadence (P2.4) ──
    paperclip_poll_interval_sec: int = Field(5, alias="PAPERCLIP_POLL_INTERVAL_SEC")

    @property
    def voice_enabled(self) -> bool:
        return bool(self.openai_api_key)
