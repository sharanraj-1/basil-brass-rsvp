"""Runtime configuration. Every secret comes from the environment; nothing is hardcoded."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

# Load backend/.env (or repo-root .env) if present. Real env vars always win.
_here = Path(__file__).resolve().parent.parent
for candidate in (_here / ".env", _here.parent / ".env"):
    if candidate.exists():
        load_dotenv(candidate, override=False)


def _bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    raw = os.getenv(name)
    try:
        return int(raw) if raw not in (None, "") else default
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    raw = os.getenv(name)
    try:
        return float(raw) if raw not in (None, "") else default
    except ValueError:
        return default


def _csv(name: str) -> list[str]:
    raw = os.getenv(name, "")
    return [x.strip().lower() for x in raw.split(",") if x.strip()]


@dataclass
class Settings:
    database_url: str = field(default_factory=lambda: os.getenv("DATABASE_URL", f"sqlite:///{(_here / 'basil_brass.db').as_posix()}"))

    # --- Email -------------------------------------------------------------
    # "mock": nothing leaves the machine; every outbound email is stored with status SIMULATED.
    # "live": SMTP send + IMAP inbox polling. Requires EMAIL_LIVE_ACKNOWLEDGED=true as a deliberate switch.
    email_mode: str = field(default_factory=lambda: os.getenv("EMAIL_MODE", "mock").strip().lower())
    email_live_acknowledged: bool = field(default_factory=lambda: _bool("EMAIL_LIVE_ACKNOWLEDGED"))
    email_from_address: str = field(default_factory=lambda: os.getenv("EMAIL_FROM_ADDRESS", ""))
    email_from_name: str = field(default_factory=lambda: os.getenv("EMAIL_FROM_NAME", "Basil & Brass Events"))
    smtp_host: str = field(default_factory=lambda: os.getenv("SMTP_HOST", ""))
    smtp_port: int = field(default_factory=lambda: _int("SMTP_PORT", 587))
    smtp_username: str = field(default_factory=lambda: os.getenv("SMTP_USERNAME", ""))
    smtp_password: str = field(default_factory=lambda: os.getenv("SMTP_PASSWORD", ""))
    smtp_use_ssl: bool = field(default_factory=lambda: _bool("SMTP_USE_SSL", False))
    imap_host: str = field(default_factory=lambda: os.getenv("IMAP_HOST", ""))
    imap_port: int = field(default_factory=lambda: _int("IMAP_PORT", 993))
    imap_username: str = field(default_factory=lambda: os.getenv("IMAP_USERNAME", ""))
    imap_password: str = field(default_factory=lambda: os.getenv("IMAP_PASSWORD", ""))
    imap_folder: str = field(default_factory=lambda: os.getenv("IMAP_FOLDER", "INBOX"))
    # "password": SMTP/IMAP username + app password. "oauth": Google sign-in (Connect Gmail in the app), no password stored.
    email_auth: str = field(default_factory=lambda: os.getenv("EMAIL_AUTH", "password").strip().lower())
    google_client_id: str = field(default_factory=lambda: os.getenv("GOOGLE_CLIENT_ID", ""))
    google_client_secret: str = field(default_factory=lambda: os.getenv("GOOGLE_CLIENT_SECRET", ""))
    oauth_redirect_url: str = field(default_factory=lambda: os.getenv("OAUTH_REDIRECT_URL", "http://localhost:8040/api/oauth/google/callback"))
    # Optional safety net for live mode: only these addresses/domains may receive mail.
    live_recipient_allowlist: list[str] = field(default_factory=lambda: _csv("LIVE_RECIPIENT_ALLOWLIST"))

    # --- AI interpreter -----------------------------------------------------
    # Which AI reads replies: "anthropic" (Claude) or "gemini" (Google). Default: whichever key is set.
    llm_provider: str = field(default_factory=lambda: (os.getenv("LLM_PROVIDER") or ("gemini" if os.getenv("GEMINI_API_KEY") and not os.getenv("ANTHROPIC_API_KEY") else "anthropic")).strip().lower())
    anthropic_api_key: str = field(default_factory=lambda: os.getenv("ANTHROPIC_API_KEY", ""))
    llm_model: str = field(default_factory=lambda: os.getenv("LLM_MODEL", "claude-opus-5-5"))
    gemini_api_key: str = field(default_factory=lambda: os.getenv("GEMINI_API_KEY", ""))
    gemini_model: str = field(default_factory=lambda: os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"))
    llm_effort: str = field(default_factory=lambda: os.getenv("LLM_EFFORT", "low"))
    llm_enabled: bool = field(default_factory=lambda: _bool("LLM_ENABLED", True))
    confidence_threshold: float = field(default_factory=lambda: _float("CONFIDENCE_THRESHOLD", 0.7))

    # --- Business policy ----------------------------------------------------
    max_plus_ones: int = field(default_factory=lambda: _int("MAX_PLUS_ONES", 10))
    max_reminders: int = 2  # fixed by the brief; not configurable on purpose

    # --- Worker -------------------------------------------------------------
    worker_interval_seconds: float = field(default_factory=lambda: _float("WORKER_INTERVAL_SECONDS", 5))
    run_worker_in_api: bool = field(default_factory=lambda: _bool("RUN_WORKER_IN_API", True))
    # Serverless hosting (Vercel): background work runs when /api/tick is called. A scheduler sends this secret.
    cron_secret: str = field(default_factory=lambda: os.getenv("CRON_SECRET", ""))
    send_max_attempts: int = field(default_factory=lambda: _int("SEND_MAX_ATTEMPTS", 5))
    stuck_sending_seconds: int = field(default_factory=lambda: _int("STUCK_SENDING_SECONDS", 300))

    # --- Security -----------------------------------------------------------
    # If set, every /api call needs "Authorization: Bearer <token>". Unset = open demo.
    app_access_token: str = field(default_factory=lambda: os.getenv("APP_ACCESS_TOKEN", ""))
    max_upload_bytes: int = field(default_factory=lambda: _int("MAX_UPLOAD_BYTES", 5 * 1024 * 1024))
    max_guest_rows: int = field(default_factory=lambda: _int("MAX_GUEST_ROWS", 2000))
    cors_origins: list[str] = field(default_factory=lambda: _csv("CORS_ORIGINS") or ["http://localhost:5173"])

    @property
    def live_email(self) -> bool:
        return self.email_mode == "live"

    @property
    def llm_available(self) -> bool:
        key = self.gemini_api_key if self.llm_provider == "gemini" else self.anthropic_api_key
        return self.llm_enabled and bool(key)

    @property
    def active_model(self) -> str:
        return self.gemini_model if self.llm_provider == "gemini" else self.llm_model

    def live_email_problems(self) -> list[str]:
        """What is missing before live email can run. Empty list = ready."""
        if not self.live_email:
            return []
        missing = []
        if not self.email_live_acknowledged:
            missing.append("EMAIL_LIVE_ACKNOWLEDGED=true (deliberate activation switch)")
        if self.email_auth == "oauth":
            # The connected account itself is checked at send time (it lives in the database).
            return missing + [n for n, v in [("GOOGLE_CLIENT_ID", self.google_client_id), ("GOOGLE_CLIENT_SECRET", self.google_client_secret)] if not v]
        for name, val in [
            ("EMAIL_FROM_ADDRESS", self.email_from_address),
            ("SMTP_HOST", self.smtp_host),
            ("SMTP_USERNAME", self.smtp_username),
            ("SMTP_PASSWORD", self.smtp_password),
            ("IMAP_HOST", self.imap_host),
            ("IMAP_USERNAME", self.imap_username),
            ("IMAP_PASSWORD", self.imap_password),
        ]:
            if not val:
                missing.append(name)
        return missing


settings = Settings()


def reload_settings() -> Settings:
    global settings
    settings = Settings()
    return settings
