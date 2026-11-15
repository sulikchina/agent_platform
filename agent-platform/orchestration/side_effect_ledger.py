"""The side-effect ledger (roadmap Stage 3, "orchestration/side_effect_ledger"; docs/recovery-semantics.md §1-§4, §7).

Three tables in the run's checkpoint file, on their own connection:
- side_effects: one row per operation key. It is written `pending` and committed before the action runs, and becomes
  `done`, with the result, only once the action succeeded. A failure leaves it `pending`, so the next time its key
  comes up it is reconciled as after a crash (§2, §4). `attempts` counts the times the action was started, each
  counted before it starts: an approval of a reconcile pause covers one attempt (§5).
- model_calls: one row per request to the model. It is `pending` before the request is sent and `done`, with the
  usage, the cost, the message id, the model that answered and its thinking tokens, once the reply is recorded. It
  becomes `error` only when the server answered with an error status (§7); any other failure leaves it `pending`,
  reported as possibly billed.
- executions (Stage 6, docs/stage6-plan.md §4.6): the execution-event log, append-only. A `start` just before a side
  effect runs and an `end` (`ok` or `error`) just after it, each with its key and attempt. side_effects keeps only a
  key's last state, so it cannot show an action that ran twice; this log can. It records and decides nothing.

Every write is committed before its method returns, so a crash right after it keeps it.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS side_effects (
    key TEXT PRIMARY KEY, thread_id TEXT NOT NULL, task_id TEXT NOT NULL, node TEXT NOT NULL,
    operation TEXT NOT NULL, payload_hash TEXT NOT NULL, branch TEXT, op_seq INTEGER, path TEXT,
    content_sha256 TEXT, status TEXT NOT NULL CHECK (status IN ('pending', 'done')), result TEXT,
    correlation_id TEXT, created_at TEXT NOT NULL, done_at TEXT, attempts INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS model_calls (
    id INTEGER PRIMARY KEY AUTOINCREMENT, thread_id TEXT NOT NULL, task_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'done', 'error')), message_id TEXT,
    input_tokens INTEGER, cache_write_tokens INTEGER, cache_read_tokens INTEGER, output_tokens INTEGER,
    cost_usd REAL, started_at TEXT NOT NULL, done_at TEXT, model TEXT, thinking_tokens INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS executions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT NOT NULL, thread_id TEXT NOT NULL, operation TEXT NOT NULL,
    attempt INTEGER NOT NULL, phase TEXT NOT NULL CHECK (phase IN ('start', 'end')),
    outcome TEXT CHECK (outcome IN ('ok', 'error')), at TEXT NOT NULL);
"""
# model_calls' columns added for the Haiku 5.5 trial (docs/haiku-5-5-plan.md §3.3), last, as ALTER TABLE adds them.
MODEL_CALL_COLUMNS = {"model": "TEXT", "thinking_tokens": "INTEGER NOT NULL DEFAULT 0"}
# The fields a caller gives begin(); status and the timestamps are the ledger's own.
ROW_FIELDS = ("key", "thread_id", "task_id", "node", "operation", "payload_hash", "branch", "op_seq", "path",
              "content_sha256", "correlation_id")
# v0's usage keys (orchestration/v0/agent.py, PRICE_PER_MTOK) and their columns.
USAGE_COLUMNS = {"input": "input_tokens", "cache_write": "cache_write_tokens", "cache_read": "cache_read_tokens",
                 "output": "output_tokens"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def payload_hash(payload: dict[str, Any]) -> str:
    """sha256 of the payload as canonical JSON, so the order of its keys never changes the key."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def operation_key(thread_id: str, task_id: str, node: str, operation: str, payload: dict[str, Any]) -> str:
    """The roadmap's task_id + node + operation + payload_hash, plus the thread, so one ledger never mixes runs (§3)."""
    joined = "|".join([thread_id, task_id, node, operation, payload_hash(payload)])
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def duplicates(rows: list[dict[str, Any]]) -> list[str]:
    """The keys of an execution-event log (its rows, in order) whose action started again after an attempt of it had
    ended `ok`: an action allowed at most once (§2) that ran a second time. A retry after a failure, or after a crash
    that left the outcome unlogged, is not one. A pure function, so the metrics can apply it to rows read read-only."""
    succeeded: set[str] = set()
    found: list[str] = []
    for row in rows:
        if row["phase"] == "start" and row["key"] in succeeded and row["key"] not in found:
            found.append(row["key"])
        elif row["phase"] == "end" and row["outcome"] == "ok":
            succeeded.add(row["key"])
    return found


class Ledger:
    """The two tables, on a connection of their own to `db_path` (the run's checkpoints.sqlite).

    check_same_thread=False, as for the checkpointer: LangGraph may run a node in a worker thread, and the nodes of
    one thread never run at the same time."""

    def __init__(self, db_path: Path) -> None:
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        columns = {row["name"] for row in self.conn.execute("PRAGMA table_info(side_effects)")}
        if "attempts" not in columns:           # a run folder written before the attempts were counted
            with self.conn:
                self.conn.execute("ALTER TABLE side_effects ADD COLUMN attempts INTEGER NOT NULL DEFAULT 1")
        columns = {row["name"] for row in self.conn.execute("PRAGMA table_info(model_calls)")}
        for column, definition in MODEL_CALL_COLUMNS.items():
            if column not in columns:           # a run folder written before the Haiku 5.5 trial (Stage 3's)
                with self.conn:
                    self.conn.execute(f"ALTER TABLE model_calls ADD COLUMN {column} {definition}")

    # side effects

    def get(self, key: str) -> dict[str, Any] | None:
        row = self.conn.execute("SELECT * FROM side_effects WHERE key = ?", (key,)).fetchone()
        return dict(row) if row is not None else None

    def begin(self, row: dict[str, Any]) -> dict[str, Any]:
        """Writes a pending row and commits it, before the action runs."""
        unknown = set(row) - set(ROW_FIELDS)
        if unknown:
            raise ValueError(f"unknown side-effect fields: {sorted(unknown)}")
        values = {name: row.get(name) for name in ROW_FIELDS} | {"status": "pending", "created_at": _now()}
        columns = ", ".join(values)
        with self.conn:
            self.conn.execute(f"INSERT INTO side_effects ({columns}) VALUES ({', '.join('?' * len(values))})",
                              tuple(values.values()))
        return self.get(row["key"])

    def finish(self, key: str, result: str) -> None:
        """Marks a pending row done with its result. Only after a success: done always means it succeeded."""
        with self.conn:
            updated = self.conn.execute(
                "UPDATE side_effects SET status = 'done', result = ?, done_at = ? WHERE key = ? AND status = 'pending'",
                (result, _now(), key)).rowcount
        if updated != 1:
            raise ValueError(f"no pending side effect has this key: {key}")

    def retry(self, key: str) -> int:
        """Counts one more attempt of a pending action and commits it, before the action starts again; returns the
        count. begin() counts the first attempt."""
        with self.conn:
            updated = self.conn.execute("UPDATE side_effects SET attempts = attempts + 1 WHERE key = ? "
                                        "AND status = 'pending'", (key,)).rowcount
        if updated != 1:
            raise ValueError(f"no pending side effect has this key: {key}")
        return self.get(key)["attempts"]

    def written_paths(self, thread_id: str) -> set[str]:
        """The path of every write_file row of the thread, pending or done: a pending write may have happened."""
        rows = self.conn.execute("SELECT path FROM side_effects WHERE thread_id = ? AND operation = 'write_file' "
                                 "AND path IS NOT NULL", (thread_id,))
        return {row["path"] for row in rows}

    def counts(self, thread_id: str) -> dict[str, int]:
        """The thread's side effects by status, for the run record."""
        counts = dict.fromkeys(("pending", "done"), 0)
        for row in self.conn.execute("SELECT status, COUNT(*) AS n FROM side_effects WHERE thread_id = ? "
                                     "GROUP BY status", (thread_id,)):
            counts[row["status"]] = row["n"]
        return counts

    # the execution-event log (Stage 6)

    def started(self, key: str) -> None:
        """A start of the action under `key`, at the attempt its row counts; committed before the action runs."""
        self._execution(key, "start", None)

    def ended(self, key: str, ok: bool) -> None:
        """The end of that attempt, `ok` or `error`; committed as soon as the action returned or raised."""
        self._execution(key, "end", "ok" if ok else "error")

    def _execution(self, key: str, phase: str, outcome: str | None) -> None:
        row = self.get(key)
        if row is None:
            raise ValueError(f"no side effect has this key: {key}")
        with self.conn:
            self.conn.execute("INSERT INTO executions (key, thread_id, operation, attempt, phase, outcome, at) "
                              "VALUES (?, ?, ?, ?, ?, ?, ?)",
                              (key, row["thread_id"], row["operation"], row["attempts"], phase, outcome, _now()))

    def executions(self, thread_id: str) -> list[dict[str, Any]]:
        """The thread's execution-event log, in order."""
        rows = self.conn.execute("SELECT * FROM executions WHERE thread_id = ? ORDER BY id", (thread_id,))
        return [dict(row) for row in rows]

    # model calls

    def start_model_call(self, thread_id: str, task_id: str) -> int:
        """A pending row, committed before the request is sent; returns its id."""
        with self.conn:
            cursor = self.conn.execute("INSERT INTO model_calls (thread_id, task_id, status, started_at) "
                                       "VALUES (?, ?, 'pending', ?)", (thread_id, task_id, _now()))
        return cursor.lastrowid

    def finish_model_call(self, row_id: int, message_id: str | None, usage: dict[str, int], cost: float,
                          model: str | None = None, thinking_tokens: int = 0) -> None:
        """The reply's id, usage (v0's keys), cost, model and thinking tokens, once the reply is recorded."""
        columns = ", ".join(f"{column} = ?" for column in USAGE_COLUMNS.values())
        with self.conn:
            self.conn.execute(f"UPDATE model_calls SET status = 'done', message_id = ?, {columns}, cost_usd = ?, "
                              "model = ?, thinking_tokens = ?, done_at = ? WHERE id = ?",
                              (message_id, *(usage[key] for key in USAGE_COLUMNS), cost, model, thinking_tokens,
                               _now(), row_id))

    def fail_model_call(self, row_id: int, exc: BaseException) -> None:
        """`error`, with no cost, only when the server answered with an error status (anthropic.APIStatusError, e.g.
        400 or 429). Any other exception (a timeout, a dropped connection, anything else) leaves the row pending: the
        request may have reached the server and been processed (§7)."""
        import anthropic        # only a failed call needs the SDK's error classes

        if isinstance(exc, anthropic.APIStatusError):
            with self.conn:
                self.conn.execute("UPDATE model_calls SET status = 'error', done_at = ? WHERE id = ?",
                                  (_now(), row_id))

    def usage(self, thread_id: str) -> dict[str, int]:
        """The sums over the thread's done calls, with v0's keys."""
        sums = ", ".join(f"COALESCE(SUM({column}), 0)" for column in USAGE_COLUMNS.values())
        row = self.conn.execute(f"SELECT {sums} FROM model_calls WHERE thread_id = ? AND status = 'done'",
                                (thread_id,)).fetchone()
        return dict(zip(USAGE_COLUMNS, row))

    def cost(self, thread_id: str) -> float:
        """The sum of the costs recorded for the thread's done calls, each priced on its own card."""
        return self.conn.execute("SELECT COALESCE(SUM(cost_usd), 0) FROM model_calls WHERE thread_id = ? "
                                 "AND status = 'done'", (thread_id,)).fetchone()[0]

    def models(self, thread_id: str) -> list[str]:
        """The models that answered the thread's done calls, as their replies name them, sorted."""
        rows = self.conn.execute("SELECT DISTINCT model FROM model_calls WHERE thread_id = ? AND status = 'done' "
                                 "AND model IS NOT NULL ORDER BY model", (thread_id,))
        return [row["model"] for row in rows]

    def thinking_tokens(self, thread_id: str) -> int:
        """The thinking tokens of the thread's done calls (they are part of their output tokens)."""
        return self.conn.execute("SELECT COALESCE(SUM(thinking_tokens), 0) FROM model_calls WHERE thread_id = ? "
                                 "AND status = 'done'", (thread_id,)).fetchone()[0]

    def calls(self, thread_id: str) -> int:
        """The thread's done calls: its turns, as far as the ledger knows them (a reply lost in a crash counts too)."""
        return self.conn.execute("SELECT COUNT(*) FROM model_calls WHERE thread_id = ? AND status = 'done'",
                                 (thread_id,)).fetchone()[0]

    def possibly_billed(self, thread_id: str) -> int:
        """Requests of the thread with no recorded reply: their cost is unknown."""
        return self.conn.execute("SELECT COUNT(*) FROM model_calls WHERE thread_id = ? AND status = 'pending'",
                                 (thread_id,)).fetchone()[0]

    def close(self) -> None:
        self.conn.close()
