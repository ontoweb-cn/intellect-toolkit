#!/usr/bin/env python3
"""Durable delegation completion queue — Python consumer (T-D1-④).

A thin Python mirror of the authoritative ``intellect-storage``
``DelegationCompletionStore`` (Rust/sqlx) for the building-block delivery
API. Same schema, same claim semantics. SQL here MUST stay in lockstep with
``intellect-storage/src/delegation_store.rs`` and the DDL migration
``20260901000002_delegation_completions.sql`` — the Rust store is the source
of truth (T-G4 single-authority DDL), Python is the symmetric consumer.

Semantics:
  state = 'pending'  → a new completion waiting for a delivery worker
  state = 'claimed'  → a worker took it (claim_lock, claimed_at). If the
                       worker dies (kill -9) ``reclaim_stale`` reverts it to
                       'pending'; ``attempt_count`` (incremented per claim)
                       bounds total replays so a poisoned row goes terminal.
  state = 'done'     → delivered (idempotent terminal)
  state = 'failed'   → delivery error / attempts exhausted / parent gone

Delivery is at-least-once, not exactly-once: a worker that delivers and
crashes BEFORE ``complete_completion`` lands gets its row reclaimed and
replayed — consumers must tolerate duplicates (``done`` is idempotent,
``attempt_count`` bounds the replays). Concurrent workers never
double-CLAIM a row (``FOR UPDATE SKIP LOCKED``).

Every operation is scoped by ``tenant_id`` (+ member/project ownership
columns), so a cross-tenant worker can never see or claim another tenant's
rows.

This module is NOT wired into any live background path yet — it is the
generic primitive that a future background-delegation / delivery adapter
will call (wiring is an explicit follow-on task).
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


def _resolve_dsn(config: Optional[dict] = None) -> str:
    """Resolve the PostgreSQL DSN using the same fallback chain as the Rust
    store: ``INTELLECT_PG_DSN`` > ``storage.postgresql.dsn`` > default."""
    from agent.storage.postgres_backend import resolve_postgresql_dsn

    return resolve_postgresql_dsn(config)


def _connect(config: Optional[dict] = None):
    """Open a psycopg2 connection to the configured PostgreSQL database.

    A10 (PR review): the raw ``with psycopg2.connect(...)`` protocol only
    manages the TRANSACTION and never closes the connection — every call
    site leaked one connection to GC. This contextmanager keeps the
    commit-on-success / rollback-on-error semantics the module always had
    AND closes the connection on exit, without touching any of the 9 call
    sites.
    """
    import contextlib

    import psycopg2

    @contextlib.contextmanager
    def _tx():
        conn = psycopg2.connect(_resolve_dsn(config))
        try:
            with conn:  # transaction scope: commit on success, rollback on error
                yield conn
        finally:
            conn.close()

    return _tx()


def enqueue_completion(
    tenant_id: str,
    delegation_id: str,
    payload: Dict[str, Any],
    *,
    member_id: Optional[str] = None,
    project_id: Optional[str] = None,
    parent_session_id: Optional[str] = None,
    config: Optional[dict] = None,
) -> int:
    """Enqueue a new completion (state = ``pending``, attempt = 0).

    Returns the new row id.
    """
    import json as _json

    with _connect(config) as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO delegation_completions \
             (tenant_id, member_id, project_id, parent_session_id, delegation_id, payload) \
             VALUES (%s, %s, %s, %s, %s, %s) RETURNING id",
            (
                tenant_id,
                member_id,
                project_id,
                parent_session_id,
                delegation_id,
                _json.dumps(payload, ensure_ascii=False),
            ),
        )
        row = cur.fetchone()
        return int(row[0])


def claim_next(
    tenant_id: str,
    claimer: str,
    attempt_cap: int = 8,
    session_filter: Optional[str] = None,
    config: Optional[dict] = None,
) -> Optional[Dict[str, Any]]:
    """Atomically claim the next pending completion for a tenant.

    Transitions ``pending`` → ``claimed``, sets ``claim_lock``/``claimed_at``
    and increments ``attempt_count``. Rows at the attempt cap are skipped.
    Concurrent workers never double-claim the same row (``FOR UPDATE SKIP LOCKED``), so a single row is handed to at most one
    worker per claim round; end-to-end delivery is at-least-once (see the
    module doc). Returns the claimed row
    (as a dict) or ``None`` when no eligible row is available.
    """
    if session_filter is not None:
        sql = (
            "WITH picked AS ("
            "  SELECT id FROM delegation_completions"
            "  WHERE tenant_id = %(t)s AND state = 'pending'"
            "    AND attempt_count < %(cap)s AND parent_session_id = %(sid)s"
            "  ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED)"
            " UPDATE delegation_completions AS dc"
            " SET state = 'claimed', claim_lock = %(claimer)s, claimed_at = now(),"
            "     attempt_count = dc.attempt_count + 1"
            " FROM picked WHERE dc.id = picked.id"
            " RETURNING *"
        )
        params = {
            "t": tenant_id,
            "claimer": claimer,
            "sid": session_filter,
            "cap": attempt_cap,
        }
    else:
        sql = (
            "WITH picked AS ("
            "  SELECT id FROM delegation_completions"
            "  WHERE tenant_id = %(t)s AND state = 'pending'"
            "    AND attempt_count < %(cap)s"
            "  ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED)"
            " UPDATE delegation_completions AS dc"
            " SET state = 'claimed', claim_lock = %(claimer)s, claimed_at = now(),"
            "     attempt_count = dc.attempt_count + 1"
            " FROM picked WHERE dc.id = picked.id"
            " RETURNING *"
        )
        params = {"t": tenant_id, "claimer": claimer, "cap": attempt_cap}

    with _connect(config) as conn, conn.cursor() as cur:
        cur.execute(sql, params)
        row = cur.fetchone()
        if row is None:
            return None
        cols = [d[0] for d in cur.description]
        return dict(zip(cols, row))


def complete_completion(
    tenant_id: str, completion_id: int, config: Optional[dict] = None
) -> bool:
    """Mark a claimed completion delivered (``claimed`` → ``done``).

    Idempotent: returns ``False`` for rows not currently claimed.
    """
    with _connect(config) as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE delegation_completions \
             SET state = 'done', done_at = now() \
             WHERE id = %s AND tenant_id = %s AND state = 'claimed'",
            (completion_id, tenant_id),
        )
        return cur.rowcount > 0


def fail_completion(
    tenant_id: str,
    completion_id: int,
    error: str,
    config: Optional[dict] = None,
) -> bool:
    """Mark a claimed completion failed (``claimed`` → ``failed``), recording
    an error. Returns ``False`` for rows not currently claimed."""
    with _connect(config) as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE delegation_completions \
             SET state = 'failed', error = %s, done_at = now() \
             WHERE id = %s AND tenant_id = %s AND state = 'claimed'",
            (error, completion_id, tenant_id),
        )
        return cur.rowcount > 0


def drop_orphaned(
    tenant_id: str,
    parent_session_id: str,
    reason: str = "parent_gone",
    config: Optional[dict] = None,
) -> int:
    """Mark a completion terminal because its parent session is gone (``/new``
    etc.). Applies to all pending/claimed rows for that session."""
    with _connect(config) as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE delegation_completions \
             SET state = 'failed', error = %s, done_at = now() \
             WHERE tenant_id = %s AND parent_session_id = %s \
               AND state IN ('pending', 'claimed')",
            (reason, tenant_id, parent_session_id),
        )
        return cur.rowcount


def reclaim_stale(
    tenant_id: str,
    stale_secs: int = 300,
    config: Optional[dict] = None,
) -> int:
    """Crash recovery (kill -9): revert ``claimed`` rows older than
    ``stale_secs`` back to ``pending`` so a surviving worker can replay them.
    ``attempt_count`` is left intact so the total replays stay bounded."""
    with _connect(config) as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE delegation_completions \
             SET state = 'pending', claim_lock = NULL, claimed_at = NULL \
             WHERE tenant_id = %s AND state = 'claimed' \
               AND claimed_at IS NOT NULL \
               AND claimed_at < now() - (%s || ' seconds')::interval",
            (tenant_id, str(stale_secs)),
        )
        return cur.rowcount


def drop_expired(
    tenant_id: str,
    window_hours: int = 48,
    config: Optional[dict] = None,
) -> int:
    """Replay-window cleanup: mark pending/claimed rows older than
    ``window_hours`` as failed (no longer worth delivering)."""
    with _connect(config) as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE delegation_completions \
             SET state = 'failed', error = 'replay window expired', done_at = now() \
             WHERE tenant_id = %s AND state IN ('pending', 'claimed') \
               AND created_at < now() - (%s || ' hours')::interval",
            (tenant_id, str(window_hours)),
        )
        return cur.rowcount


def count_inflight(tenant_id: str, config: Optional[dict] = None) -> int:
    """Number of not-yet-terminal (pending + claimed) completions for a
    tenant — used by tests and observability."""
    with _connect(config) as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) FROM delegation_completions \
             WHERE tenant_id = %s AND state IN ('pending', 'claimed')",
            (tenant_id,),
        )
        return int(cur.fetchone()[0])


def list_pending(
    tenant_id: str,
    session_filter: Optional[str] = None,
    config: Optional[dict] = None,
) -> List[Dict[str, Any]]:
    """List pending completions for a tenant (optionally for one session).
    Non-terminal rows; used by diagnostics and a future delivery loop."""
    with _connect(config) as conn, conn.cursor() as cur:
        if session_filter is not None:
            cur.execute(
                "SELECT * FROM delegation_completions \
                 WHERE tenant_id = %s AND parent_session_id = %s \
                   AND state IN ('pending', 'claimed') ORDER BY id",
                (tenant_id, session_filter),
            )
        else:
            cur.execute(
                "SELECT * FROM delegation_completions \
                 WHERE tenant_id = %s AND state IN ('pending', 'claimed') \
                 ORDER BY id",
                (tenant_id,),
            )
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]