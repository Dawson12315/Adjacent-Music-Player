import json
import logging
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)

# Written by the Postgres migration's cutover step, never by hand. It outranks
# DATABASE_URL so a migrated install keeps its database across restarts and
# image upgrades without anyone having to edit compose files. Deleting it
# falls the install back to whatever the environment says — that is the
# documented escape hatch if Postgres is ever unreachable.
RUNTIME_DATABASE_CONFIG_PATH = Path("data/database.json")

# Placeholder values that have shipped in examples or old defaults. Signing JWTs with
# any of these means anyone can forge an admin token, so refuse to boot with them.
_FORBIDDEN_SECRET_KEYS = {
    "CHANGE_ME",
    "make-this-a-long-random-secret",
}

# Words that only appear in a value somebody meant to replace. The exact-match
# list above missed the obvious near-misses — `PASTE_YOUR_GENERATED_SECRET_HERE`
# is exactly 32 characters, so it satisfied the length rule and booted a server
# whose admin tokens anyone reading the README could forge.
#
# Safe against false positives: the documented way to generate one is
# `openssl rand -hex 32`, whose output is only [0-9a-f] and cannot contain any
# of these. A passphrase that happens to contain one is a small cost against
# catching the case that actually happens.
_PLACEHOLDER_SECRET_MARKERS = (
    "paste",
    "your",
    "change",
    "replace",
    "example",
    "placeholder",
    "generated_secret",
    "secret_here",
    "todo",
    "xxxx",
)

_MIN_SECRET_KEY_LENGTH = 32


class Settings(BaseSettings):
    app_name: str = "Adjacent API"
    app_env: str = "development"
    debug: bool = False
    database_url: str = "sqlite:///./data/app.db"
    music_library_path: str = "/music"
    frontend_origin: str = "http://localhost:5173"

    # No default on purpose: every deployment must supply its own signing key.
    auth_secret_key: str
    auth_algorithm: str = "HS256"
    # How long a device stays signed in after it last used Adjacent. The
    # cookie renews itself on any request past half its life (see
    # middleware/session_refresh.py), so this is a limit on absence, not on
    # use. ACCESS_TOKEN_EXPIRE_MINUTES in the environment overrides it.
    access_token_expire_minutes: int = 60 * 24 * 30
    auth_cookie_name: str = "adjacent_access_token"

    # Whether the auth cookie carries the Secure flag. Self-hosted deployments
    # are usually plain HTTP on a LAN IP, where browsers refuse to send Secure
    # cookies at all — so this must be an explicit switch, not implied by
    # APP_ENV. Unset, it follows the environment (secure in production).
    # Set AUTH_COOKIE_SECURE=false for HTTP deployments, true behind TLS.
    auth_cookie_secure: bool | None = None

    # The secret that proves who is running the server, asked for when the
    # first admin account is made. Required for that: with it unset the
    # server starts and runs, but the first admin cannot be created (the
    # setup page says so, and the request answers 503). It used to be
    # optional, and an instance without one belonged to whoever reached its
    # setup page first. Not needed again once an admin exists.
    setup_token: str | None = None

    # How many sign-in requests one client address may make in a minute,
    # right password or wrong, before the rest are refused without the
    # account being looked up or a password hashed (services/rate_limit.py).
    # Password recovery is allowed half as many. Far past what a household
    # does; lower it for a server on the open internet if you like.
    login_requests_per_minute: int = 60

    # The transcode caches (HLS segments, mobile renditions) are bounded to
    # this many gigabytes across both; the least recently played entries are
    # evicted past it. Enforced after each new entry and nightly.
    stream_cache_budget_gb: float = 20.0

    # Below this much free space on the data volume, transcodes and uploads
    # are refused rather than fill the disk out from under the database.
    min_free_disk_gb: float = 2.0

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    @field_validator("auth_cookie_secure", mode="before")
    @classmethod
    def _empty_cookie_secure_means_unset(cls, value):
        # Compose interpolation can hand us AUTH_COOKIE_SECURE="" — treat that
        # as "not configured" instead of failing bool validation at boot.
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @property
    def frontend_origins(self) -> list[str]:
        """Every origin the browser may call from.

        One value used to be the whole allowance, and a LAN install reached by
        both IP and hostname — the NAS's `.local` name, a Tailscale name — got
        `Disallowed CORS origin` on the second, silently. Comma-separated.
        """
        return [
            origin.strip().rstrip("/")
            for origin in self.frontend_origin.split(",")
            if origin.strip()
        ]

    @field_validator("frontend_origin")
    @classmethod
    def _normalize_frontend_origin(cls, value: str) -> str:
        """Strip trailing slashes so a browser's Origin can actually match.

        A browser's `Origin` header is scheme + host + port and never carries a
        path or a trailing slash, and CORS compares it as an exact string. So
        `FRONTEND_ORIGIN=https://example.com/` — the form you get by copying the
        address out of the URL bar — matched nothing, and every request from the
        real site came back `400 Disallowed CORS origin`, which the UI can only
        report as "cannot connect to server".

        Normalising here rather than asking people to notice the slash: there is
        no deployment where the trailing form is the one that was meant.
        """
        return ",".join(part.strip().rstrip("/") for part in value.split(",") if part.strip())

    @field_validator("auth_secret_key")
    @classmethod
    def _require_real_secret_key(cls, value: str) -> str:
        lowered = value.lower()

        looks_like_a_placeholder = value in _FORBIDDEN_SECRET_KEYS or any(
            marker in lowered for marker in _PLACEHOLDER_SECRET_MARKERS
        )

        if looks_like_a_placeholder or len(value) < _MIN_SECRET_KEY_LENGTH:
            raise ValueError(
                "AUTH_SECRET_KEY must be a random secret of at least "
                f"{_MIN_SECRET_KEY_LENGTH} characters, not a placeholder. "
                "Generate one with: openssl rand -hex 32"
            )
        return value

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"

    @property
    def cookie_secure(self) -> bool:
        if self.auth_cookie_secure is not None:
            return self.auth_cookie_secure
        return self.is_production


def load_runtime_database_url() -> str | None:
    try:
        raw = RUNTIME_DATABASE_CONFIG_PATH.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as error:
        logger.warning(
            "Could not read %s (%s); using the configured DATABASE_URL",
            RUNTIME_DATABASE_CONFIG_PATH,
            error,
        )
        return None

    try:
        data = json.loads(raw)
    except ValueError:
        logger.warning(
            "Ignoring malformed %s; using the configured DATABASE_URL",
            RUNTIME_DATABASE_CONFIG_PATH,
        )
        return None

    url = data.get("database_url")

    if isinstance(url, str) and url.strip():
        return url.strip()

    return None


settings = Settings()

_runtime_database_url = load_runtime_database_url()
if _runtime_database_url:
    settings.database_url = _runtime_database_url