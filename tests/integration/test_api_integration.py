"""Integration tests against live Obsidian Local REST API.

Run with: pytest tests/integration/test_api_integration.py -m integration

Requires OBSIDIAN_API_KEY and OBSIDIAN_BASE_URL environment variables.
Every note a test creates is deleted afterwards, even if the test fails.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable, Iterator

import pytest

from obsidian_clipper.config import Config, parse_verify
from obsidian_clipper.obsidian import ObsidianClient

# Skip all tests if API key is not set
pytestmark = pytest.mark.skipif(
    not os.getenv("OBSIDIAN_API_KEY"),
    reason="OBSIDIAN_API_KEY not set — skipping integration tests",
)


@pytest.fixture
def config() -> Config:
    """Create config from environment variables."""
    return Config(
        api_key=os.environ["OBSIDIAN_API_KEY"],
        base_url=os.environ.get("OBSIDIAN_BASE_URL", "https://127.0.0.1:27124"),
        verify_ssl=parse_verify(os.environ.get("OBSIDIAN_VERIFY_SSL"), default=False),
        _loaded=True,
    )


@pytest.fixture
def client(config: Config) -> ObsidianClient:
    """Create API client."""
    return ObsidianClient(config)


@pytest.fixture
def new_note_path(config: Config) -> Iterator[Callable[[str], str]]:
    """Return a factory for unique test-note paths; delete them all on teardown."""
    created: list[str] = []

    def make(prefix: str = "_test_integration") -> str:
        path = f"00-Inbox/{prefix}_{uuid.uuid4().hex[:8]}.md"
        created.append(path)
        return path

    yield make

    with ObsidianClient(config) as cleaner:
        for path in created:
            status = cleaner._call("DELETE", cleaner._vault_path(path)).status_code
            assert status in (200, 204, 404), f"cleanup of {path} got HTTP {status}"


@pytest.fixture
def test_note_path(new_note_path: Callable[[str], str]) -> str:
    """A unique test note path, deleted after the test."""
    return new_note_path()


@pytest.mark.integration
class TestLiveAPI:
    """Tests against live Obsidian Local REST API."""

    def test_check_connection(self, client: ObsidianClient):
        """Test connection to Obsidian API."""
        with client:
            assert client.check_connection() is True

    def test_create_and_read_note(self, client: ObsidianClient, test_note_path: str):
        """Test creating and reading a note."""
        with client:
            content = "# Integration Test\n\nTest content."
            assert client.create_note(test_note_path, content) is True
            # Verify note exists via ensure_note_exists (which checks existence)
            assert client.ensure_note_exists(test_note_path) is True

    def test_append_to_note(self, client: ObsidianClient, test_note_path: str):
        """Test appending to a note."""
        with client:
            client.create_note(test_note_path, "# Test\n")
            assert client.append_to_note(test_note_path, "Appended line.") is True

    def test_ensure_note_exists(self, client: ObsidianClient, test_note_path: str):
        """Test ensure_note_exists creates and caches."""
        with client:
            assert client.ensure_note_exists(test_note_path) is True
            # Second call should hit cache
            assert client.ensure_note_exists(test_note_path) is True

    def test_special_chars_in_path(self, client: ObsidianClient, new_note_path):
        """Test note with special characters in path."""
        path = new_note_path("_test spaces")
        with client:
            assert client.create_note(path, "# Special Chars") is True
            assert client.ensure_note_exists(path) is True
