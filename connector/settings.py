"""The only place with changeable values. Secrets come from the environment and have no default."""

from __future__ import annotations

from functools import cached_property
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="BC_", extra="ignore")

    # Deployment
    product_name: str = "Business Connector"
    maker_name: str = "MehZ Solution"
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
    database_connections: int = 10

    # Requests allowed per minute
    login_rate: int = 10
    register_rate: int = 20
    page_rate: int = 240
    tool_rate: int = 120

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
