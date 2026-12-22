"""Tests for the canonical neutral session_context module."""

from __future__ import annotations

import os

from intellect_toolkit import session_context as sc


def test_get_session_env_prefers_contextvar_over_env(monkeypatch):
    monkeypatch.setenv("TERMINAL_CWD", "/env/ws")
    tokens = sc.set_session_vars(platform="webui", session_key="sid-1")
    cwd_token = sc.set_terminal_cwd("/ctx/ws")
    try:
        assert sc.get_session_env("TERMINAL_CWD") == "/ctx/ws"
        assert sc.get_session_env("INTELLECT_SESSION_KEY") == "sid-1"
        assert sc.get_session_env("intellect_SESSION_PLATFORM") == "webui"
    finally:
        sc.reset_terminal_cwd(cwd_token)
        sc.clear_session_vars(tokens)


def test_session_id_scope_restores_contextvar_and_env(monkeypatch):
    monkeypatch.setenv("intellect_SESSION_ID", "outer-env")
    monkeypatch.delenv("TERMINAL_CWD", raising=False)
    sc.set_current_session_id("outer")
    try:
        with sc.session_id_scope("inner"):
            assert sc.get_session_env("intellect_SESSION_ID") == "inner"
        assert sc.get_session_env("intellect_SESSION_ID") == "outer"
    finally:
        sc.set_current_session_id("")


def test_terminal_cwd_reset_restores_unset(monkeypatch):
    monkeypatch.delenv("TERMINAL_CWD", raising=False)
    token = sc.set_terminal_cwd("/tmp/ws")
    assert sc.get_session_env("TERMINAL_CWD") == "/tmp/ws"
    sc.reset_terminal_cwd(token)
    assert "TERMINAL_CWD" not in os.environ
