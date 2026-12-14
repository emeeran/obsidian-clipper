"""Shared test isolation: never read the developer's real config or .env."""

from __future__ import annotations

import os

import pytest


@pytest.fixture(autouse=True)
def _isolated_env(tmp_path_factory, monkeypatch):
    saved = dict(os.environ)
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(home / "state"))
    monkeypatch.chdir(home)  # no ./.env from the project checkout
    yield
    os.environ.clear()
    os.environ.update(saved)
