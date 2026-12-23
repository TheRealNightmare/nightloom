"""Application settings, read from ``NIGHTLOOM_*`` environment variables."""

import hashlib
from functools import lru_cache
from typing import Literal, Self
from urllib.parse import unquote, urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["development", "test", "production"]
LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]

# The AI key-encryption secret's shortest length (its SHA-256 is the AES-256 key).
AI_SECRET_MIN_CHARS = 32


def split_urls(value: str) -> list[str]:
    """A comma-separated list of URLs, blanks dropped."""
    return [part.strip() for part in value.split(",") if part.strip()]


def normalize_base_url(url: str) -> str:
    """A base URL for comparison: lower-case scheme and host, no trailing slash."""
    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower()
    netloc = f"[{host}]" if ":" in host else host
    if parts.port is not None:
        netloc = f"{netloc}:{parts.port}"
    return f"{parts.scheme.lower()}://{netloc}{parts.path.rstrip('/')}"


# Marks the example secrets in .env.example and the built-in defaults.
PLACEHOLDER_MARKER = "change-me"
# Secret settings that must not keep a placeholder in production.
PLACEHOLDER_CHECKED_FIELDS = (
    "database_url",
    "neo4j_password",
    "valkey_url",
    "s3_access_key",
    "s3_secret_key",
)
# Checked the same way when set (it is optional).
PLACEHOLDER_OPTIONAL_FIELDS = ("ai_secret",)


class Settings(BaseSettings):
    """Runtime configuration for the API.

    The connection defaults point at the local stack's published ports on
    127.0.0.1 with the placeholder credentials from ``.env.example``, so the API
    and its unit tests run without any configuration. Passwords, keys and URLs
    that embed a password are ``SecretStr``: they never appear in ``repr()`` or
    logs; call ``.get_secret_value()`` only where the raw value is needed.
    """

    # hide_input_in_errors: a validation error must never echo a secret value.
    model_config = SettingsConfigDict(
        env_prefix="NIGHTLOOM_", extra="ignore", hide_input_in_errors=True
    )

    env: Environment = "development"
    log_level: LogLevel = "INFO"
    api_prefix: str = "/api/v1"

    # Send the session and CSRF cookies with the ``Secure`` attribute. Always on
    # in production; set it when a development deployment is served over HTTPS.
    cookie_secure: bool = False

    # --- PostgreSQL (SQLAlchemy URL with the asyncpg driver) ---
    database_url: SecretStr = SecretStr(
        "postgresql+asyncpg://nightloom:change-me-postgres-password@127.0.0.1:5432/nightloom"
    )

    # --- Neo4j ---
    neo4j_uri: str = "bolt://127.0.0.1:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: SecretStr = SecretStr("change-me-neo4j-password")

    # --- Valkey (Redis protocol) ---
    valkey_url: SecretStr = SecretStr("redis://:change-me-valkey-password@127.0.0.1:6379/0")

    # --- S3-compatible object storage ---
    s3_endpoint: str = "http://127.0.0.1:8333"
    s3_access_key: SecretStr = SecretStr("change-me-s3-access-key")
    s3_secret_key: SecretStr = SecretStr("change-me-s3-secret-key")
    s3_bucket: str = "nightloom-evidence"
    s3_region: str = "us-east-1"

    # Upper bound for each readiness check (seconds).
    dependency_timeout_seconds: float = Field(default=2.0, gt=0)

    # Password hashes (Argon2id, ~0.1 s of CPU each) allowed to run at the same
    # time; further sign-ins wait their turn without blocking other requests.
    password_hash_concurrency: int = Field(default=4, ge=1)

    # Queued or running Shuttle jobs one user may have at once (429 beyond).
    max_active_jobs_per_user: int = Field(default=5, ge=1)

    # --- Result cache (see nightloom_api.jobs.result_cache) ---
    # Who shares cached Shuttle results: each case on its own (default), the
    # whole instance, or nobody ("off").
    result_cache_scope: Literal["case", "instance", "off"] = "case"
    # Total size kept (least recently used entries go first), and the largest
    # single entry stored.
    result_cache_max_bytes: int = Field(default=512 * 1024 * 1024, ge=0)
    result_cache_max_entry_bytes: int = Field(default=5 * 1024 * 1024, ge=0)

    # --- AI providers (see nightloom_api.ai) ---
    # Encrypts users' AI API keys at rest (the AES-256 key is its SHA-256): at
    # least 32 random characters (`make secrets` writes 64 hex digits). Unset:
    # AI providers cannot be added. Changing it makes stored keys unreadable.
    ai_secret: SecretStr | None = None
    # Base URLs of local, OpenAI-compatible model servers users may add (Ollama,
    # LM Studio, vLLM), comma-separated, e.g. "http://ollama:11434/v1". Only
    # these may point at private addresses; any other provider must be a public
    # HTTPS address. Requests to them count as "local" for cases that allow only
    # local models.
    ai_local_urls: str = ""

    # --- webhooks (see nightloom_api.webhooks) ---
    # Nightloom's address as people open it (e.g. "https://nightloom.example.org"),
    # for links in webhook events; empty: the links are paths ("/cases/…").
    public_url: str = ""
    # Let case owners send webhooks to private addresses and plain HTTP (a
    # receiver on the same network, such as n8n). Off: public HTTPS only.
    webhooks_allow_private: bool = False

    # --- third-party Shuttles (see nightloom_api.shuttle_registry) ---
    # Where the worker reads the community Shuttle registry index from (https
    # only); empty: never fetched (an admin can still upload the file).
    shuttle_index_url: str = (
        "https://raw.githubusercontent.com/TheRealNightmare/nightloom/main/registry/index.json"
    )

    @field_validator("ai_secret", mode="before")
    @classmethod
    def _blank_ai_secret(cls, value: object) -> object:
        text = value.get_secret_value() if isinstance(value, SecretStr) else value
        return None if isinstance(text, str) and text.strip() == "" else value

    @field_validator("ai_secret")
    @classmethod
    def _check_ai_secret(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and len(value.get_secret_value().strip()) < AI_SECRET_MIN_CHARS:
            # Never echo the value.
            raise ValueError(
                f"NIGHTLOOM_AI_SECRET must be at least {AI_SECRET_MIN_CHARS} random characters "
                "(`make secrets` writes one)."
            )
        return value

    @field_validator("ai_local_urls")
    @classmethod
    def _check_ai_local_urls(cls, value: str) -> str:
        for url in split_urls(value):
            parts = urlsplit(url)
            if parts.scheme not in {"http", "https"} or not parts.hostname:
                raise ValueError(f"NIGHTLOOM_AI_LOCAL_URLS: {url!r} is not an http(s) URL.")
            if parts.username or parts.password or parts.query or parts.fragment:
                raise ValueError(
                    f"NIGHTLOOM_AI_LOCAL_URLS: {url!r} may not hold a user, query or fragment."
                )
        return value

    @field_validator("log_level", mode="before")
    @classmethod
    def _upper_log_level(cls, value: object) -> object:
        return value.upper() if isinstance(value, str) else value

    @model_validator(mode="after")
    def _no_placeholder_secrets_in_production(self) -> Self:
        """Refuse to start in production while a secret is still a ``change-me`` placeholder.

        The error names the environment variables, never their values.
        """
        if self.env != "production":
            return self
        offending = [
            f"NIGHTLOOM_{name.upper()}"
            for name in PLACEHOLDER_CHECKED_FIELDS + PLACEHOLDER_OPTIONAL_FIELDS
            if getattr(self, name) is not None
            and PLACEHOLDER_MARKER in getattr(self, name).get_secret_value()
        ]
        if offending:
            raise ValueError(
                "Refusing to start with NIGHTLOOM_ENV=production: "
                f"{', '.join(offending)} still contain{'s' if len(offending) == 1 else ''} "
                f"the placeholder '{PLACEHOLDER_MARKER}'. Set real secrets (see .env.example)."
            )
        return self

    @property
    def ai_local_base_urls(self) -> frozenset[str]:
        """The allowed local model servers' base URLs, normalized (:func:`normalize_base_url`)."""
        return frozenset(normalize_base_url(url) for url in split_urls(self.ai_local_urls))

    @property
    def ai_secret_bytes(self) -> bytes | None:
        """The AI key-encryption secret, decoded; None when AI providers are not set up."""
        if self.ai_secret is None:
            return None
        return hashlib.sha256(self.ai_secret.get_secret_value().strip().encode()).digest()

    @property
    def cookies_secure(self) -> bool:
        """Whether auth cookies get the ``Secure`` attribute."""
        return self.env == "production" or self.cookie_secure

    def secret_values(self) -> list[str]:
        """Every secret string in these settings, for redacting text before it is shown.

        Includes the passwords embedded in connection URLs (raw and
        percent-decoded) as well as the URLs themselves.
        """
        values: set[str] = {
            self.ai_secret.get_secret_value() if self.ai_secret else "",
            self.neo4j_password.get_secret_value(),
            self.s3_access_key.get_secret_value(),
            self.s3_secret_key.get_secret_value(),
        }
        for url in (self.database_url, self.valkey_url):
            raw = url.get_secret_value()
            values.add(raw)
            password = urlsplit(raw).password
            if password:
                values.update({password, unquote(password)})
        return [value for value in values if value]


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings (cached; use as a FastAPI dependency)."""
    return Settings()
