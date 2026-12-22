"""Plugin config master-key externalization via INTELLECT_PLUGIN_CONFIG_KEY."""

from __future__ import annotations

import json
from pathlib import Path

from intellect_toolkit import plugin_host as ph


def test_env_key_encrypts_config_without_local_key_file(tmp_path: Path, monkeypatch):
    key_hex = "ab" * 32
    monkeypatch.setenv("INTELLECT_PLUGIN_CONFIG_KEY", key_hex)
    ph.save_plugin_config(
        "demo-plugin",
        {"api_key": "super-secret-token", "mode": "strict"},
        home=tmp_path,
    )
    # No local key file is created when env key is supplied.
    assert not (tmp_path / ph.PLUGIN_CONFIG_KEY_FILENAME).exists()
    config_path = tmp_path / ph.PLUGIN_CONFIG_FILENAME
    raw = config_path.read_text(encoding="utf-8")
    assert "super-secret-token" not in raw
    assert "enc:v1:" in raw
    stored = json.loads(raw)
    assert stored["demo-plugin"]["mode"] == "strict"

    loaded = ph.load_plugin_config("demo-plugin", home=tmp_path)
    assert loaded["api_key"] == "super-secret-token"
    assert loaded["mode"] == "strict"

    # Wrong env key fails closed (empty config, never leaks ciphertext/plaintext).
    monkeypatch.setenv("INTELLECT_PLUGIN_CONFIG_KEY", "cd" * 32)
    assert ph.load_plugin_config("demo-plugin", home=tmp_path) == {}

    # Missing key with no local key file also fails closed.
    monkeypatch.delenv("INTELLECT_PLUGIN_CONFIG_KEY")
    assert ph.load_plugin_config("demo-plugin", home=tmp_path) == {}
