"""Tests for the stdlib Obsidian REST API client.

Most tests run against a real in-process HTTP(S) server so the actual
http.client/ssl transport is exercised, not a mock of it.
"""

from __future__ import annotations

import http.server
import json
import shutil
import ssl
import subprocess
import threading
from pathlib import Path
from unittest.mock import patch

import pytest

from obsidian_clipper.config import Config
from obsidian_clipper.exceptions import APIConnectionError, PathSecurityError
from obsidian_clipper.obsidian.api import (
    ObsidianClient,
    Response,
    make_ssl_context,
    validate_path,
)

API_KEY = "a" * 64


class FakeObsidian(http.server.BaseHTTPRequestHandler):
    """Tiny stand-in for the Local REST API, backed by a dict."""

    protocol_version = "HTTP/1.1"  # keep-alive, like the real plugin
    files: dict[str, bytes] = {}
    requests: list[tuple[str, str, str | None]] = []
    fail_next: list[int] = []

    def log_message(self, *args):  # silence test output
        pass

    def _reply(self, status: int, body: bytes = b"", ctype: str = "application/json"):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _handle(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        FakeObsidian.requests.append(
            (self.command, self.path, self.headers.get("Content-Type"))
        )
        if FakeObsidian.fail_next:
            return self._reply(FakeObsidian.fail_next.pop(0))
        authed = self.headers.get("Authorization") == f"Bearer {API_KEY}"
        if self.path == "/":
            return self._reply(
                200, json.dumps({"status": "OK", "authenticated": authed}).encode()
            )
        if not authed:
            return self._reply(401)
        if self.path.startswith("/vault/"):
            key = self.path[len("/vault/") :]
            if self.command == "GET":
                if key == "":
                    names = sorted(
                        {
                            k.split("/")[0] + ("/" if "/" in k else "")
                            for k in self.files
                        }
                    )
                    return self._reply(200, json.dumps({"files": names}).encode())
                if key in self.files:
                    return self._reply(200, self.files[key], "text/markdown")
                return self._reply(404)
            if self.command == "PUT":
                self.files[key] = body
                return self._reply(204)
            if self.command == "POST":
                if key not in self.files:
                    return self._reply(404)
                self.files[key] += body
                return self._reply(204)
        if self.path == "/search/" and self.command == "POST":
            hits = [
                {"filename": k, "result": True} for k in self.files if k.endswith(".md")
            ]
            return self._reply(200, json.dumps(hits).encode())
        if self.path == "/periodic/daily/" and self.command == "POST":
            self.files["daily.md"] = self.files.get("daily.md", b"") + body
            return self._reply(204)
        if self.path.startswith("/open/"):
            return self._reply(200)
        return self._reply(404)

    do_GET = do_PUT = do_POST = _handle  # noqa: N815 - http.server API


@pytest.fixture
def server():
    FakeObsidian.files = {}
    FakeObsidian.requests = []
    FakeObsidian.fail_next = []
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FakeObsidian)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def make_client(
    httpd, scheme="http", verify: bool | str = True, key=API_KEY
) -> ObsidianClient:
    host, port = httpd.server_address[:2]
    return ObsidianClient(
        Config(
            api_key=key,
            base_url=f"{scheme}://{host}:{port}",
            verify_ssl=verify,
            timeout=5,
            _loaded=True,
        )
    )


class TestValidatePath:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("Notes/a.md", "Notes/a.md"),
            ("/lead.md", "lead.md"),
            ("a\\b.md", "a/b.md"),
            ("", ""),
        ],
    )
    def test_normalizes(self, raw, expected):
        assert validate_path(raw) == expected

    @pytest.mark.parametrize(
        "bad", ["../etc/passwd", "a/../../b", "%2e%2e/x", "C:/x", "a\x00b"]
    )
    def test_rejects(self, bad):
        with pytest.raises(PathSecurityError):
            validate_path(bad)


class TestRoundTrip:
    def test_create_and_append(self, server):
        with make_client(server) as client:
            assert client.create_note("Inbox/Note one.md", "# hi\n") is True
            assert client.append_to_note("Inbox/Note one.md", "more\n") is True
        assert FakeObsidian.files["Inbox/Note%20one.md"] == b"# hi\nmore\n"

    def test_keep_alive_reuses_one_connection(self, server):
        with make_client(server) as client:
            client.create_note("a.md", "x")
            conn = client._conn
            client.create_note("b.md", "y")
            assert client._conn is conn

    def test_ensure_note_exists_creates_then_caches(self, server):
        with make_client(server) as client:
            assert client.ensure_note_exists("New.md") is True
            assert FakeObsidian.files["New.md"] == b"# New\n"
            n = len(FakeObsidian.requests)
            assert client.ensure_note_exists("New.md") is True
            assert len(FakeObsidian.requests) == n  # cached, no request

    def test_append_404_evicts_cache(self, server):
        with make_client(server) as client:
            client._known_notes.add("Gone.md")
            assert client.append_to_note("Gone.md", "x") is False
            assert "Gone.md" not in client._known_notes

    @pytest.mark.parametrize(
        "ext,ctype",
        [(".png", "image/png"), (".webp", "image/webp"), (".jpg", "image/jpeg")],
    )
    def test_upload_image_content_type(self, server, tmp_path, ext, ctype):
        img = tmp_path / f"shot{ext}"
        img.write_bytes(b"data")
        with make_client(server) as client:
            assert client.upload_image(img) is True
        assert FakeObsidian.files[f"Attachments/shot{ext}"] == b"data"
        assert FakeObsidian.requests[-1][2] == ctype

    def test_upload_missing_file(self, server, tmp_path):
        with make_client(server) as client:
            assert client.upload_image(tmp_path / "nope.png") is False

    def test_daily_and_open(self, server):
        with make_client(server) as client:
            assert client.append_periodic_note("daily", "entry") is True
            assert client.open_note("a b.md", new_leaf=True) is True
        assert FakeObsidian.requests[-1][1] == "/open/a%20b.md?newLeaf=true"

    def test_invalid_period(self, server):
        with make_client(server) as client, pytest.raises(ValueError):
            client.append_periodic_note("hourly", "x")

    def test_list_notes_uses_search(self, server):
        FakeObsidian.files = {"b.md": b"", "Dir/a.md": b"", "img.png": b""}
        with make_client(server) as client:
            assert client.list_notes() == ["Dir/a.md", "b.md"]

    def test_server_status_reports_auth(self, server):
        with make_client(server, key="b" * 64) as client:
            assert client.server_status()["authenticated"] is False
            assert client.check_connection() is True

    def test_unauthorized_create_returns_false(self, server):
        with make_client(server, key="b" * 64) as client:
            assert client.create_note("x.md", "y") is False


class TestRetries:
    def test_put_retried_on_503(self, server):
        FakeObsidian.fail_next = [503]
        with (
            patch("obsidian_clipper.obsidian.api._RETRY_DELAY", 0),
            make_client(server) as client,
        ):
            assert client.create_note("r.md", "x") is True

    def test_post_never_retried(self, server):
        FakeObsidian.files = {"r.md": b""}
        FakeObsidian.fail_next = [503]
        with make_client(server) as client:
            assert client.append_to_note("r.md", "x") is False
        assert FakeObsidian.files["r.md"] == b""  # no duplicate append


class TestConnectionFailures:
    def test_refused_raises_fast_without_retry(self):
        config = Config(api_key=API_KEY, base_url="http://127.0.0.1:9", _loaded=True)
        with (
            ObsidianClient(config) as c,
            patch("obsidian_clipper.obsidian.api.time.sleep") as sleep,
        ):
            with pytest.raises(APIConnectionError):
                c.create_note("x.md", "y")
            sleep.assert_not_called()
            assert c.check_connection() is False

    def test_stale_keepalive_reconnects_for_put(self):
        client = ObsidianClient(
            Config(api_key=API_KEY, base_url="http://127.0.0.1:1", _loaded=True)
        )
        with patch.object(
            client, "_send", side_effect=[ConnectionResetError(), Response(204)]
        ):
            assert client.create_note("x.md", "y") is True


@pytest.fixture(scope="module")
def tls_cert(tmp_path_factory):
    if not shutil.which("openssl"):
        pytest.skip("openssl not available")
    d = tmp_path_factory.mktemp("tls")
    cert, key = d / "cert.pem", d / "key.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-nodes",
            "-days",
            "1",
            "-subj",
            "/CN=127.0.0.1",
            "-addext",
            "subjectAltName=IP:127.0.0.1",
            "-keyout",
            str(key),
            "-out",
            str(cert),
        ],
        check=True,
        capture_output=True,
    )
    return cert, key


@pytest.fixture
def tls_server(server, tls_cert):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(*map(str, tls_cert))
    server.socket = ctx.wrap_socket(server.socket, server_side=True)
    return server


class TestTLS:
    def test_self_signed_rejected_by_default(self, tls_server):
        with (
            make_client(tls_server, "https") as client,
            pytest.raises(APIConnectionError, match="--setup"),
        ):
            client.create_note("x.md", "y")

    def test_pinned_certificate_accepted(self, tls_server, tls_cert):
        with make_client(tls_server, "https", verify=str(tls_cert[0])) as client:
            assert client.create_note("x.md", "y") is True

    def test_verify_disabled(self, tls_server):
        with make_client(tls_server, "https", verify=False) as client:
            assert client.create_note("x.md", "y") is True

    def test_make_ssl_context_modes(self, tls_cert):
        assert make_ssl_context(False).verify_mode == ssl.CERT_NONE
        assert make_ssl_context(True).verify_mode == ssl.CERT_REQUIRED
        assert make_ssl_context(str(tls_cert[0])).check_hostname is True


def test_fetch_certificate(tls_server, tmp_path):
    from obsidian_clipper.cli.setup import fetch_certificate

    host, port = tls_server.server_address[:2]
    dest = fetch_certificate(f"https://{host}:{port}", tmp_path / "obs.crt")
    assert Path(dest).read_text().startswith("-----BEGIN CERTIFICATE-----")
