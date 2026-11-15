"""v1's checkpointer, and the lock that keeps one process per thread (docs/recovery-semantics.md §1, §4).

The checkpoints live in <run_dir>/checkpoints.sqlite, in the git-ignored run folder: they hold the conversation, so
the product's code. SQLite now, Postgres at the server step (decision D2); only this module knows which.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver

CHECKPOINTS = "checkpoints.sqlite"


class ThreadBusy(Exception):
    """Another process is running this thread. Nothing of the refused call ran."""


@contextmanager
def open_checkpointer(run_dir: Path) -> Iterator[SqliteSaver]:
    """SqliteSaver on its own connection to run_dir/checkpoints.sqlite, closed afterwards. It keeps the default
    JsonPlusSerializer, which never falls back to pickle (THREAT_MODEL T14)."""
    run_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(run_dir / CHECKPOINTS, check_same_thread=False)
    try:
        yield SqliteSaver(conn)
    finally:
        conn.close()


if sys.platform == "win32":
    import msvcrt

    def _lock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)            # msvcrt locks from the current position
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)  # without waiting: OSError if another process holds it

    def _unlock(fd: int) -> None:
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
else:
    import fcntl

    def _lock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _unlock(fd: int) -> None:
        fcntl.flock(fd, fcntl.LOCK_UN)


@contextmanager
def thread_lock(run_dir: Path, thread_id: str) -> Iterator[None]:
    """An exclusive lock on run_dir/locks/<sha256(thread_id)[:16]>.lock, taken without waiting; ThreadBusy if another
    process holds it. The operating system releases it when the process ends, even in a crash, so a crashed thread
    can always be resumed."""
    locks = run_dir / "locks"
    locks.mkdir(parents=True, exist_ok=True)
    fd = os.open(locks / f"{hashlib.sha256(thread_id.encode('utf-8')).hexdigest()[:16]}.lock",
                 os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            _lock(fd)
        except OSError as e:
            raise ThreadBusy(f"another process is running thread {thread_id}") from e
        try:
            yield
        finally:
            _unlock(fd)
    finally:
        os.close(fd)
