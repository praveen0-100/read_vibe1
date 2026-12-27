"""Application settings, loaded from environment variables (prefix READVIBE_) or backend/.env."""
import os
from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent
ON_RENDER = bool(os.environ.get("RENDER"))  # Render sets this on every service


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BASE_DIR / ".env", env_prefix="READVIBE_", extra="ignore")

    app_name: str = "ReadVibe API"
    environment: str = "development"
    debug: bool = False

    database_url: str = f"sqlite:///{(BASE_DIR / 'data' / 'readvibe.db').as_posix()}"
    # Used only when READVIBE_DATABASE_URL contains nothing but the database password (see database._expand_bare_password):
    # the ReadVibe Supabase project's IPv4 session pooler, which is reachable from Render.
    db_host: str = "aws-0-us-west-1.pooler.supabase.com"
    db_port: int = 5432
    db_user: str = "readvibe.kbuqlibtndllrwewjnht"
    db_name: str = "postgres"
    storage_dir: Path = BASE_DIR / "data" / "storage"
    # Uploaded files are kept in an S3-compatible bucket (Supabase Storage, Cloudflare R2, ...) when all four are set; storage_dir is then
    # only a working copy. Without them files live in storage_dir alone, which hosts such as Render's free plan wipe on every restart.
    s3_endpoint_url: str | None = None
    s3_bucket: str | None = None
    s3_access_key_id: str | None = None
    s3_secret_access_key: str | None = None
    s3_region: str = "auto"  # R2: auto. Supabase: the project's region, e.g. us-west-1

    jwt_secret: str = "change-me-in-production-use-a-long-random-string"
    jwt_algorithm: str = "HS256"
    # Sign-in is a short access token plus a rotating refresh token tied to a revocable server-side session (see services/sessions.py).
    access_token_minutes: int = 15
    media_token_minutes: int = 6 * 60  # GET-only token for <audio>/<img> URLs that cannot send headers
    refresh_token_days: int = 30  # absolute life of a session
    session_idle_days: int = 14  # a session unused for this long needs a fresh sign-in
    max_sessions_per_user: int = 10
    refresh_grace_seconds: int = 15  # a retried refresh (lost response) within this window is not treated as token theft
    password_min_length: int = 10
    password_breach_check: bool = True  # k-anonymity lookup against Have I Been Pwned; sends only 5 hash characters, fails open
    login_ip_failures: int = 60  # failed sign-ins from one address per window before it is paused (kept high: proxies share addresses)
    login_ip_window_seconds: int = 600
    register_ip_per_hour: int = 20
    # A header holding the caller's address that the host's own edge sets and a caller cannot fake. Render sits behind Cloudflare, which
    # always overwrites CF-Connecting-IP. Leave unset anywhere else unless your proxy guarantees the same.
    client_ip_header: str | None = "cf-connecting-ip" if ON_RENDER else None
    trusted_proxy_hops: int = 0  # 0 = first X-Forwarded-For entry (legacy); N = the Nth entry from the right, set to your proxy depth

    # Account emails (password reset, address confirmation). Brevo sends over HTTPS, which also works on Render's free plan, where the
    # SMTP ports are blocked; SMTP is for other hosts. email_from must be a sender the service has verified.
    app_url: str = "https://readvibe-app.vercel.app" if ON_RENDER else "http://localhost:5173"  # where the links in emails lead
    email_from: str | None = None
    brevo_api_key: str | None = None
    smtp_host: str | None = None
    smtp_port: int = 587  # 465 = TLS from the start, anything else = STARTTLS
    smtp_user: str | None = None
    smtp_password: str | None = None
    email_to_log: bool = False  # local development only: write emails, links included, to the server log instead of sending them

    cors_origins: list[str] = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:4173",
        "http://127.0.0.1:4173",
    ]

    max_upload_mb: int = 5 * 1024  # 5 GB; uploads stream to disk in chunks
    ocr_max_pages: int = 400  # scanned PDFs: pages recognised per file (the Docker image lowers it: free servers are slow)
    ocr_languages: str = "eng+tam"  # Tesseract codes; ones that are not installed are left out
    metrics_token: str | None = None  # set to expose GET /api/metrics (Bearer token); unset = endpoint disabled
    login_max_failures: int = 5
    login_lockout_minutes: int = 15
    rate_limit_per_minute: int = 600
    ai_rate_limit_per_minute: int = 40

    # AI features use free, key-less public LLM endpoints by default (see services/llm.py) and fall back to the built-in
    # local NLP engine. Point these at any OpenAI-compatible service (Groq, OpenRouter, Ollama, …) to use it first.
    # Groq (https://console.groq.com) is the primary model for every AI feature when a key is set: summaries, explain, define / meaning,
    # chat, mind maps, quizzes, decks, overviews, translation and the Vibe agent. Put the key in backend/.env as READVIBE_GROQ_API_KEY
    # never in the repository. The free endpoints below stay as automatic fall-backs.
    groq_api_key: str | None = Field(default=None, validation_alias=AliasChoices("READVIBE_GROQ_API_KEY"))
    groq_model: str = Field(default="openai/gpt-oss-120b", validation_alias=AliasChoices("READVIBE_GROQ_MODEL"))
    groq_fast_model: str = Field(default="openai/gpt-oss-20b", validation_alias=AliasChoices("READVIBE_GROQ_FAST_MODEL"))  # short jobs: meanings, definitions
    groq_base_url: str = "https://api.groq.com/openai/v1"
    # Groq's free tier allows this many tokens per minute per model (prompt + output); the app sizes prompts and replies to fit. Raise it on a paid tier.
    groq_tpm_limit: int = Field(default=8000, validation_alias=AliasChoices("READVIBE_GROQ_TPM_LIMIT"))
    # Gemini (Google AI Studio) has a free API tier: a key from https://aistudio.google.com/apikey is all it needs.
    gemini_api_key: str | None = Field(default=None, validation_alias=AliasChoices("READVIBE_GEMINI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"))
    gemini_model: str = Field(default="gemini-2.5-flash", validation_alias=AliasChoices("READVIBE_GEMINI_MODEL"))
    gemini_fast_model: str = Field(default="gemini-2.5-flash-lite", validation_alias=AliasChoices("READVIBE_GEMINI_FAST_MODEL"))
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    # Claude and ChatGPT answer every AI feature too when their key is set (they bill the key's account; there is no free API tier):
    # Claude reuses READVIBE_ANTHROPIC_API_KEY (the Vibe agent's key), ChatGPT reuses READVIBE_OPENAI_API_KEY (also used for voices).
    claude_model: str = Field(default="claude-haiku-5-5", validation_alias=AliasChoices("READVIBE_CLAUDE_MODEL"))
    claude_text_enabled: bool = Field(default=True, validation_alias=AliasChoices("READVIBE_CLAUDE_TEXT"))
    claude_base_url: str = "https://api.anthropic.com/v1"
    openai_text_model: str = Field(default="gpt-4o-mini", validation_alias=AliasChoices("READVIBE_OPENAI_TEXT_MODEL"))
    openai_text_enabled: bool = Field(default=True, validation_alias=AliasChoices("READVIBE_OPENAI_TEXT"))
    openai_base_url: str = "https://api.openai.com/v1"
    llm_enabled: bool = True
    llm_base_url: str | None = None
    llm_api_key: str | None = None
    llm_model: str | None = None
    llm_timeout_seconds: float = 45.0

    # The "Vibe" agent (services/agent): it sticks to one primary model and only switches to a backup when that model
    # keeps failing. With an Anthropic key the primary is agent_model (tool use included) and the backup agent_model_backup;
    # without one it uses READVIBE_LLM_* / the free endpoints, and finally the local engine, so it always answers.
    agent_enabled: bool = True
    anthropic_api_key: str | None = None
    agent_model: str = "claude-sonnet-5-5"
    agent_model_backup: str | None = "claude-haiku-5-5"
    agent_max_steps: int = 4

    # Speech-to-text with NVIDIA Nemotron-3.5-Transcribe-30B-A4B (services/transcribe.py). The model is 34B parameters and needs a GPU
    # (one H100 80 GB for BF16), so ReadVibe does not run it itself: point this at an OpenAI-compatible server that serves it
    # (vLLM, as in the model card) or a hosted provider that offers it. Leave unset and transcription is switched off.
    transcribe_base_url: str | None = None
    transcribe_api_key: str | None = None
    transcribe_model: str = "nvidia/NVIDIA-Nemotron-3.5-Transcribe-30B-A4B"
    transcribe_max_mb: int = 60  # the request is streamed to the server, but keep clips a sensible size
    transcribe_timeout_seconds: float = 1800.0

    # Natural read-aloud voices: Microsoft neural voices (edge-tts) work with no key. The most human voices (services/human_voices.py)
    # take over by themselves when their key is set: Sarvam for Indian languages (https://dashboard.sarvam.ai), Gemini for all of them
    # (the Gemini key above; free tier) and Orpheus on Groq for English (the Groq key above, once its terms are accepted).
    human_voices: bool = True
    sarvam_api_key: str | None = Field(default=None, validation_alias=AliasChoices("READVIBE_SARVAM_API_KEY", "SARVAM_API_KEY"))
    sarvam_tts_model: str = "bulbul:v4-flash"
    gemini_tts_model: str = "gemini-3.8-flash-lite-tts"
    groq_tts_model: str = "canopylabs/orpheus-v1-english"
    # An OpenAI key unlocks its voices too.
    openai_api_key: str | None = None
    openai_tts_model: str = "gpt-4o-mini-tts"

    # Google sign-in: OAuth 2.0 "Web application" client ID from Google Cloud Console.
    # Leave unset to hide the Google button.
    google_client_id: str | None = None

    # External research providers (public APIs, no key required)
    research_timeout_seconds: float = 8.0
    research_online: bool = True
    semantic_scholar_api_key: str | None = None
    contact_email: str = "readvibe@example.com"
    # Free translation (MyMemory, no key): a real contact e-mail lifts the daily allowance from ~5,000 to ~50,000 characters.
    translate_email: str | None = None

    seed_demo_data: bool = True
    worker_threads: int = 4


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.storage_dir.mkdir(parents=True, exist_ok=True)
    if settings.database_url.startswith("sqlite:///"):
        Path(settings.database_url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
    return settings
