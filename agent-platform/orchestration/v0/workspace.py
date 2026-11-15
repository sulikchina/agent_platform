"""v0 agent tools: everything the agent can do goes through this class.

There is deliberately no shell tool. The only process the agent can start is
the fixed test command, which runs in the Stage 2 sandbox (never on the host),
and every path is confined to the task's worktree.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__",
             ".pytest_cache", ".mypy_cache", ".ruff_cache"}
MAX_READ_LINES = 400
MAX_LIST_ENTRIES = 300
MAX_TEST_OUTPUT_CHARS = 6000


class WorkspaceError(Exception):
    """A tool call the agent is not allowed to make; reported back as is_error."""


class Sandbox(Protocol):
    """sandbox/executor.py's SandboxExecutor for this worktree (a fake in the offline tests). Its errors
    (Docker failing) are not the agent's and are not caught here: they stop the run."""

    def run(self, argv: list[str], timeout_s: float | None = None, env: dict[str, str] | None = None,
            task_id: str | None = None, workdir: str | None = None) -> Any: ...


@dataclass
class Workspace:
    root: Path              # the task's git worktree (never the original repo)
    sandbox: Sandbox        # where the test command runs
    test_args: list[str]    # fixed pytest arguments
    test_env: dict[str, str] = field(default_factory=dict)  # e.g. PYTHONPATH, as seen inside the sandbox
    test_cwd: str = "api"   # run tests from here, relative to root
    test_timeout_s: int = 300
    task_id: str | None = None          # for the sandbox's action log
    writes: list[str] = field(default_factory=list)

    def _resolve(self, rel: str) -> Path:
        root = self.root.resolve()
        path = (root / rel).resolve()
        if path != root and root not in path.parents:
            raise WorkspaceError(f"path is outside the workspace: {rel}")
        if ".git" in path.relative_to(root).parts:
            raise WorkspaceError(f"access to .git is not allowed: {rel}")
        return path

    def list_files(self, path: str = ".", max_depth: int = 2) -> str:
        base = self._resolve(path)
        if not base.is_dir():
            raise WorkspaceError(f"not a directory: {path}")
        root = self.root.resolve()
        entries: list[str] = []
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
            depth = len(Path(dirpath).relative_to(base).parts)
            if depth >= max_depth:
                dirnames[:] = []
            rel_dir = Path(dirpath).relative_to(root)
            entries += [f"{(rel_dir / d).as_posix()}/" for d in dirnames]
            entries += [(rel_dir / f).as_posix() for f in sorted(filenames)]
            if len(entries) > MAX_LIST_ENTRIES:
                return "\n".join(entries[:MAX_LIST_ENTRIES]) + "\n... (truncated)"
        return "\n".join(entries) or "(empty)"

    def read_file(self, path: str, start_line: int = 1, end_line: int | None = None) -> str:
        target = self._resolve(path)
        if not target.is_file():
            raise WorkspaceError(f"not a file: {path}")
        if end_line is not None and end_line < start_line:
            raise WorkspaceError(f"end_line ({end_line}) is before start_line ({start_line})")
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        start = max(start_line, 1)
        last_allowed = start - 1 + MAX_READ_LINES
        end = min(end_line if end_line is not None else last_allowed, last_allowed, len(lines))
        body = "\n".join(f"{n:5d}  {lines[n - 1]}" for n in range(start, end + 1))
        more = len(lines) - end
        return body + (f"\n... ({more} more lines; call again with start_line={end + 1})" if more > 0 else "")

    def write_file(self, path: str, content: str) -> str:
        target = self._resolve(path)
        rel_parts = target.relative_to(self.root.resolve()).parts
        if any(part in SKIP_DIRS for part in rel_parts) or target.name.startswith(".env"):
            raise WorkspaceError(f"writing here is not allowed: {path}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")
        self.writes.append(Path(*rel_parts).as_posix())
        return f"wrote {len(content.splitlines())} lines to {path}"

    def run_tests(self) -> str:
        result = self.sandbox.run(["python", "-m", "pytest", *self.test_args], timeout_s=self.test_timeout_s,
                                  env=self.test_env, task_id=self.task_id, workdir=self.test_cwd)
        if result.timed_out:
            return f"exit_code=timeout (>{self.test_timeout_s}s)"
        output = (result.stdout + result.stderr).strip()
        if len(output) > MAX_TEST_OUTPUT_CHARS:
            output = "... (truncated)\n" + output[-MAX_TEST_OUTPUT_CHARS:]
        return f"exit_code={result.exit_code}\n{output}"
