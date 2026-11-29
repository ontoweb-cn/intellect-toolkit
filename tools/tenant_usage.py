#!/usr/bin/env python3
"""Tenant per-model usage ledger — Python mirror (T-C4, phase 2).

A thin Python consumer of the authoritative ``tenant_usage`` table (DDL:
``intellect-storage/migrations/20260831000001_tenant_usage.sql``, sqlx
authoritative per T-G4). The Rust ``TenantModelConfigStore`` is the source of
truth; this module is the symmetric consumer for the Python agent loop.

Writes are best-effort and NEVER block the conversation: the Python loop
records one row per (model, member, team, project, session) at its accounting
point (``conversation_loop``). Without PostgreSQL configured the call is a
no-op (``record_usage`` returns False); the sessions-table accounting still
works as before.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


def _resolve_dsn(config: Optional[dict] = None) -> str:
    """Resolve the PostgreSQL DSN with the same fallback chain as the Rust
    store: ``INTELLECT_PG_DSN`` > ``storage.postgresql.dsn`` > default."""
    from agent.storage.postgres_backend import resolve_postgresql_dsn

    return resolve_postgresql_dsn(config)


def _connect(config: Optional[dict] = None):
    """Open a psycopg2 connection, committing on success and closing on exit.

    Same transaction-scope + close-on-exit contract as
    ``tools/delegation_delivery.py::_connect`` (no leaked connections).
    """
    import contextlib

    import psycopg2

    @contextlib.contextmanager
    def _tx():
        try:
            conn = psycopg2.connect(_resolve_dsn(config))
        except Exception as exc:
            # No PostgreSQL configured / unreachable -> best-effort no-op.
            logger.debug("tenant usage ledger unavailable: %s", exc)
            yield None
            return
        try:
            with conn:  # commit on success, rollback on error
                yield conn
        finally:
            conn.close()

    return _tx()


def record_usage(
    tenant_id: str,
    model_id: str,
    task_type: str,
    input_tokens: int,
    output_tokens: int,
    *,
    member_id: Optional[str] = None,
    team_id: Optional[str] = None,
    project_id: Optional[str] = None,
    session_id: Optional[str] = None,
    config: Optional[dict] = None,
) -> bool:
    """Append one per-model usage row for a tenant (T-C4).

    Best-effort: returns ``False`` when PostgreSQL is unavailable or the
    write fails (the caller must not treat this as a billing guarantee — the
    Rust gateway path is authoritative). Rows are appended per
    (model, member, team, project, session), so a mid-session ``switch_model``
    lands in a new model bucket and the aggregate view never goes stale.
    """
    if input_tokens < 0 or output_tokens < 0:
        return False
    with _connect(config) as conn:
        if conn is None:
            return False
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO tenant_usage \
                 (tenant_id, member_id, team_id, project_id, session_id, model_id, task_type, input_tokens, output_tokens) \
                 VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    tenant_id,
                    member_id,
                    team_id,
                    project_id,
                    session_id,
                    model_id,
                    task_type,
                    int(input_tokens),
                    int(output_tokens),
                ),
            )
    return True


def session_model_usage(
    tenant_id: str,
    session_id: str,
    config: Optional[dict] = None,
) -> List[Dict[str, Any]]:
    """Per-model token totals for one session (T-C4, ``/usage`` display).

    Returns rows ``{model_id, input_tokens, output_tokens, calls}`` grouped by
    model. Empty list when PostgreSQL is unavailable or no rows exist.
    """
    with _connect(config) as conn:
        if conn is None:
            return []
        with conn.cursor() as cur:
            cur.execute(
                "SELECT \
                    COALESCE(model_id, '') AS model_id, \
                    SUM(input_tokens)::bigint AS input_tokens, \
                    SUM(output_tokens)::bigint AS output_tokens, \
                    COUNT(*)::bigint AS calls \
                 FROM tenant_usage \
                 WHERE tenant_id = %s AND session_id = %s \
                 GROUP BY model_id ORDER BY model_id",
                (tenant_id, session_id),
            )
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, r)) for r in cur.fetchall()]
