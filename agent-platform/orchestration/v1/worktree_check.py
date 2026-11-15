"""The time-travel check (docs/recovery-semantics.md §6): what in the worktree differs from what a checkpoint expects.

LangGraph re-runs the nodes after a past checkpoint and undoes nothing, so a replay is allowed only while the disk
holds what that checkpoint expects. The paths come from three sources: the checkpoint's file_hashes, the paths the
ledger shows as written in the thread, and `git status` with untracked and ignored files. Only the scan of the
worktree finds a change made outside the agent, which neither the ledger nor the map saw.

The expected content is the hash in file_hashes; for any other path, the base commit's version, or no file if the
base commit has none. The agent never commits, so the base commit is the worktree's HEAD, and "clean in git" means
equal to it (git also handles line endings).
"""

from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path


def file_sha256(path: Path) -> str | None:
    """The file's sha256, or None if there is no file to read."""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _status(root: Path) -> dict[str, str]:
    """Every path git lists as differing from HEAD, untracked and ignored ones included, with its status code. Read
    only: --no-optional-locks keeps git from refreshing the index."""
    out = subprocess.run(["git", "--no-optional-locks", "-C", str(root), "status", "--porcelain", "-z",
                          "--untracked-files=all", "--ignored"], capture_output=True, check=True).stdout
    fields = out.decode("utf-8", errors="replace").split("\0")
    listed: dict[str, str] = {}
    entries = iter(fields)
    for entry in entries:
        if not entry:
            continue
        code, path = entry[:2], entry[3:]
        listed[path] = code
        if code[0] in "RC":                     # a rename or copy: the next field is the original path
            listed[next(entries)] = code
    return listed


def _what(code: str) -> str:
    if code == "??":
        return "a new file, not in the base commit"
    if code == "!!":
        return "a new ignored file, not in the base commit"
    return f"changed against the base commit (git status {code.strip()})"


def differences(root: Path, expected: dict[str, str], ledger_paths: set[str]) -> list[str]:
    """One line per path whose content differs from what the checkpoint expects: "<path>: <what differs>".

    - every path in `expected` must hold content with that sha256 (missing counts as different);
    - every other path that `git status --porcelain -z --untracked-files=all --ignored` lists, or that the ledger
      wrote, must be clean in git.
    """
    listed = _status(root)
    found: list[str] = []
    for path in sorted(set(expected) | set(listed) | set(ledger_paths)):
        if path in expected:
            actual = file_sha256(root / path)
            if actual is None:
                found.append(f"{path}: missing, but the checkpoint expects the content the agent wrote")
            elif actual != expected[path]:
                found.append(f"{path}: other content than the agent wrote before the checkpoint")
        elif path in listed:
            found.append(f"{path}: {_what(listed[path])}")
    return found
