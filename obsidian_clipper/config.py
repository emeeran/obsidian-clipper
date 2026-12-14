"""Configuration management for Obsidian Clipper."""

from __future__ import annotations

import logging
import os
import re
import threading
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .utils.platform import config_dir

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://127.0.0.1:27124"
DEFAULT_NOTE = "00-Inbox/Quick Captures.md"
DEFAULT_ATTACHMENT_DIR = "Attachments/"

_TRUE = ("true", "1", "yes", "on")
_FALSE = ("false", "0", "no", "off")


def read_env_file(path: Path) -> dict[str, str]:
    """Parse a minimal ``.env`` file: ``KEY=VALUE`` lines, ``#`` comments,
    optional ``export`` prefix and optional surrounding quotes."""
    values: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return values
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip().removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        if key:
            values[key] = value
    return values


def load_env_files(env_file: str | Path | None = None) -> None:
    """Populate ``os.environ`` from .env files without overriding real env vars.

    Precedence: real environment > explicit *env_file* (or
    ``$XDG_CONFIG_HOME/obsidian-clipper/.env``) > ``./.env``.
    """
    paths = (
        [Path(env_file)] if env_file else [config_dir() / ".env", Path.cwd() / ".env"]
    )
    for path in paths:
        for key, value in read_env_file(path).items():
            os.environ.setdefault(key, value)


def parse_verify(value: str | None, default: bool | str = True) -> bool | str:
    """Parse OBSIDIAN_VERIFY_SSL: a boolean, or a path to a CA/cert file to trust."""
    if value is None or not value.strip():
        return default
    v = value.strip()
    if v.lower() in _TRUE:
        return True
    if v.lower() in _FALSE:
        return False
    return str(Path(v).expanduser())


@dataclass
class Config:
    """Configuration settings for Obsidian Clipper."""

    api_key: str = ""
    base_url: str = DEFAULT_BASE_URL
    default_note: str = DEFAULT_NOTE
    attachment_dir: str = DEFAULT_ATTACHMENT_DIR
    verify_ssl: bool | str = True
    timeout: int = 10
    ocr_language: str = "eng"
    ocr_psm: int | None = None
    _loaded: bool = field(default=False, repr=False)

    def __post_init__(self) -> None:
        if not self._loaded:
            self.load()

    def load(
        self, env_file: str | Path | None = None, prefix: str | None = None
    ) -> None:
        """Load configuration from environment variables and .env files.

        With *prefix* (a vault name), ``OBSIDIAN_<PREFIX>_<KEY>`` takes
        precedence over ``OBSIDIAN_<KEY>``.
        """
        load_env_files(env_file)
        vault = f"OBSIDIAN_{prefix.upper()}_" if prefix else None

        def env(key: str) -> str | None:
            if vault and (val := os.environ.get(vault + key)) is not None:
                return val
            return os.environ.get("OBSIDIAN_" + key)

        self.api_key = env("API_KEY") or self.api_key
        self.base_url = (env("BASE_URL") or self.base_url).rstrip("/")
        self.default_note = env("DEFAULT_NOTE") or self.default_note
        self.attachment_dir = env("ATTACHMENT_DIR") or self.attachment_dir
        self.verify_ssl = parse_verify(env("VERIFY_SSL"), self.verify_ssl)
        raw_timeout = env("TIMEOUT")
        if raw_timeout:
            try:
                self.timeout = int(raw_timeout)
            except ValueError:
                logger.warning(
                    "Invalid OBSIDIAN_TIMEOUT %r, using %s", raw_timeout, self.timeout
                )
        self.ocr_language = self._normalize_ocr_language(
            env("OCR_LANGUAGE") or self.ocr_language
        )
        raw_psm = env("OCR_PSM")
        if raw_psm:
            try:
                self.ocr_psm = int(raw_psm)
            except ValueError:
                logger.warning(
                    "Invalid OBSIDIAN_OCR_PSM %r, using auto-detect", raw_psm
                )
        self._loaded = True

    @staticmethod
    def _normalize_ocr_language(value: str) -> str:
        return "+".join(t for t in re.split(r"[,+\s]+", value) if t) or "eng"

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}"}

    def validate(self) -> list[str]:
        """Validate configuration and return list of errors."""
        errors = []
        if not self.api_key:
            errors.append("API key is required. Set OBSIDIAN_API_KEY or run --setup.")
        elif len(self.api_key) < 10:
            errors.append(
                "API key appears too short. Check your Obsidian Local REST API settings."
            )
        elif not re.fullmatch(r"[0-9a-fA-F]+", self.api_key):
            errors.append(
                "API key should be a hex string. Check Obsidian Local REST API settings."
            )

        if not self.base_url:
            errors.append("Base URL is required.")
        elif not self.base_url.startswith(("http://", "https://")):
            errors.append(
                f"Base URL must start with http:// or https:// (got: {self.base_url})."
            )

        if isinstance(self.verify_ssl, str) and not Path(self.verify_ssl).is_file():
            errors.append(
                f"OBSIDIAN_VERIFY_SSL certificate file not found: {self.verify_ssl}"
            )
        if not self.default_note:
            errors.append("Default note path is required.")
        if not isinstance(self.timeout, int) or self.timeout <= 0:
            errors.append(
                f"Timeout must be a positive integer (got: {self.timeout!r})."
            )
        return errors

    def is_valid(self) -> bool:
        return not self.validate()


# Global config singleton
_config: Config | None = None
_config_lock = threading.Lock()


def get_config(reload: bool = False) -> Config:
    global _config
    if _config is None or reload:
        with _config_lock:
            if _config is None or reload:
                _config = Config()
    return _config


def set_config(config: Config) -> None:
    global _config
    with _config_lock:
        _config = config


def get_vault_config(vault_name: str) -> Config:
    """Get a Config for a named vault (``OBSIDIAN_<VAULT>_*`` overrides)."""
    config = Config(_loaded=True)
    config.load(prefix=vault_name)
    return config


# --- Capture Profiles ---

PROFILES: dict[str, dict[str, str | bool]] = {
    "research": {
        "tags": "research,reading",
        "note": "00-Inbox/Research Note.md",
        "ocr": True,
        "append": True,
    },
    "quick": {"tags": "quick-capture", "note": "00-Inbox/", "ocr": False},
    "code": {"tags": "code,snippet", "note": "Code Snippets/", "ocr": False},
    "web": {"tags": "web,article", "note": "Web Clippings/", "ocr": True},
}


def _load_user_profiles() -> dict[str, dict[str, str | bool]]:
    """Load user-defined profiles from ``<config dir>/profiles.toml``."""
    config_path = config_dir() / "profiles.toml"
    if not config_path.exists():
        return {}
    try:
        with open(config_path, "rb") as f:
            data = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError) as e:
        logger.warning("Failed to load user profiles from %s: %s", config_path, e)
        return {}

    profiles: dict[str, dict[str, str | bool]] = {}
    raw_profiles = data.get("profiles", data)
    if not isinstance(raw_profiles, dict):
        return profiles
    for name, values in raw_profiles.items():
        if not isinstance(values, dict):
            continue
        profile: dict[str, str | bool] = {}
        for key in ("tags", "note"):
            if key in values:
                profile[key] = str(values[key])
        for key in ("ocr", "append"):
            if key in values:
                profile[key] = bool(values[key])
        if profile:
            profiles[name] = profile
    return profiles


def get_profile(name: str) -> dict[str, str | bool]:
    """Get a capture profile, with optional ``OBSIDIAN_PROFILE_<NAME>_*`` env overrides."""
    all_profiles = {**PROFILES, **_load_user_profiles()}
    profile = all_profiles.get(name)
    if profile is None:
        raise ValueError(
            f"Unknown profile '{name}'. Available: {', '.join(sorted(all_profiles))}"
        )

    env_prefix = f"OBSIDIAN_PROFILE_{name.upper()}_"
    overrides: dict[str, str | bool] = {}
    for key, value in os.environ.items():
        if key.startswith(env_prefix):
            fld = key[len(env_prefix) :].lower()
            overrides[fld] = (
                value.strip().lower() in _TRUE if fld in ("ocr", "append") else value
            )
    return {**profile, **overrides}
