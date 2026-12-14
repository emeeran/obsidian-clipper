"""Obsidian Local REST API client (stdlib only: http.client + ssl)."""

from __future__ import annotations

import http.client
import json
import logging
import re
import ssl
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlencode, urlsplit

from ..config import Config, get_config
from ..exceptions import APIConnectionError, APIRequestError, PathSecurityError

logger = logging.getLogger(__name__)

_DRIVE_LETTER_PATTERN = re.compile(r"^[A-Za-z]:")

# Content-Type per image extension (keys match Path.suffix, leading dot included).
_IMAGE_CONTENT_TYPES: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}

# Periodic-note periods supported by the Local REST API / Periodic Notes plugin.
_VALID_PERIODS: frozenset[str] = frozenset(
    {"daily", "weekly", "monthly", "quarterly", "yearly"}
)

# Only idempotent methods are retried; POST appends could duplicate content.
_IDEMPOTENT = frozenset({"GET", "HEAD", "PUT", "DELETE"})
_RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
_RETRIES = 2
_RETRY_DELAY = 0.2
_OK = (200, 201, 204)


def validate_path(path: str) -> str:
    """Validate a vault path — blocks traversal, NUL bytes, and Windows drives."""
    path = unquote(path).replace("\\", "/").lstrip("/")
    if not path:
        return ""
    if "\x00" in path or ".." in path.split("/") or _DRIVE_LETTER_PATTERN.search(path):
        raise PathSecurityError(f"Path traversal detected: {path}")
    return path


def _validate_period(period: str) -> None:
    if period not in _VALID_PERIODS:
        raise ValueError(
            f"Invalid period {period!r}. Must be one of: {', '.join(sorted(_VALID_PERIODS))}"
        )


def make_ssl_context(verify: bool | str) -> ssl.SSLContext:
    """SSL context for *verify*: True (system CAs), False (no checks), or a cert path."""
    if verify is False:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx
    if isinstance(verify, str):
        return ssl.create_default_context(cafile=verify)
    return ssl.create_default_context()


@dataclass
class Response:
    """Minimal HTTP response: status code and raw body."""

    status_code: int
    content: bytes = b""

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")

    def json(self) -> Any:
        return json.loads(self.content) if self.content.strip() else None


class ObsidianClient:
    """Client for the Obsidian Local REST API.

    Keeps one keep-alive connection for the lifetime of the client.
    """

    def __init__(self, config: Config | None = None):
        self.config = config or get_config()
        self._conn: http.client.HTTPConnection | None = None
        self._known_notes: set[str] = set()
        parts = urlsplit(self.config.base_url)
        self._https = parts.scheme == "https"
        self._host = parts.hostname or "127.0.0.1"
        self._port = parts.port or (443 if self._https else 80)
        self._base_path = parts.path.rstrip("/")

    # -- transport ---------------------------------------------------------

    def _connection(self) -> http.client.HTTPConnection:
        if self._conn is None:
            timeout = self.config.timeout
            if self._https:
                self._conn = http.client.HTTPSConnection(
                    self._host,
                    self._port,
                    timeout=timeout,
                    context=make_ssl_context(self.config.verify_ssl),
                )
            else:
                self._conn = http.client.HTTPConnection(
                    self._host, self._port, timeout=timeout
                )
        return self._conn

    def _send(
        self, method: str, path: str, body: bytes | None, headers: dict[str, str]
    ) -> Response:
        conn = self._connection()
        try:
            conn.request(method, self._base_path + path, body=body, headers=headers)
            resp = conn.getresponse()
            return Response(resp.status, resp.read())
        except BaseException:
            self.close()  # never reuse a connection in an unknown state
            raise

    def _call(
        self,
        method: str,
        path: str,
        body: bytes | None = None,
        content_type: str | None = None,
    ) -> Response:
        """Perform a request against *path* (absolute, already URL-encoded)."""
        headers = dict(self.config.headers)
        if content_type:
            headers["Content-Type"] = content_type
        attempts = 1 + (_RETRIES if method in _IDEMPOTENT else 0)
        for attempt in range(attempts):
            last = attempt == attempts - 1
            try:
                response = self._send(method, path, body, headers)
            except ssl.SSLCertVerificationError as e:
                raise APIConnectionError(
                    f"TLS certificate verification failed ({e.verify_message}). "
                    "Run `obsidian-clipper --setup` to trust the plugin's certificate.",
                    url=self.config.base_url,
                ) from e
            except TimeoutError as e:
                raise APIRequestError("Request timed out") from e
            except (
                http.client.RemoteDisconnected,
                ConnectionResetError,
                BrokenPipeError,
            ) as e:
                # A stale keep-alive socket: reconnect and retry idempotent requests.
                if last:
                    raise APIConnectionError(f"Connection to Obsidian lost: {e}") from e
                continue
            except OSError as e:  # refused, unreachable, other SSL errors
                raise APIConnectionError(
                    f"Failed to connect to Obsidian API: {e}", url=self.config.base_url
                ) from e
            except http.client.HTTPException as e:
                raise APIRequestError(f"Request failed: {e}") from e
            if response.status_code in _RETRY_STATUSES and not last:
                time.sleep(_RETRY_DELAY)
                continue
            return response
        raise AssertionError("unreachable")  # pragma: no cover

    def _vault_path(self, path: str) -> str:
        return "/vault/" + quote(validate_path(path), safe="/")

    # -- API ---------------------------------------------------------------

    def server_status(self) -> dict[str, Any]:
        """Return the server's status document (includes ``authenticated``).

        Raises:
            APIConnectionError / APIRequestError: The API is unreachable.
        """
        response = self._call("GET", "/")
        try:
            data = response.json()
        except ValueError:
            data = None
        return data if isinstance(data, dict) else {"status_code": response.status_code}

    def check_connection(self) -> bool:
        """Check if the Obsidian Local REST API is reachable."""
        try:
            return self._call("GET", "/").status_code in (200, 404)
        except (APIConnectionError, APIRequestError) as e:
            logger.info("Obsidian API not reachable: %s", e)
            return False

    def list_notes(self) -> list[str]:
        """List every markdown note path in the vault (empty list on failure).

        One JsonLogic search request matches all notes vault-wide; if that
        endpoint is unavailable, falls back to the vault root listing.
        """
        query = json.dumps({"!=": [{"var": "path"}, ""]}).encode()
        try:
            response = self._call(
                "POST", "/search/", query, "application/vnd.olrapi.jsonlogic+json"
            )
            if response.status_code == 200:
                data = response.json() or []
                return sorted(
                    str(r["filename"])
                    for r in data
                    if isinstance(r, dict) and r.get("filename")
                )
            response = self._call("GET", "/vault/")
            if response.status_code == 200:
                data = response.json()
                files = data.get("files", []) if isinstance(data, dict) else []
                return [f for f in files if str(f).endswith(".md")]
            logger.warning("list_notes got status %d", response.status_code)
        except (APIConnectionError, APIRequestError, ValueError) as e:
            logger.error("Failed to list notes: %s", e)
        return []

    def ensure_note_exists(
        self, note_path: str, initial_content: str | None = None
    ) -> bool:
        """Create the note if missing. Raises APIConnectionError if unreachable."""
        safe_path = validate_path(note_path)
        if safe_path in self._known_notes:
            return True
        if initial_content is None:
            initial_content = f"# {Path(safe_path).stem}\n"
        try:
            response = self._call("GET", self._vault_path(safe_path))
            if response.status_code == 404:
                response = self._call(
                    "PUT",
                    self._vault_path(safe_path),
                    initial_content.encode("utf-8"),
                    "text/markdown",
                )
            if response.status_code in _OK:
                self._known_notes.add(safe_path)
                return True
            logger.warning(
                "ensure_note_exists got status %d for %s",
                response.status_code,
                safe_path,
            )
            return False
        except APIRequestError as e:
            logger.error("Failed to ensure note exists: %s", e)
            return False

    def create_note(self, note_path: str, content: str) -> bool:
        """Create (or overwrite) a note. Raises APIConnectionError if unreachable."""
        safe_path = validate_path(note_path)
        try:
            response = self._call(
                "PUT",
                self._vault_path(safe_path),
                content.encode("utf-8"),
                "text/markdown",
            )
        except APIRequestError as e:
            logger.error("Failed to create note: %s", e)
            return False
        if response.status_code in _OK:
            return True
        logger.warning(
            "create_note got status %d for %s", response.status_code, safe_path
        )
        return False

    def append_to_note(self, note_path: str, content: str) -> bool:
        """Append to a note. Raises APIConnectionError if unreachable."""
        safe_path = validate_path(note_path)
        try:
            response = self._call(
                "POST",
                self._vault_path(safe_path),
                content.encode("utf-8"),
                "text/markdown",
            )
        except APIRequestError as e:
            logger.error("Failed to append to note: %s", e)
            return False
        if response.status_code in _OK:
            return True
        if response.status_code == 404:
            # Note deleted after we cached its existence — evict so the next
            # call re-creates it instead of silently dropping appends.
            self._known_notes.discard(safe_path)
        logger.warning(
            "append_to_note got status %d for %s", response.status_code, safe_path
        )
        return False

    def upload_image(
        self,
        img_path: str | Path,
        dest_filename: str | None = None,
        dest_dir: str | None = None,
    ) -> bool:
        """Upload an image to the vault. Raises APIConnectionError if unreachable."""
        img_path = Path(img_path)
        try:
            img_data = img_path.read_bytes()
        except OSError as e:
            logger.error("Failed to read image file: %s", e)
            return False
        content_type = _IMAGE_CONTENT_TYPES.get(img_path.suffix.lower(), "image/png")
        dest_dir = (dest_dir or self.config.attachment_dir).rstrip("/")
        dest = f"{dest_dir}/{dest_filename or img_path.name}"
        try:
            response = self._call("PUT", self._vault_path(dest), img_data, content_type)
        except APIRequestError as e:
            logger.error("Failed to upload image: %s", e)
            return False
        if response.status_code in _OK:
            return True
        logger.warning("upload_image got status %d for %s", response.status_code, dest)
        return False

    def open_note(self, note_path: str, new_leaf: bool = False) -> bool:
        """Open a note in the Obsidian UI."""
        path = "/open/" + quote(validate_path(note_path), safe="/")
        if new_leaf:
            path += "?" + urlencode({"newLeaf": "true"})
        try:
            return self._call("POST", path).status_code in (200, 204)
        except (APIConnectionError, APIRequestError) as e:
            logger.error("Failed to open note: %s", e)
            return False

    def append_periodic_note(self, period: str, content: str) -> bool:
        """Append to a periodic note. Raises APIConnectionError if unreachable."""
        _validate_period(period)
        try:
            response = self._call(
                "POST", f"/periodic/{period}/", content.encode("utf-8"), "text/markdown"
            )
        except APIRequestError as e:
            logger.error("Failed to append to periodic note: %s", e)
            return False
        if response.status_code in _OK:
            return True
        logger.warning("append_periodic_note got status %d", response.status_code)
        return False

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def __enter__(self) -> ObsidianClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
