"""Local, metadata-only accounting for Constellation's SDK operations."""
from __future__ import annotations

import math
import sqlite3
import uuid
from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from pathlib import Path

ACTOR: ContextVar[str | None] = ContextVar("usage_actor", default=None)
REPORT: ContextVar[Callable[[dict], None] | None] = ContextVar("usage_report", default=None)
OPERATIONS = ("chat", "audie", "ingest", "update", "health")


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def account_key(account: object) -> str | None:
    if not isinstance(account, dict):
        return None
    host, login = account.get("host"), account.get("login")
    if not isinstance(host, str) or not isinstance(login, str) or not host or not login:
        return None
    return f"{host.lower()}/{login.lower()}"


def quantity(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) and value >= 0 else None


def quota_snapshot(snapshots: dict) -> dict:
    if not snapshots:
        raise ValueError("The provider did not return quota data.")
    bucket = "premium_interactions" if "premium_interactions" in snapshots else next(
        (key for key, value in snapshots.items() if not value.get("isUnlimitedEntitlement")),
        next(iter(snapshots)))
    raw = snapshots[bucket]
    unlimited = raw.get("isUnlimitedEntitlement") is True
    percentage = quantity(raw.get("remainingPercentage"))
    if raw.get("remainingPercentage") is not None and (percentage is None or percentage > 100):
        raise ValueError("The provider returned an invalid remaining percentage.")
    entitlement, used = quantity(raw.get("entitlementRequests")), quantity(raw.get("usedRequests"))
    if not unlimited and percentage is None and (entitlement is None or used is None):
        raise ValueError("The provider did not return a usable allowance.")
    reset = raw.get("resetDate")
    try:
        if not isinstance(reset, str) or datetime.fromisoformat(reset.replace("Z", "+00:00")) <= datetime.now(timezone.utc):
            reset = None
    except (ValueError, TypeError):
        reset = None
    return {
        "status": "available", "bucket": bucket, "unlimited": unlimited,
        "remaining_percentage": None if unlimited else percentage,
        "entitlement": None if unlimited else entitlement, "used": used,
        "remaining": max(0, entitlement - used) if not unlimited and entitlement is not None and used is not None else None,
        "overage": quantity(raw.get("overage")), "reset_at": reset,
        "reset_note": None if reset else "The provider did not supply a future reset date.",
        "unit": "provider quota units", "fetched_at": now(),
        "scope": "Account-wide, including usage outside Constellation.",
    }


class UsageStore:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def db(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS operations (
                    id TEXT PRIMARY KEY, actor TEXT NOT NULL, account TEXT NOT NULL,
                    operation TEXT NOT NULL, workspace TEXT NOT NULL,
                    started_at TEXT NOT NULL, finished_at TEXT, status TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS usage_actor_date ON operations(actor, started_at);
                CREATE TABLE IF NOT EXISTS calls (
                    id TEXT PRIMARY KEY, operation_id TEXT NOT NULL REFERENCES operations(id),
                    at TEXT NOT NULL, model TEXT NOT NULL, credits REAL,
                    input_tokens INTEGER, output_tokens INTEGER,
                    cache_read_tokens INTEGER, cache_write_tokens INTEGER);
                CREATE INDEX IF NOT EXISTS usage_call_operation ON calls(operation_id);
                CREATE TABLE IF NOT EXISTS accounting_gaps (
                    operation_id TEXT PRIMARY KEY REFERENCES operations(id));
            """)
            with db:
                yield db
        finally:
            db.close()

    def recover(self) -> None:
        with self.db() as db:
            db.execute("UPDATE operations SET status='interrupted', finished_at=? WHERE status='running'", (now(),))

    def begin(self, actor: str, account: str, operation: str, workspace: str) -> str:
        if operation not in OPERATIONS or not actor or not account:
            raise ValueError("A verified actor, billing account and supported usage operation are required.")
        identifier = uuid.uuid4().hex
        with self.db() as db:
            db.execute("INSERT INTO operations VALUES (?,?,?,?,?,?,NULL,'running')",
                       (identifier, actor, account, operation, workspace, now()))
        return identifier

    def finish(self, identifier: str, status: str, *, incomplete: bool = False) -> None:
        if status not in ("completed", "failed"):
            raise ValueError("Invalid usage operation outcome.")
        with self.db() as db:
            db.execute("UPDATE operations SET status=?, finished_at=? WHERE id=?", (status, now(), identifier))
            if incomplete:
                db.execute("INSERT OR IGNORE INTO accounting_gaps VALUES (?)", (identifier,))

    def record(self, identifier: str, event) -> None:
        from copilot.session_events import AssistantUsageData

        data = event.data
        if not isinstance(data, AssistantUsageData):
            return
        identity = data.accounting
        event_id = (f"{identity.source_session_id}/{identity.usage_id}" if identity else
                    f"{identifier}/{data.api_call_id or event.id}")
        values = []
        for value in (data.input_tokens, data.output_tokens, data.cache_read_tokens, data.cache_write_tokens):
            number = quantity(value)
            if value is not None and (number is None or not number.is_integer()):
                raise ValueError("The provider returned an invalid token count.")
            values.append(int(number) if number is not None else None)
        credits = None
        if data.copilot_usage is not None:
            amount = quantity(data.copilot_usage.total_nano_aiu)
            if amount is None:
                raise ValueError("The provider returned an invalid credit amount.")
            credits = amount / 1_000_000_000
        row = (identifier, data.model, credits, *values)
        with self.db() as db:
            old = db.execute("""SELECT operation_id,model,credits,input_tokens,output_tokens,
                               cache_read_tokens,cache_write_tokens FROM calls WHERE id=?""", (event_id,)).fetchone()
            if old:
                if tuple(old)[1:] != row[1:]:
                    raise ValueError("Conflicting provider usage event identity.")
                return
            db.execute("INSERT INTO calls VALUES (?,?,?,?,?,?,?,?,?)", (event_id, identifier, now(), *row[1:]))

    def operation_summary(self, identifier: str) -> dict:
        with self.db() as db:
            row = db.execute("""
                SELECT o.id,COUNT(c.id) AS calls,SUM(c.credits) AS credits,
                    COUNT(c.credits) AS credit_reports,COUNT(c.id)-COUNT(c.credits) AS unreported_calls,
                    EXISTS(SELECT 1 FROM accounting_gaps g WHERE g.operation_id=o.id) AS incomplete
                FROM operations o LEFT JOIN calls c ON c.operation_id=o.id
                WHERE o.id=? GROUP BY o.id""", (identifier,)).fetchone()
        if row is None:
            raise ValueError("Usage operation not found.")
        result = dict(row)
        result["credits_status"] = ("unreported" if result["credits"] is None else
                                    "partial" if result["unreported_calls"] or result["incomplete"] else "complete")
        return result

    def summary(self, actor: str, period: str = "month") -> dict:
        current = datetime.now(timezone.utc)
        starts = {"month": current.replace(day=1, hour=0, minute=0, second=0, microsecond=0),
                  "7d": current - timedelta(days=7), "30d": current - timedelta(days=30),
                  "all": datetime.min.replace(tzinfo=timezone.utc)}
        if period not in starts:
            raise ValueError("Choose this month, 7 days, 30 days, or all time.")
        params = (actor, starts[period].isoformat())
        with self.db() as db:
            totals = dict(db.execute("""
                SELECT COUNT(*) AS operations,
                    SUM(status='completed') AS completed, SUM(status IN ('failed','interrupted')) AS failed,
                    SUM(status='running') AS running, MIN(started_at) AS period_started_at,
                    SUM(EXISTS(SELECT 1 FROM accounting_gaps g WHERE g.operation_id=o.id)) AS incomplete_operations,
                    SUM(NOT EXISTS(SELECT 1 FROM calls c WHERE c.operation_id=o.id)) AS unreported_operations
                FROM operations o WHERE actor=? AND started_at>=?""", params).fetchone())
            metered = dict(db.execute("""
                SELECT COUNT(*) AS calls, SUM(c.credits) AS credits, COUNT(c.credits) AS credit_reports,
                    SUM(c.input_tokens) AS input_tokens, SUM(c.output_tokens) AS output_tokens,
                    SUM(c.cache_read_tokens) AS cache_read_tokens, SUM(c.cache_write_tokens) AS cache_write_tokens,
                    SUM(c.credits IS NULL) AS unreported_calls
                FROM calls c JOIN operations o ON o.id=c.operation_id
                WHERE o.actor=? AND o.started_at>=?""", params).fetchone())
            breakdown = [dict(row) for row in db.execute("""
                SELECT o.operation,COUNT(DISTINCT o.id) AS operations,COUNT(c.id) AS calls,SUM(c.credits) AS credits
                FROM operations o LEFT JOIN calls c ON c.operation_id=o.id
                WHERE o.actor=? AND o.started_at>=? GROUP BY o.operation""", params)]
            models = [dict(row) for row in db.execute("""
                SELECT c.model,COUNT(*) AS calls,SUM(c.credits) AS credits,
                    COUNT(*)-COUNT(c.credits) AS unreported_calls
                FROM calls c JOIN operations o ON o.id=c.operation_id
                WHERE o.actor=? AND o.started_at>=? GROUP BY c.model ORDER BY calls DESC""", params)]
            daily = [dict(row) for row in db.execute("""
                SELECT substr(o.started_at,1,10) AS day,COUNT(DISTINCT o.id) AS operations,SUM(c.credits) AS credits
                FROM operations o LEFT JOIN calls c ON c.operation_id=o.id
                WHERE o.actor=? AND o.started_at>=? GROUP BY day ORDER BY day DESC LIMIT 31""", params)][::-1]
            recent = [dict(row) for row in db.execute("""
                SELECT o.id,o.operation,o.status,o.started_at,o.finished_at,COUNT(c.id) AS calls,
                    SUM(c.credits) AS credits,SUM(c.input_tokens) AS input_tokens,SUM(c.output_tokens) AS output_tokens,
                    COUNT(c.id)-COUNT(c.credits) AS unreported_calls,
                    EXISTS(SELECT 1 FROM accounting_gaps g WHERE g.operation_id=o.id) AS incomplete,
                    GROUP_CONCAT(DISTINCT c.model) AS models
                FROM operations o LEFT JOIN calls c ON c.operation_id=o.id
                WHERE o.actor=? AND o.started_at>=? GROUP BY o.id ORDER BY o.started_at DESC LIMIT 50""", params)]
            first = db.execute("SELECT MIN(started_at) FROM operations WHERE actor=?", (actor,)).fetchone()[0]
        for key in ("completed", "failed", "running", "unreported_operations", "incomplete_operations"):
            totals[key] = totals[key] or 0
        metered["unreported_calls"] = metered["unreported_calls"] or 0
        return {"period": period, "tracking_since": first, "totals": totals | metered,
                "breakdown": breakdown, "models": models, "daily": daily, "recent": recent}
