"""The only place with changeable values. Secrets come from the environment and have no default."""

from __future__ import annotations

from functools import cached_property
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppClient(BaseModel):
    """One of our own apps. Only these can sign in for the apps' addresses; nothing can register one."""

    platform: str
    name: str
    redirect_urls: tuple[str, ...]
    system: str = ""  # as people call it; empty: the platform
    loopback: bool = False  # a program on a PC listens on a new port each time (RFC 8252 section 7.3)
    oldest_version: int = 1  # below this the app is asked to update


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="BC_", extra="ignore")

    # Deployment
    product_name: str = "Business Connector"
    maker_name: str = "MehZ Solution"
    terms_date: str = "24 December 2026"  # of the privacy and terms pages; change it with their text
    code_url: str = "https://github.com/Zahidulislam2222/business-connector"
    public_url: str = "http://localhost:8400"
    host: str = "127.0.0.1"
    port: int = 8400
    trusted_proxy: str = "127.0.0.1"
    release: str = "dev"
    log_level: str = "INFO"

    # Secrets
    secret_key: SecretStr = SecretStr("")  # Django signs with it; not needed to prepare the database
    database_url: SecretStr
    encryption_keys: SecretStr = SecretStr("")  # "id:base64-of-32-bytes", newest first, separated by commas
    google_client_id: str = ""
    google_client_secret: SecretStr = SecretStr("")
    hubspot_client_id: str = ""
    hubspot_client_secret: SecretStr = SecretStr("")

    # Provider addresses and versions
    google_authorize_url: str = "https://accounts.google.com/o/oauth2/v2/auth"
    google_exchange_url: str = "https://oauth2.googleapis.com/token"
    google_revoke_url: str = "https://oauth2.googleapis.com/revoke"
    google_calendar_url: str = "https://www.googleapis.com/calendar/v3"
    google_scope: str = "https://www.googleapis.com/auth/calendar.app.created"
    google_calendar_name: str = "Bookings (Business Connector)"
    hubspot_authorize_url: str = "https://app.hubspot.com/oauth/authorize"
    hubspot_exchange_url: str = "https://api.hubspot.com/oauth/2026-09/token"
    hubspot_objects_url: str = "https://api.hubapi.com/crm/objects/2026-09"
    hubspot_scope: str = "oauth crm.objects.contacts.read crm.objects.contacts.write"
    stripe_api_url: str = "https://api.stripe.com/v1"
    stripe_api_version: str = "2026-12-16.endive"
    # Keys an owner may paste. For Stripe a restricted key is better; both kinds work in test mode only.
    stripe_key_prefixes: tuple[str, ...] = ("rk_test_", "sk_test_")
    hubspot_key_prefixes: tuple[str, ...] = ("pat-",)

    # Who may connect as Claude
    claude_redirect_urls: tuple[str, ...] = (
        "https://claude.ai/api/mcp/auth_callback",
        "https://claude.com/api/mcp/auth_callback",
    )
    allow_loopback_clients: bool = True

    # Time limits (seconds) and sizes
    provider_timeout: float = 12.0
    provider_deadline: float = 25.0
    provider_max_bytes: int = 4_000_000
    provider_retry_wait: float = 0.5
    provider_retry_wait_max: float = 2.0
    provider_connections: int = 40
    approval_minutes: int = Field(default=30, ge=1, le=1440)
    max_waiting_requests: int = 20
    action_deadline: int = 60
    stuck_after: int = 90  # must be clearly longer than action_deadline
    recheck_every: int = 30
    access_token_minutes: int = 60
    refresh_token_days: int = 30
    refresh_reuse_grace: int = 15
    login_request_minutes: int = 10
    authorization_code_seconds: int = 60
    min_password: int = 12
    session_hours: int = 12
    session_idle_minutes: int = 60
    invite_hours: int = 72
    failed_logins_before_lock: int = 5
    lock_minutes: int = 15
    unused_client_days: int = 30
    max_body_bytes: int = 100_000
    api_body_bytes: int = 500_000  # a document with all its lines
    database_connections: int = 10

    # Requests allowed per minute
    login_rate: int = 10
    register_rate: int = 20
    page_rate: int = 240
    tool_rate: int = 120

    # Our own apps (phase 2)
    app_clients: dict[str, AppClient] = {
        "android": AppClient(
            platform="android",
            system="Android",
            name="Business Connector for Android",
            redirect_urls=("https://connect.mehzsolution.com/app/back",),
        ),
        "windows": AppClient(
            platform="windows",
            system="Windows",
            name="Business Connector for Windows",
            redirect_urls=("http://127.0.0.1/back",),
            loopback=True,
        ),
        "ios": AppClient(
            platform="ios",
            system="iPhone",
            name="Business Connector for iPhone",
            redirect_urls=("https://connect.mehzsolution.com/app/back",),
        ),
    }
    android_package: str = "com.mehzsolution.businessconnector"
    # Only for a debug build on a developer's computer: any app on a phone can take such an address for itself.
    android_debug_return: bool = False
    ios_debug_return: bool = False
    apps_released: bool = False  # the public pages say so until the apps can be installed
    android_fingerprints: tuple[str, ...] = ()  # SHA-256 of the signing certificates, for the Android App Link
    ios_bundle: str = "com.mehzsolution.businessconnector"
    ios_team: str = ""  # Apple's id of the team that signs the app; until then no iPhone app may use our addresses
    support_email: str = "zahidul@mehzsolution.com"
    app_token_minutes: int = 60
    app_refresh_days: int = 60
    app_rate: int = 300  # requests a minute for one device
    export_rate: int = 3
    proof_seconds: int = 300  # how far a device's clock may be off
    recovery_codes: int = 8

    # Records and documents
    customers_max: int = 20_000
    prices_max: int = 5_000
    document_lines_max: int = 100
    quote_valid_days: int = 30
    invoice_due_days: int = 14
    remind_quote_days: int = 5
    remind_invoice_days: int = 1
    number_jump_max: int = 500  # after a restore an owner may raise a counter by no more than this
    changes_page: int = 200
    command_key_days: int = 30
    purge_removed_days: int = 30
    purged_id_days: int = 365
    removal_wait_days: int = 7
    removal_log_days: int = 30

    # Files
    files_dir: Path = Path(".local/files")
    voice_max_bytes: int = 8_000_000
    voice_max_seconds: int = 300
    # The apps record speech with 32 to 64 kbit a second. A file that claims to be shorter than its size allows is
    # refused, and the money for it is set aside as if it were as long as its size allows.
    voice_kbit_most: int = 160
    voice_kbit_least: int = 24
    photo_max_bytes: int = 4_000_000
    photo_max_pixels: int = 25_000_000
    photos_per_note: int = 6
    uploads_at_once: int = 40  # receiving; each needs no more memory than one piece
    uploads_per_business: int = 3
    uploads_checked_at_once: int = 2  # looking into a whole photo or voice file takes memory
    upload_seconds: int = 300
    upload_pause_seconds: int = 20  # without a single new piece
    files_free_bytes_min: int = 2_000_000_000  # below this uploads pause
    voice_days_after_draft: int = 30
    voice_days_max: int = 90
    orphan_file_days: int = 14

    # Jobs
    job_tries: int = 3
    job_retry_seconds: int = 20
    job_stuck_seconds: int = 300
    jobs_at_once: int = 2
    job_poll_seconds: int = 15
    jobs_done_days: int = 7
    jobs_failed_days: int = 60

    # AI. Without the two keys the owner works by hand.
    ai_on: bool = True
    anthropic_key: SecretStr = SecretStr("")
    openrouter_key: SecretStr = SecretStr("")
    openrouter_url: str = "https://openrouter.ai/api/v1"
    speech_model: str = "mistralai/voxtral-mini-transcribe-3-1"
    speech_company: str = "Mistral AI, through OpenRouter"
    speech_dollars_per_hour: float = 0.21
    speech_language: str = "en"
    draft_model: str = "claude-haiku-5-5"
    draft_company: str = "Anthropic"
    draft_effort: str = "low"
    draft_max_tokens: int = 8_000
    draft_dollars_in: float = 0.10  # for a million tokens
    draft_dollars_out: float = 0.50
    draft_photos: bool = False
    ai_timeout: float = 60.0
    ai_dollars_per_month: float = 5.0  # for all businesses together
    ai_warn_at: float = 0.8
    ai_calls_per_day: int = 60  # for one business
    ai_calls_per_month: int = 600
    ai_seconds_per_day: int = 3_600
    ai_failures_before_pause: int = 5
    ai_pause_seconds: int = 300
    heard_max_characters: int = 8_000
    message_max_characters: int = 700

    # What tools return
    customer_results: int = 10
    note_results: int = 10
    note_characters: int = 1500
    booking_range_days: int = 62
    booking_min_minutes: int = 5
    booking_max_minutes: int = 720
    booking_ahead_days: int = 730
    provider_page_size: int = 100
    provider_max_pages: int = 5
    payment_days_max: int = 90
    list_results: int = 50

    @field_validator("public_url")
    @classmethod
    def _origin_only(cls, value: str) -> str:
        parts = urlsplit(value)
        local = parts.hostname in {"localhost", "127.0.0.1"}
        if parts.path or parts.query or parts.fragment or parts.username or not parts.hostname:
            raise ValueError("public_url must be an origin such as https://connect.example.com")
        if parts.scheme != "https" and not (local and parts.scheme == "http"):
            raise ValueError("public_url must use https")
        return value

    @model_validator(mode="after")
    def _check_after_the_end(self) -> Settings:
        if self.stuck_after < self.action_deadline + 15:
            raise ValueError("stuck_after must be at least 15 seconds longer than action_deadline")
        return self

    @cached_property
    def api_url(self) -> str:
        return self.public_url + "/api/v1"

    @cached_property
    def secure(self) -> bool:
        return self.public_url.startswith("https://")

    @cached_property
    def host_header(self) -> str:
        return urlsplit(self.public_url).netloc

    @cached_property
    def mcp_url(self) -> str:
        return self.public_url + "/mcp"

    def callback_url(self, provider: str) -> str:
        return f"{self.public_url}/connections/{provider}/callback"

    def action_url(self, action_id: object) -> str:
        return f"{self.public_url}/actions/{action_id}"
