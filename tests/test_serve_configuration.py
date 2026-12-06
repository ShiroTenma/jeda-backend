import os

import pytest

from app.serve import load_private_env


def test_private_launcher_loads_token_from_selected_env(tmp_path, monkeypatch):
    env = tmp_path / "settings.env"
    env.write_text("BACKEND_TOKEN=fixture-only\n", encoding="utf-8")
    monkeypatch.setenv("BACKEND_TOKEN", "stale-fixture")
    load_private_env(env)
    assert os.environ["BACKEND_TOKEN"] == "fixture-only"


def test_private_launcher_refuses_an_empty_env_even_with_inherited_token(tmp_path, monkeypatch):
    env = tmp_path / "settings.env"
    env.write_text("BACKEND_TOKEN=\n", encoding="utf-8")
    monkeypatch.setenv("BACKEND_TOKEN", "stale-fixture")
    with pytest.raises(ValueError, match="BACKEND_TOKEN"):
        load_private_env(env)
