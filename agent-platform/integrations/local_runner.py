"""A task of the local task flow, phase by phase (outside the roadmap: a proposal; docs/local-tasks.md).

A task is the user's statement of what to change in a project. It is worked on a clone of the project's last commit in
the task's own folder (runs/<project id>/<task id>/worktree), never in the project folder, with the coder's provider
driving v1's loop (integrations/local_run.py). Its record, task.json, is written after every step, so a task stopped
anywhere (a shutdown, a pause for the owner's approval, a provider that could not answer, a used-up budget) goes on
from where it stopped with `task continue`: nothing done is done again, and nothing whose outcome is not known is sent
again.

Phases, each kept in task.json as it ends:
- `code`: v1's loop with the coder's provider, until the coder finishes, a pause waits for the owner, the provider
  stops, or a budget ends;
- `test<n>`: the project's tests in the Docker sandbox on the clone (read-only), with the clone's state they saw;
- `review<n>`: the reviewer's verdict on the statement, the change, the tests' result and the coder's report;
- `fix<n>`: a new coder thread with the tests' and the reviewer's findings, within the limits (`review_rounds`),
  then `test<n+1>` and `review<n+1>` again.
**Completed** only when the last tests passed and the last review approved, both on the clone as it is now; any
other end is **not completed**, with the reason (`completion`).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from integrations import local_handover, local_run
from v1.checkpoints import ThreadBusy, thread_lock  # noqa: E402  (local_run put orchestration/ on the path)
from integrations.local_accounts import is_dotenv
from integrations.local_lite import (NOT_RUN_CODES, EnvironmentNotReady, command_text, not_run_reason,  # noqa: E402
                                     ready_image)
from workspace import MAX_TEST_OUTPUT_CHARS, Workspace, WorkspaceError  # noqa: E402  (v0, on the path via local_run)
from integrations.local_projects import ROLES, Choice, ProjectError, Projects, Role, now, read_json, write_json
from integrations.local_review import (MAX_DIFF, UnreadableVerdict, change_of, fix_prompt, parse_verdict,
                                       review_packet, test_result, tree_sha256)

FINAL = ("completed", "not_completed")
# A thread that finished, or ran out of turns or time, goes on to the tests and the review (its work is in the clone);
# any other end (a file changed behind the agent's back, a refusal) ends the task not completed.
CODER_GOES_ON = ("finished", "budget_turns", "budget_time")

PLATFORM = Path(__file__).resolve().parents[1]
TASK_SCHEMA = 1
TASK_ID = re.compile(r"^t\d{8}-\d{4}-[0-9a-f]{4}$")
CONTAINER_ROOT = "/workspace"            # sandbox/policy.yaml's workspace.container_path
SANDBOX_LABEL = "agent-platform.sandbox=1"   # sandbox/policy.yaml's cleanup.label: every sandbox container carries it
TASK_PROMPT = """The user's task for this project (you work in a git checkout of its last commit, {commit}):

{statement}

The project's tests run with `python -m pytest {args}` from `{cwd}` (your run_tests tool), in a sandbox. Make the
change the task asks for, run the tests, and finish with a short report of what you changed and what the tests said."""
LITE_TASK_PROMPT = """The user's task for this project (you work in a git checkout of its last commit, {commit}):

{statement}

The project's tests run with its own command, `{command}`, from `{cwd}` (your run_tests tool; not pytest), in a
sandbox with the test environment the user approved. Make the change the task asks for, run the tests, and finish with
a short report of what you changed and what the tests said. If run_tests says the tests did not run, say so: never
report tests as passing that did not run."""


class TaskError(Exception):
    """A task that cannot go on as asked, with the reason; nothing was run."""


class TestsNotRun(WorkspaceError):
    """The tests did not run (the command's program is missing, the sandbox could not run them): never a pass. A
    WorkspaceError, so the coder's run_tests tool reports it as an error; the task's own test phase pauses on it."""


@dataclass
class LiteWorkspace(Workspace):
    """v0's Workspace with the project's own test command (Lite, local_lite.py) in place of pytest; everything else
    is v0's own, so v1's run_tests node keeps it through dataclasses.replace. Passed means exit code 0 of a run that
    happened: a program not found or not executable (126, 127, or Docker's own refusal) is TestsNotRun."""
    test_command: list[str] = field(default_factory=list)

    def run_tests(self) -> str:
        import sys
        if str(PLATFORM) not in sys.path:
            sys.path.insert(0, str(PLATFORM))
        from sandbox.executor import SandboxError
        program = self.test_command[0] if self.test_command else ""
        if not program:
            raise TestsNotRun("the tests did not run: the project's test command is empty")
        try:
            result = self.sandbox.run(list(self.test_command), timeout_s=self.test_timeout_s, env=self.test_env,
                                      task_id=self.task_id, workdir=self.test_cwd)
        except SandboxError as exc:
            raise TestsNotRun(f"the tests did not run: {not_run_reason(str(exc), program)}") from None
        if result.timed_out:
            return f"exit_code=timeout (>{self.test_timeout_s}s)"
        if result.exit_code in NOT_RUN_CODES:
            raise TestsNotRun(f"the tests did not run: the test command's program {program!r} could not be started "
                              f"in the test environment (exit code {result.exit_code}: not found or not executable)")
        output = (result.stdout + result.stderr).strip()
        if len(output) > MAX_TEST_OUTPUT_CHARS:
            output = "... (truncated)\n" + output[-MAX_TEST_OUTPUT_CHARS:]
        return f"exit_code={result.exit_code}\n{output}"


def new_task_id() -> str:
    return f"t{datetime.now(timezone.utc):%Y%m%d-%H%M}-{secrets.token_hex(2)}"


def git(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    """git with no configuration of the user's that rewrites line endings, run on this computer: it runs nothing of
    the project's (no hooks run on clone, checkout or diff)."""
    return subprocess.run(["git", "-c", "core.autocrlf=false", "-c", "core.hooksPath=", *args], cwd=cwd,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)


def tracked_dotenv(project: Path, commit: str) -> list[str]:
    """The dotenv files the commit holds, by name only (never read)."""
    done = git("-C", str(project), "ls-tree", "-r", "--name-only", commit)
    if done.returncode != 0:
        raise TaskError(f"the project's commit {commit[:10]} cannot be listed: {done.stderr.strip()[-300:]}")
    return [name for name in done.stdout.splitlines() if is_dotenv(name.rsplit("/", 1)[-1])]


def make_clone(project: Path, commit: str, worktree: Path) -> None:
    """A clone of the project at `commit` with no link back to it: no shared objects, no remote."""
    worktree.parent.mkdir(parents=True, exist_ok=True)
    steps = [("clone", "--no-hardlinks", "--quiet", "--no-checkout", str(project), str(worktree)),
             ("-C", str(worktree), "checkout", "--quiet", "--detach", commit),
             ("-C", str(worktree), "remote", "remove", "origin"),
             ("-C", str(worktree), "config", "core.autocrlf", "false")]
    for step in steps:
        done = git(*step)
        if done.returncode != 0:
            raise TaskError(f"git {step[0] if step[0] != '-C' else step[2]} failed: {done.stderr.strip()[-300:]}")


def project_image(project: Path, commit: str, lock: str | None) -> str:
    """The sandbox's runtime image for the project's tests: the policy's pinned base, the project's requirements file
    at `commit` (or none: the test tools only) and the pinned test tools; built once with network and outside any
    sandbox run, then used by its id (sandbox/runtime.py's image, with the lock optional). Needs Docker."""
    import sys
    if str(PLATFORM) not in sys.path:
        sys.path.insert(0, str(PLATFORM))
    from sandbox.executor import _IMAGE_ID, Policy, SandboxError, _docker
    from sandbox.runtime import BUILD_TIMEOUT_S, FILES, LABEL, image_tag
    policy = Policy.load(PLATFORM / "sandbox" / "policy.yaml")
    data = b""
    if lock:
        shown = git("-C", str(project), "show", f"{commit}:{lock}")
        if shown.returncode != 0:
            raise TaskError(f"the requirements file {lock} is not in the project's commit {commit[:10]}")
        data = shown.stdout.encode("utf-8")
    dockerfile, tools = (FILES / "Dockerfile").read_bytes(), (FILES / "test-tools.txt").read_bytes()
    tag = image_tag(policy.image, dockerfile, data, tools)
    cli_env = {k: v for k, v in os.environ.items() if k not in policy.redact_env}
    try:
        found = _docker(["image", "inspect", "--format", "{{.Id}}", tag], cli_env)
        if found.returncode == 0:
            return found.stdout.strip()
        with tempfile.TemporaryDirectory() as context:
            for name, content in (("Dockerfile", dockerfile), ("requirements.lock", data), ("test-tools.txt", tools)):
                (Path(context) / name).write_bytes(content)
            built = _docker(["build", "--quiet", "--build-arg", f"BASE={policy.image}", "--label", LABEL, "--tag", tag,
                             context], cli_env, timeout=BUILD_TIMEOUT_S)
    except SandboxError as exc:
        raise TaskError(f"Docker is needed for the sandbox's tests and could not be used ({exc}); start Docker "
                        f"Desktop, then `task continue`. Nothing was sent to a provider.") from None
    image = built.stdout.strip()
    if built.returncode != 0 or not _IMAGE_ID.fullmatch(image):
        raise TaskError(f"building the sandbox's image failed: {built.stderr.strip()[-600:]}")
    return image


def tests_note(tests: Mapping[str, Any]) -> str | None:
    """What the coder's run_tests tool runs when it is not pytest (its description, v0's, names pytest)."""
    if tests.get("kind", "pytest") != "command":
        return None
    return (f"In this project `run_tests` runs the project's own test command, `{command_text(tests['command'])}`, "
            f"from `{tests['cwd']}`, not pytest; a result saying the tests did not run is never a pass.")


def remove_tree(folder: Path) -> None:
    """A folder of the flow's own removed, git's read-only files too (Windows refuses to delete those as they are)."""
    import shutil
    import stat

    def writable(function: Any, path: str, _: Any) -> None:
        os.chmod(path, stat.S_IWRITE)
        function(path)

    if folder.exists():
        shutil.rmtree(folder, onexc=writable)


def real_docker() -> Callable[[list[str]], Any]:
    """Docker as the sandbox's own calls run it (sandbox/executor.py's _docker): this computer's environment without
    the policy's secrets. Loaded at the first call, so a Runner that never checks needs no Docker."""
    def run(args: list[str]) -> Any:
        import sys
        if str(PLATFORM) not in sys.path:
            sys.path.insert(0, str(PLATFORM))
        from sandbox.executor import Policy, _docker
        policy = Policy.load(PLATFORM / "sandbox" / "policy.yaml")
        return _docker(args, {k: v for k, v in os.environ.items() if k not in policy.redact_env})
    return run


def same_path(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))


def leftover_containers(worktree: Path, docker: Callable[[list[str]], Any], label: str
                        ) -> tuple[list[tuple[str, str]], list[tuple[str, str]], str | None]:
    """This task's sandbox containers: those that ended (exited or dead) removed, the others left and named, as
    (name, state) lists; or, instead, why Docker could not say. A container is this task's only when it carries the
    sandbox's label and mounts this task's worktree at /workspace, as the executor makes it (its names are random);
    another task's, the user's own, or one running, created or paused is never touched. 2026-11-14: a task stopped
    during its tests left its exited container, which the executor removes in a `finally` a killed process never
    reaches. Run only under the task's lock, so no process of this task can be reading that container."""
    listed = docker(["ps", "-a", "--no-trunc", "--filter", f"label={label}", "--format", "{{.ID}}"])
    if listed.returncode != 0:
        return [], [], f"docker ps: {listed.stderr.strip()[-200:]}"
    ids = [line.strip() for line in listed.stdout.splitlines() if line.strip()]
    if not ids:
        return [], [], None
    shown = docker(["inspect", "--format", "{{.Id}}\t{{.Name}}\t{{.State.Status}}\t{{json .Mounts}}", *ids])
    targets = {same_path(str(worktree)), same_path(str(worktree.resolve()))}
    removed: list[tuple[str, str]] = []
    left: list[tuple[str, str]] = []
    for line in shown.stdout.splitlines():           # a container gone since `ps` is simply not in the output
        parts = line.split("\t", 3)
        if len(parts) != 4:
            continue
        container, name, state, raw = parts
        try:
            mounts = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not any(isinstance(m, dict) and m.get("Type") == "bind" and m.get("Destination") == CONTAINER_ROOT
                   and same_path(str(m.get("Source") or "")) in targets for m in mounts or []):
            continue
        name = name.lstrip("/")
        if state not in ("exited", "dead"):
            left.append((name, state))
            continue
        gone = docker(["rm", container])
        if gone.returncode == 0:
            removed.append((name, state))
        else:
            left.append((name, f"{state}, and `docker rm` failed: {gone.stderr.strip()[-120:]}"))
    return removed, left, None


def make_sandbox(record: Mapping[str, Any], run_dir: Path) -> Any:
    """The task's sandbox: Docker, the worktree mounted read-only (v1's tests never change a file behind its gate),
    no network, the policy's limits, its action log in the run folder. Its image is the approved environment when the
    project has one (that very image, never pulled or built: EnvironmentNotReady when it is not here), else the
    default built from the requirements file. The offline tests replace this function."""
    import sys
    if str(PLATFORM) not in sys.path:
        sys.path.insert(0, str(PLATFORM))
    from sandbox.executor import Policy, SandboxExecutor
    environment = record.get("environment")
    image = (ready_image(environment, real_docker()) if environment else
             project_image(Path(record["project_path"]), record["base_commit"], record["tests"]["lock"]))
    return SandboxExecutor(Policy.load(PLATFORM / "sandbox" / "policy.yaml"), run_dir / "worktree",
                           action_log=run_dir / "sandbox-actions.jsonl", image=image, read_only=True)


class Runner:
    """The task flow's tasks of one data folder: creating one, its record, and moving it on."""

    def __init__(self, projects: Projects, accounts: Callable[[str], Any],
                 sandbox: Callable[[Mapping[str, Any], Path], Any] | None = None,
                 docker: Callable[[list[str]], Any] | None = None,
                 on_event: Callable[[Mapping[str, Any], Mapping[str, Any]], None] | None = None) -> None:
        self.projects, self.accounts = projects, accounts
        self.sandbox = sandbox or make_sandbox
        self.on_event = on_event              # told each event and model step as it happens (the chat's progress)
        # The leftover check's Docker: the real one with the real sandbox; a stand-in's tests name their own, or none.
        self.docker = docker if docker is not None else (real_docker() if sandbox is None else None)

    # --- records ----------------------------------------------------------------------------------------------------
    def run_dir(self, key: str, task: str) -> Path:
        if not TASK_ID.match(task):
            raise TaskError(f"not a task id: {task!r}")
        return self.projects.runs(key) / task

    def load(self, key: str, task: str) -> dict[str, Any]:
        record = read_json(self.run_dir(key, task) / "task.json")
        if not isinstance(record, dict):
            raise TaskError(f"there is no task {task} in this project (`task list` shows them)")
        if record.get("schema") != TASK_SCHEMA:
            raise TaskError(f"task {task}'s record is not one this version reads (schema {TASK_SCHEMA})")
        return record

    def save(self, record: dict[str, Any]) -> None:
        record["updated"] = now()
        write_json(self.run_dir(record["project"], record["task"]) / "task.json", record)

    def event(self, record: dict[str, Any], what: str, **fields: Any) -> None:
        entry = {"time": now(), "event": what, **fields}
        record["events"].append(entry)
        self.tell(record, entry)

    def tell(self, record: Mapping[str, Any], entry: Mapping[str, Any]) -> None:
        """The progress listener, when there is one; what it does with it never stops the task."""
        if self.on_event is not None:
            try:
                self.on_event(record, entry)
            except Exception:  # noqa: BLE001 - a display that fails must not change the task
                pass

    # --- a new task -------------------------------------------------------------------------------------------------
    def create(self, project: Mapping[str, Any], directory: Path, commit: str, statement: str,
               allow_dotenv: bool) -> dict[str, Any]:
        statement = statement.strip()
        if not statement:
            raise TaskError("the task's statement is empty")
        found = tracked_dotenv(directory, commit)
        if found and not allow_dotenv:
            raise TaskError(f"the project's commit holds dotenv files ({', '.join(found[:5])}): a task works on a "
                            f"clone of it, so they would be there. Remove them from the commit, or pass "
                            f"--allow-dotenv-folder (they are still never read or written by the task's tools)")
        task = new_task_id()
        run_dir = self.run_dir(project["project"], task)
        if run_dir.exists():
            raise TaskError(f"the task folder {run_dir} exists already")
        record = {"schema": TASK_SCHEMA, "task": task, "project": project["project"], "project_path": str(directory),
                  "created": now(), "updated": now(), "statement": statement, "base_commit": commit,
                  "status": "starting", "reason": None, "roles": dict(project["roles"]), "role_history": [],
                  "tests": dict(project["tests"]), "environment": project.get("environment"),
                  "limits": dict(project["limits"]),
                  "conversations": {name: f"{task}-{name}" for name in ROLES},
                  "dotenv_in_commit": found, "phases": [], "model_steps": [], "events": [], "seconds": 0.0,
                  "decisions": []}
        make_clone(directory, commit, run_dir / "worktree")
        self.event(record, "created", base_commit=commit)
        self.add_phase(record, "code")
        record["status"] = "coding"
        self.save(record)
        return record

    # --- moving on --------------------------------------------------------------------------------------------------
    def requests_used(self, record: Mapping[str, Any]) -> int:
        """The model calls this task's conversations made, by the package's own records (retries and fallbacks
        included; an answer returned again for the same request id is not a call), in every profile they used."""
        names = list(record["conversations"].values())
        return sum(self.accounts(profile).task_usage(record["project_path"], names)["total"]["calls"]
                   for profile in task_profiles(record))

    def requests_left(self, record: Mapping[str, Any]) -> int:
        return record["limits"]["max_requests"] - self.requests_used(record)

    def provider_for(self, record: dict[str, Any], role: str, phase: str = "code") -> local_run.ProviderModel:
        chosen = Role.from_record(record["roles"][role])
        return local_run.ProviderModel(
            accounts=self.accounts(chosen.profile), project_dir=Path(record["project_path"]),
            conversation=record["conversations"][role], role=role, provider=chosen.choice.provider,
            model=chosen.choice.model, tag=record["task"], phase=phase,
            alternatives=tuple((alt.provider, alt.model) for alt in chosen.alternatives),
            requests_left=lambda: self.requests_left(record), journal=self.journal(record),
            tests_note=tests_note(record["tests"]),
            on_step=(lambda step: self.tell(record, {**step, "event": "model step", "step": step["event"]}))
            if self.on_event else None, codex_trial=chosen.codex_trial, effort=chosen.effort,
            handover=self.handover_brief(record, role),
            handover_due=local_handover.pending(record, role) is not None)

    def handover_brief(self, record: Mapping[str, Any], role: str) -> str | None:
        """The task's handover brief for `role` (local_handover) once the owner chose its model anew in this task
        (`task select`); None when the role never changed hands. The change as it is now is named from the clone."""
        if local_handover.handed(record, role) is None:
            return None
        try:
            diff, _ = change_of(self.worktree(record), record["base_commit"])
        except (OSError, ValueError):
            diff = None
        return local_handover.brief(record, role, diff=diff)

    def handover_done(self, record: dict[str, Any], role: str, request_id: str | None) -> None:
        """The request that carried `role`'s handover brief, once it is answered: kept in the role's change (task.json's
        role history), so the brief goes with no later resumed request; nothing else changes."""
        change = local_handover.pending(record, role)
        if change is None or not request_id:
            return
        change["handover"] = {"request_id": request_id, "time": now()}
        self.event(record, "handover", role=role, request_id=request_id)

    def record_decision(self, record: dict[str, Any], decision: Mapping[str, Any]) -> None:
        """The owner's decision on the pause the task waits at, in full, with what the pause was for (v1's record):
        kept in task.json's `decisions` before the thread takes it (a later writer's or reviewer's brief names it)."""
        pause = waiting_pause(self, record)
        if pause is not None and pause.get("id") != decision.get("approval_id"):
            return                                           # v1 refuses it (StaleDecision); nothing is kept
        entry = local_handover.decision_entry(decision, pause, now())
        record.setdefault("decisions", []).append(entry)
        self.event(record, "decision", approval_id=entry["approval_id"], decision=entry["decision"])

    def journal(self, record: Mapping[str, Any]) -> Path:
        return self.run_dir(record["project"], record["task"]) / local_run.STEPS

    def steps(self, record: Mapping[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Every model step of the task (task.json's and its journal's, each once) and the steps with no end."""
        ended, open_steps = local_run.read_steps(self.journal(record))
        return local_run.merge_steps(record["model_steps"], ended), open_steps

    @contextmanager
    def task_lock(self, record: Mapping[str, Any]) -> Iterator[None]:
        """This task, held by this process while it moves it on; the operating system frees it when the process ends.
        Another process moving the same task on meanwhile is refused, so nothing here touches what it is using."""
        try:
            with thread_lock(self.run_dir(record["project"], record["task"]), f"{record['task']}:task"):
                yield
        except ThreadBusy:
            raise TaskError(f"task {record['task']} is being moved on by another process now; nothing was done "
                            f"here (wait for it to stop, then `task status`)") from None

    def sweep(self, record: dict[str, Any]) -> list[str]:
        """Before a stopped task goes on: its own sandbox containers that no run uses any more removed, its others
        said (leftover_containers); what was done is kept as an event. Called only under task_lock."""
        if self.docker is None:
            return []
        try:
            removed, left, problem = leftover_containers(self.worktree(record), self.docker, SANDBOX_LABEL)
        except Exception as exc:  # noqa: BLE001 - a check that could not run is said, never a reason to stop
            removed, left, problem = [], [], f"{type(exc).__name__}: {exc}"
        lines = []
        if problem:
            lines.append(f"this task's leftover sandbox containers were not checked ({problem})")
        if removed:
            lines.append("removed this task's leftover sandbox container(s), which no run uses any more: "
                         + ", ".join(f"{name} ({state})" for name, state in removed))
        for name, state in left:
            lines.append(f"this task's sandbox container {name} is {state}: left as it is (it may still be in use; "
                         f"`docker rm` it once it has exited)")
        if lines:
            self.event(record, "leftover containers", removed=[name for name, _ in removed],
                       left=[f"{name} ({state})" for name, state in left], problem=problem)
            self.save(record)                # kept even when nothing else of the task moves on
        return lines

    def workspace(self, record: Mapping[str, Any], run_dir: Path | None = None) -> Any:
        """v0's Workspace for the task's clone, running `python -m pytest`; with a command of the project's own
        (Lite), local_lite's LiteWorkspace, running that command. Either way in the task's sandbox."""
        from workspace import Workspace
        run_dir = run_dir or self.run_dir(record["project"], record["task"])
        tests = record["tests"]
        common = {"root": run_dir / "worktree", "sandbox": self.sandbox(record, run_dir),
                  "test_env": {"PYTHONPATH": CONTAINER_ROOT}, "test_cwd": tests["cwd"],
                  "test_timeout_s": tests["timeout_s"], "task_id": record["task"]}
        if tests.get("kind", "pytest") == "command":
            return LiteWorkspace(test_args=[], test_command=list(tests["command"]), **common)
        return Workspace(test_args=list(tests["args"]), **common)

    def agent_for(self, record: dict[str, Any], phase: Mapping[str, Any]) -> Any:
        from v1.graph import Agent
        from agent import Budget
        left = max(1.0, record["limits"]["max_minutes"] * 60 - record["seconds"])
        turns = record["limits"]["coder_turns" if phase["name"] == "code" else "fix_turns"]
        return Agent(client=self.provider_for(record, "coder", phase["name"]), ws=self.workspace(record),
                     budget=Budget(max_turns=turns, max_cost_usd=1.0, max_seconds=left),
                     run_dir=self.run_dir(record["project"], record["task"]), run_id=record["task"],
                     task_id=phase["name"], model=local_run.MODEL)

    def prompt(self, record: Mapping[str, Any], phase: Mapping[str, Any]) -> str:
        if phase.get("prompt"):
            return phase["prompt"]
        tests = record["tests"]
        if tests.get("kind", "pytest") == "command":
            return LITE_TASK_PROMPT.format(commit=record["base_commit"][:10], statement=record["statement"],
                                           command=command_text(tests["command"]), cwd=tests["cwd"])
        return TASK_PROMPT.format(commit=record["base_commit"][:10], statement=record["statement"],
                                  args=" ".join(tests["args"]), cwd=tests["cwd"])

    def worktree(self, record: Mapping[str, Any]) -> Path:
        return self.run_dir(record["project"], record["task"]) / "worktree"

    def add_phase(self, record: dict[str, Any], kind: str, **fields: Any) -> dict[str, Any]:
        number = sum(1 for p in record["phases"] if p["name"].rstrip("0123456789") == kind) + 1
        name = kind if kind == "code" else f"{kind}{number}"
        phase = {"name": name, "status": "running", "started": now(), "ended": None, **fields}
        if kind in ("code", "fix"):
            phase.update({"thread": f"{record['task']}:{name}", "turns": 0, "files_written": [], "result": None})
        record["phases"].append(phase)
        return phase

    def end(self, record: dict[str, Any], status: str, why: str | None) -> dict[str, Any]:
        record["status"] = status
        record["reason"] = None if why is None else {"kind": status, "message": why}
        self.event(record, status, why=why)
        self.save(record)
        return record

    def advance(self, record: dict[str, Any], decision: dict[str, Any] | None = None) -> dict[str, Any]:
        """Move the task on from where it stopped, phase by phase, until it is completed or not completed, or it
        stops where only the user can go on (an approval, a provider that cannot answer, an interruption)."""
        if decision is not None:
            self.record_decision(record, decision)
        while record["status"] not in FINAL:
            phase = record["phases"][-1]
            kind = phase["name"].rstrip("0123456789")
            if phase["status"] == "running" and record["seconds"] >= record["limits"]["max_minutes"] * 60:
                # Like the request limit: the task pauses, not completed; `task limits` and `task continue` go on.
                record["status"] = "paused"
                record["reason"] = {"kind": "budget_time", "message": f"the task's working time is used up "
                                    f"({record['limits']['max_minutes']} minutes); raise it with `task limits`, then "
                                    f"continue"}
                self.event(record, "paused", kind="budget_time")
                self.save(record)
                return record
            if kind in ("code", "fix"):
                if phase["status"] == "running":
                    if not self.run_thread(record, phase, decision):
                        return record
                    decision = None
                if phase["result"] not in CODER_GOES_ON:
                    return self.end(record, "not_completed", f"the coder's thread ended: {phase['result']}")
                self.add_phase(record, "test")
            elif kind == "test":
                if not self.run_tests(record, phase):
                    return record
                self.add_phase(record, "review")
            elif kind == "review":
                if phase["status"] == "running" and not self.run_review(record, phase):
                    return record
                self.after_review(record, phase)
            self.save(record)
        return record

    def run_thread(self, record: dict[str, Any], phase: dict[str, Any], decision: dict[str, Any] | None) -> bool:
        """One step of the coder's thread for this phase. True when the thread ended (finished or not); False when it
        waits for the owner, its provider stopped, or it was interrupted (the record says which)."""
        record["status"] = "coding"
        try:
            agent = self.agent_for(record, phase)
        except EnvironmentNotReady as exc:        # before any model call: the coder could not test anything
            self.pause(record, "environment", str(exc))
            return False
        started = time.monotonic()
        try:
            if local_run.state_of(agent)["values"]:
                result = local_run.resume(agent, decision)
            elif decision is not None:
                raise TaskError("nothing waits for an approval in this task")
            else:
                result = local_run.start(agent, self.prompt(record, phase))
        except local_run.ProviderStop as stop:
            self.handover_done(record, "coder", agent.client.handover_sent)
            record["status"], record["reason"] = "paused", {"kind": stop.kind, "message": stop.message}
            self.event(record, "provider stop", phase=phase["name"], kind=stop.kind, message=stop.message)
            self.keep(record, agent.client.log, started)
            return False
        except BaseException as exc:
            self.handover_done(record, "coder", agent.client.handover_sent)
            record["status"] = "interrupted"
            record["reason"] = {"kind": type(exc).__name__, "message": str(exc)[:500]}
            self.event(record, "interrupted", phase=phase["name"], kind=type(exc).__name__)
            self.keep(record, agent.client.log, started)
            raise
        self.handover_done(record, "coder", agent.client.handover_sent)
        phase.update({"turns": result.turns, "files_written": list(result.files_written), "result": result.status})
        self.event(record, "phase step", phase=phase["name"], status=result.status)
        if result.status == "approval_requested" and result.approval and result.approval["decision"] is None:
            record["status"] = "waiting"
            record["reason"] = {"kind": "approval", "message": result.approval["description"]}
            self.keep(record, agent.client.log, started)
            return False
        phase.update({"status": "finished" if result.status == "finished" else "stopped", "ended": now(),
                      "report": result.answer[:4000] if result.status == "finished" else None})
        record["reason"] = None
        self.keep(record, agent.client.log, started)
        return True

    def run_tests(self, record: dict[str, Any], phase: dict[str, Any]) -> bool:
        """The project's tests in the sandbox, on the clone as it is (read-only); re-run after an interruption, which
        changes nothing (they cannot write the clone). False when they did not run (Lite: the environment or the
        command's program missing): the task pauses with the reason, and nothing counts as passed."""
        record["status"] = "testing"
        self.save(record)
        started = time.monotonic()
        self.tell(record, {"time": now(), "event": "tests started", "phase": phase["name"]})   # for the progress only
        try:
            output = self.workspace(record).run_tests()
        except EnvironmentNotReady as exc:
            self.pause(record, "environment", str(exc), started)
            return False
        except TestsNotRun as exc:
            self.pause(record, "tests_not_run", str(exc), started)
            return False
        except BaseException as exc:
            record["status"] = "interrupted"
            record["reason"] = {"kind": type(exc).__name__, "message": str(exc)[:500]}
            self.keep(record, [], started)
            raise
        phase.update({**test_result(output), "tree": tree_sha256(self.worktree(record)), "status": "done",
                      "ended": now(), "seconds": round(time.monotonic() - started, 2)})
        self.event(record, "tests", phase=phase["name"], passed=phase["passed"], exit_code=phase["exit_code"])
        self.keep(record, [], started)
        return True

    def pause(self, record: dict[str, Any], kind: str, message: str, started: float | None = None) -> None:
        """The task stops where only the user can go on (here: its test environment), with the reason; `task
        continue` goes on from the same step."""
        record["status"], record["reason"] = "paused", {"kind": kind, "message": message}
        self.event(record, "paused", kind=kind, message=message)
        if started is None:
            self.save(record)
        else:
            self.keep(record, [], started)

    def try_tests(self, project: Mapping[str, Any], directory: Path, commit: str) -> tuple[str, str]:
        """The project's tests once, as a task would run them (its command or pytest, its environment, the sandbox),
        on a clone of `commit` that is removed after; no model is called. ("passed" | "failed" | "not run", what
        they printed or why they did not run)."""
        folder = self.projects.home / "tries" / project["project"] / (
            f"{datetime.now(timezone.utc):%Y%m%d-%H%M%S}-{secrets.token_hex(2)}")
        record = {"project": project["project"], "task": "try", "project_path": str(directory),
                  "base_commit": commit, "tests": dict(project["tests"]), "environment": project.get("environment")}
        try:
            make_clone(directory, commit, folder / "worktree")
            output = self.workspace(record, folder).run_tests()
        except (EnvironmentNotReady, TestsNotRun) as exc:
            return "not run", str(exc)
        finally:
            remove_tree(folder)                  # the clone holds the project's code
        return ("passed" if test_result(output)["passed"] else "failed"), output

    def last(self, record: Mapping[str, Any], kind: str, before: int | None = None) -> dict[str, Any] | None:
        phases = record["phases"][:before]
        return next((p for p in reversed(phases) if p["name"].rstrip("0123456789") == kind), None)

    def run_review(self, record: dict[str, Any], phase: dict[str, Any]) -> bool:
        """The reviewer's verdict, a new session each time, with everything in one message. False when the task
        pauses (a provider stop, an unreadable verdict, the request limit): `task continue` asks again, and the same
        request returns its kept answer."""
        record["status"] = "reviewing"
        started = time.monotonic()
        worktree = self.worktree(record)
        diff, files = change_of(worktree, record["base_commit"])
        tests = self.last(record, "test")
        tree = tree_sha256(worktree)
        if len(diff) > MAX_DIFF:
            phase.update({"status": "done", "verdict": None, "tree": tree, "files": files, "diff_chars": len(diff),
                          "not_reviewed": f"the change is {len(diff):,} characters of diff, more than a review holds "
                                          f"({MAX_DIFF:,}), so it was not reviewed", "ended": now()})
            return True
        index = record["phases"].index(phase)
        earlier = self.last(record, "review", before=index)
        coder = self.last(record, "fix", before=index) or self.last(record, "code", before=index)
        # The owner's decisions always go to the reviewer; after a change of reviewer, its first review also gets the
        # task's handover brief (which names them too).
        handover = (local_handover.brief(record, "reviewer", diff=diff)
                    if local_handover.pending(record, "reviewer") is not None else None)
        packet = review_packet(record["statement"], diff, files, tests or {}, (coder or {}).get("report"), earlier,
                               None if handover else local_handover.decisions_section(record), handover)
        reviewer = Role.from_record(record["roles"]["reviewer"])
        choice = hashlib.sha256(local_run.choice_key(reviewer.choice.provider, reviewer.choice.model,
                                                     reviewer.effort).encode()).hexdigest()[:6]
        request_id = f"{record['task']}-{phase['name']}-{choice}"
        steps: list[dict[str, Any]] = []
        try:
            answer = self.review_call(record, reviewer, request_id, packet, packet, steps, "reviewer", True)
            if handover:
                self.handover_done(record, "reviewer", request_id)
            try:
                verdict = parse_verdict(answer.text)
            except UnreadableVerdict as first:
                if reviewer.codex_trial:              # the trial: one request, a valid verdict as it came, no repair
                    raise local_run.ProviderStop("unreadable", f"the reviewer's verdict could not be read ({first}); "
                                                 f"a role on Codex's model-only trial gets no repair request: choose "
                                                 f"another reviewer (`task select --role reviewer`) and continue"
                                                 ) from None
                again = (f"Your last reply could not be read: {first}. Reply with exactly one JSON object, "
                         f'{{"verdict": ..., "summary": ..., "issues": [...]}}, and nothing else.')
                answer = self.review_call(record, reviewer, request_id + "r", again,
                                          f"{packet}\n\nA reply you sent before could not be read: {first}.", steps,
                                          "helper", False)
                try:
                    verdict = parse_verdict(answer.text)
                except UnreadableVerdict as second:
                    raise local_run.ProviderStop("unreadable", f"the reviewer's verdict could not be read twice "
                                                 f"({second}); choose another reviewer (`task select --role "
                                                 f"reviewer`) and continue") from None
        except local_run.ProviderStop as stop:
            record["status"], record["reason"] = "paused", {"kind": stop.kind, "message": stop.message}
            self.event(record, "provider stop", phase=phase["name"], kind=stop.kind, message=stop.message)
            self.keep(record, steps, started)
            return False
        phase.update({**verdict, "status": "done", "ended": now(), "tree": tree, "files": files,
                      "diff_chars": len(diff), "request_id": request_id, "provider": answer.provider,
                      "model": answer.model})
        self.event(record, "review", phase=phase["name"], verdict=verdict["verdict"])
        record["reason"] = None
        self.keep(record, steps, started)
        return True

    def review_call(self, record: dict[str, Any], reviewer: Role, request_id: str, resume: str, new: str,
                    steps: list[dict[str, Any]], role: str, new_session: bool) -> Any:
        if self.requests_left(record) <= 0:
            raise local_run.ProviderStop("budget_requests", "the task's request limit is reached (max_requests); "
                                         "raise it with `task limits`, then continue")
        accounts = self.accounts(reviewer.profile)
        given = local_run.effort_argument(accounts, reviewer.effort)    # before anything is journalled or sent
        started = {"event": "started", "request_id": request_id, "role": role, "provider": reviewer.choice.provider,
                   "model": reviewer.choice.model, "resume_chars": len(resume), "new_chars": len(new),
                   **({"effort": reviewer.effort} if reviewer.effort else {})}
        local_run.write_step(self.journal(record), started)
        self.tell(record, {**started, "event": "model step", "step": "started"})
        answer = accounts.turn(
            record["project_path"], task=record["conversations"]["reviewer"], role=role, resume_prompt=resume,
            new_prompt=new, provider=reviewer.choice.provider, model=reviewer.choice.model,
            alternatives=[(alt.provider, alt.model) for alt in reviewer.alternatives], request_id=request_id,
            new_session=new_session, **({"codex_trial": True} if reviewer.codex_trial else {}), **given)
        step = {"request_id": request_id, "role": role, "status": answer.status, "provider": answer.provider,
                "model": answer.model, "mode": answer.mode, "switch": answer.switch,
                "resume_chars": len(resume), "new_chars": len(new)}
        steps.append(step)
        local_run.write_step(self.journal(record), {"event": "ended", **step})
        self.tell(record, {**step, "event": "model step", "step": "ended"})
        if answer.status not in ("answered", "repeated"):
            raise local_run.ProviderStop(answer.status if answer.status in ("refused", "uncertain") else "failed",
                                         answer.message or f"the call {answer.status}", answer)
        return answer

    def after_review(self, record: dict[str, Any], review: dict[str, Any]) -> None:
        """Completed, a fix round, or not completed (completion's rule)."""
        tests = self.last(record, "test") or {}
        current = tree_sha256(self.worktree(record))
        if review.get("not_reviewed"):
            self.end(record, "not_completed", review["not_reviewed"])
            return
        approved = review.get("verdict") == "approve"
        same = review.get("tree") == current and tests.get("tree") == current
        if approved and tests.get("passed") and same:
            self.end(record, "completed", None)
            return
        reasons = []
        if not tests.get("passed"):
            reasons.append("the tests did not pass (" + ("a timeout" if tests.get("timed_out") else
                                                         f"exit code {tests.get('exit_code')}") + ")")
        if not approved:
            reasons.append(f"the reviewer asked for {len(review.get('issues') or [])} change(s)")
        if not same:
            reasons.append("the clone changed after its tests or its review")
        fixes = sum(1 for p in record["phases"] if p["name"].rstrip("0123456789") == "fix")
        if fixes < record["limits"]["review_rounds"]:
            self.add_phase(record, "fix", prompt=fix_prompt(record["statement"], tests, review), because=reasons)
            record["status"] = "coding"
            self.event(record, "fix round", round=fixes + 1, because=reasons)
            return
        self.end(record, "not_completed", "; ".join(reasons) + f", and the fix rounds the limits allow are used "
                 f"({fixes} of {record['limits']['review_rounds']})")

    def keep(self, record: dict[str, Any], steps: list[dict[str, Any]], started: float) -> None:
        """The steps into task.json, with the working time. The journal holds every step as it happened, so task.json
        takes them from there, each once; only a task from before the journal adds the steps in memory."""
        if self.journal(record).is_file():
            record["model_steps"] = self.steps(record)[0]
        else:
            record["model_steps"] += list(steps)
        steps.clear()
        record["seconds"] = round(record["seconds"] + (time.monotonic() - started), 2)
        self.save(record)

    def publish(self, record: Mapping[str, Any]) -> dict[str, Any]:
        """The task's change, for the user to look at and take in: a commit on the branch local-task/<task> in the
        task's clone (built in a temporary index, so the clone's own index, HEAD and files are not touched; the same
        state gives the same commit) and a binary-safe patch file in the task's folder. Nothing is written to the
        project: the user fetches the branch or applies the patch there."""
        worktree = self.worktree(record)
        base = record["base_commit"]
        identity = {"GIT_AUTHOR_NAME": "agent-platform local task", "GIT_AUTHOR_EMAIL": "local-task@example.invalid",
                    "GIT_COMMITTER_NAME": "agent-platform local task",
                    "GIT_COMMITTER_EMAIL": "local-task@example.invalid"}

        def run(*args: str, env: Mapping[str, str] | None = None) -> str:
            done = subprocess.run(["git", "-C", str(worktree), "-c", "core.autocrlf=false", "-c", "core.hooksPath=",
                                   "-c", "commit.gpgsign=false", *args], capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", check=False,
                                  env={**os.environ, **identity, **(env or {})})
            if done.returncode != 0:
                raise TaskError(f"git {args[0]} in the task's clone failed: {done.stderr.strip()[-300:]}")
            return done.stdout

        with tempfile.TemporaryDirectory() as folder:
            index = {"GIT_INDEX_FILE": str(Path(folder) / "index")}
            run("read-tree", base, env=index)
            run("add", "--all", "--", ".", env=index)
            tree = run("write-tree", env=index).strip()
        branch = f"local-task/{record['task']}"
        if tree == run("rev-parse", f"{base}^{{tree}}").strip():
            return {"branch": None, "commit": None, "files": [], "patch": None, "base": base}
        found = subprocess.run(["git", "-C", str(worktree), "rev-parse", "--verify", "--quiet",
                                f"refs/heads/{branch}"], capture_output=True, text=True, check=False).stdout.strip()
        if found and run("rev-parse", f"{found}^{{tree}}").strip() == tree:
            commit = found
        else:
            status = record["status"] + (f": {record['reason']['message']}" if record.get("reason") else "")
            message = (f"local task {record['task']}: {record['statement'].splitlines()[0][:72]}\n\n"
                       f"Made by agent-platform's local task flow ({status}). Review it before you take it in.\n")
            commit = run("commit-tree", tree, "-p", base, "-m", message).strip()
            run("update-ref", f"refs/heads/{branch}", commit)
        patch = self.run_dir(record["project"], record["task"]) / "change.patch"
        raw = subprocess.run(["git", "-C", str(worktree), "-c", "core.autocrlf=false", "diff", "--binary", "--no-color",
                              "--no-ext-diff", "--no-renames", base, commit], capture_output=True, check=False)
        if raw.returncode != 0:
            raise TaskError("git diff in the task's clone failed while writing the patch")
        patch.write_bytes(raw.stdout)                  # as git wrote it: any file's bytes stay as they are
        files = [line.split("\t", 1) for line in run("diff", "--name-status", "--no-renames", base, commit)
                 .splitlines() if line]
        return {"branch": branch, "commit": commit, "files": files, "patch": str(patch), "base": base}

    def set_limits(self, record: dict[str, Any], changes: Mapping[str, int], why: str | None) -> dict[str, Any]:
        """Change this task's limits (kept with what they replaced); a task that ended for a limit does not reopen."""
        before = dict(record["limits"])
        record["limits"].update(changes)
        record.setdefault("limit_history", []).append({"time": now(), "before": before, "after": dict(record["limits"]),
                                                      "why": why})
        self.save(record)
        return record

    def select(self, record: dict[str, Any], role: str, chosen: Role, why: str | None) -> dict[str, Any]:
        """Change who writes or reviews for this task from its next call on; the earlier choice is kept."""
        before = record["roles"][role]
        record["roles"][role] = chosen.as_record()
        record["role_history"].append({"time": now(), "role": role, "before": before, "after": chosen.as_record(),
                                       "why": why, "stopped": {"status": record.get("status"),
                                                               "reason": record.get("reason")}})
        self.event(record, "selected", role=role, provider=chosen.choice.provider, model=chosen.choice.model,
                   **({"effort": chosen.effort} if chosen.effort else {}))
        self.save(record)
        return record


def task_profiles(record: Mapping[str, Any]) -> list[str]:
    """Every profile this task's calls can have gone through: its roles' current ones, then each one its role history
    names. The package keeps each profile's calls apart, so a `task select` to another profile leaves the earlier
    calls in the earlier profile's records (2026-11-14: they dropped out of `task usage` and the request count)."""
    names = [record["roles"][role]["profile"] for role in ROLES]
    for change in record.get("role_history") or []:
        for side in ("before", "after"):
            profile = (change.get(side) or {}).get("profile")
            if profile:
                names.append(profile)
    return list(dict.fromkeys(names))


def waiting_pause(runner: Runner, record: dict[str, Any]) -> dict[str, Any] | None:
    """The pause the task's thread waits at, as v1 recorded it, or None."""
    phase = record["phases"][-1]
    run_dir = runner.run_dir(record["project"], record["task"])
    if not (run_dir / "checkpoints.sqlite").exists():
        return None
    from v1.graph import Agent
    from agent import Budget
    agent = Agent(client=None, ws=None, budget=Budget(), run_dir=run_dir, run_id=record["task"],
                  task_id=phase["name"], model=local_run.MODEL)
    return local_run.state_of(agent)["waiting"]


__all__ = ["Runner", "TaskError", "TASK_SCHEMA", "make_sandbox", "project_image", "tracked_dotenv", "waiting_pause",
           "Choice", "ProjectError"]
