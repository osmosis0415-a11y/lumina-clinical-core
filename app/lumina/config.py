"""Settings, read once from the environment. The app refuses to start with unsafe ones."""
import os
from dataclasses import dataclass, field


class ConfigError(RuntimeError):
    pass


def _int(name, default, low, high):
    try:
        value = int(os.environ.get(name, default))
    except ValueError as exc:
        raise ConfigError(f"{name} must be a whole number") from exc
    if not low <= value <= high:
        raise ConfigError(f"{name} must be between {low} and {high}")
    return value


@dataclass(frozen=True)
class Settings:
    database_url: str = ""
    data_keys: tuple = field(default=(), repr=False)   # newest first; older ones still decrypt
    audit_key: str = field(default="", repr=False)
    anthropic_key: str = field(default="", repr=False)
    model_first: str = "claude-opus-5-6"
    model_second: str = "claude-sonnet-5-6"
    cookie_secure: bool = True
    session_hours: int = 12
    idle_minutes: int = 30
    retention_days: int = 30
    max_pages: int = 60
    setup_code: str = field(default="", repr=False)    # lets the first administrator be created in the browser
    worker_inside: bool = False             # read pages inside the web server, for one-service hosting
    approval: str = ""                      # reference of the hospital's written approval

    @property
    def cleared(self):
        """True once the hospital's written approval is on record. Until then every screen and file says so."""
        return len(self.approval.strip()) >= 10

    @property
    def reader(self):
        """False until a real API key is set. The app then works by hand: photos are kept and facts are typed."""
        return len(self.anthropic_key.strip()) >= 20

    def check(self):
        if not self.data_keys:
            raise ConfigError("LUMINA_DATA_KEYS is missing. Run: python -m lumina.cli keys")
        if len(self.audit_key) < 32:
            raise ConfigError("LUMINA_AUDIT_KEY is missing or too short. Run: python -m lumina.cli keys")
        if self.setup_code and len(self.setup_code) < 12:
            raise ConfigError("LUMINA_SETUP_CODE must have at least 12 characters")
        if not self.database_url.startswith("postgresql"):
            raise ConfigError("DATABASE_URL must be a PostgreSQL address")
        return self


def database_address(url):
    """Hosts hand out postgres:// addresses; the driver needs its own name in them."""
    for start in ("postgres://", "postgresql://"):
        if url.startswith(start):
            return "postgresql+psycopg://" + url[len(start):]
    return url


def from_env():
    env = os.environ.get
    return Settings(
        database_url=database_address(env("DATABASE_URL", "")),
        data_keys=tuple(k.strip().replace("+", "-").replace("/", "_")      # hosts generate the other base64 alphabet
                        for k in env("LUMINA_DATA_KEYS", "").split(",") if k.strip()),
        audit_key=env("LUMINA_AUDIT_KEY", ""),
        anthropic_key=env("ANTHROPIC_API_KEY", ""),
        model_first=env("LUMINA_MODEL_FIRST", "claude-opus-5-6"),
        model_second=env("LUMINA_MODEL_SECOND", "claude-sonnet-5-6"),
        session_hours=_int("LUMINA_SESSION_HOURS", 12, 1, 72),
        idle_minutes=_int("LUMINA_IDLE_MINUTES", 30, 5, 720),
        retention_days=_int("LUMINA_RETENTION_DAYS", 30, 1, 3650),
        max_pages=_int("LUMINA_MAX_PAGES", 60, 1, 300),
        setup_code=env("LUMINA_SETUP_CODE", "").strip(),
        worker_inside=env("LUMINA_WORKER_INSIDE", "") == "1",
        approval=env("LUMINA_HOSPITAL_APPROVAL", ""),
    ).check()
