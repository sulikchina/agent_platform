"""The local task flow's command line (outside the roadmap: a proposal; docs/local-tasks.md).

The owner and friends, each on their own computer and with their own sign-ins, choose which provider and model write
the code and which review it; agent-platform then runs the coding (its v1 agent's loop and tools, the approval gate and
the Docker sandbox), the tests, the review and a bounded number of fixes, keeps going after a shutdown or a change of
model, and shows what every call used. The providers are reached through local-ai-accounts (integrations/lai_package.py),
which keeps its own gate: no paid route, no statement made for the user, no call sent twice.

    project init --dir D --coder claude:sonnet --reviewer opencode:opencode/big-pickle [--coder-alt ...] [--tests ...]
    project show --dir D
    project set-role --dir D --role coder|reviewer --use PROVIDER[:MODEL] [--profile P] [--alt ...] [--why ...]
    project set-role ... --use codex[:MODEL] --codex-trial      (Codex's model-only trial: locked until verified)
    project set-tests --dir D [--test-arg A ...] [--test-cwd C] [--lock F | --no-lock] [--test-timeout S]
    project set-tests --dir D --command "npm test -- --run" [--test-cwd C] | --pytest     (Lite: local_lite.py)
    project set-environment --dir D --image REF | --default     (Lite: an image on this computer you approve)
    project try-tests --dir D                                   (the tests once, on a clone, with no model)
    project set-limits --dir D [--review-rounds N] [--max-requests N] [--max-minutes N] [--coder-turns N] [--fix-turns N]
    task run --dir D "WHAT TO CHANGE" [--allow-dotenv-folder]
    task continue --dir D --task T
    task approve|reject --dir D --task T --pause ID [--note N]
    task select --dir D --task T --role coder|reviewer --use PROVIDER[:MODEL] [--profile P] [--alt ...] [--why ...]
                [--codex-trial]
    task status --dir D --task T
    task usage --dir D --task T
    task result --dir D --task T
    task limits --dir D --task T [--max-requests N] [--max-minutes N] [--review-rounds N] [--why ...]
    task list --dir D
    check                     is this install ready: the pinned runtime, the package, the task flow's modules?

The flow starts only when these commands are run: nothing else in agent-platform calls it, and the agent's released
configuration (orchestration/, evals/) is unchanged by it. Run from agent-platform/:
`.venv\\Scripts\\python.exe integrations\\local_tasks.py ...`. In a release, no command runs while the install is
incomplete (`RUNTIME`).
"""

from __future__ import annotations

import argparse
import importlib
import importlib.metadata
import os
import platform
import re
import sys
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path
from types import ModuleType
from typing import Any, TextIO

if __package__ in (None, ""):          # run as a script (integrations\local_tasks.py): agent-platform/ on the path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from integrations.lai_package import (PACKAGE_VARIABLE, PROJECTS, TASKS, NotEnabled,  # noqa: E402
                                      contract_problems, load_api, package_version)
from integrations.local_accounts import printable  # noqa: E402
from integrations.local_projects import (DEFAULT_EFFORT, LIMITS, ROLES, TESTS, Choice, ProjectError,  # noqa: E402
                                         Projects, Role, data_home, effort_problem, git_head, limits_problems,
                                         role_of, role_problems, tests_problems)

OK, FAILED, USAGE, REFUSED, NOT_ENABLED = 0, 1, 2, 3, 4
CODEX_TRIAL_HELP = ("Codex's model-only trial (local-ai-accounts 0.4.4), for this role only, never by default: refused "
                    "while the package states it locked (until a working Windows sandbox is shown to block file "
                    "changes); no alternatives; a task starts only while codex's Windows sandbox reads ready; a turn "
                    "is used only with one model request and no tool call, else refused with its usage kept and not "
                    "retried (found after it happened, not prevented)")
EFFORT_HELP = ("an effort level the role's model lists (local-ai-accounts 0.4.6: the package's own levels for it), or "
               f"{DEFAULT_EFFORT} for the tool's own; omitted, the current one is kept while the profile, provider "
               "and model stay the same. A level the model does not list is refused, never replaced by another")
WAITING, PAUSED = 5, 6                  # a task that waits for the owner's approval; one stopped by its provider
NOT_COMPLETED = 7                       # a task that ended without passing its required checks
LOCAL_SCOPE_NOTE = ("only this task's calls through local-ai-accounts; the same accounts' use in the tools' own apps, "
                    "on the web or on another computer is not in them")
TOKEN_FIELDS = (("input_tokens", "input"), ("cached_input_tokens", "cache read"),
                ("cache_write_input_tokens", "cache write"), ("output_tokens", "output"),
                ("reasoning_output_tokens", "reasoning"))
# The task flow's runtime as a release pins it: integrations/build_local_release.py writes requirements-local.txt next
# to integrations/. A checkout of the repository has none (its environment comes from requirements.txt), so nothing is
# checked there. In a release no command runs while a pinned package is missing or at another version: on 2026-11-14
# pip stopped at one package, the guide's next lines ran anyway, `project init` passed and `task run` ended in a
# traceback. INSTALL_COMMAND installs by hand, from agent-platform/ with a .venv there; the guides install with the
# release's Install.cmd (install/install.ps1: the same one pip command, then this check, then `ap setup`).
RUNTIME = Path(__file__).resolve().parents[1] / "requirements-local.txt"
INSTALL_COMMAND = (r".venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-local.txt "
                   r"(Get-Item ..\packages\local_ai_accounts-*.whl).FullName")
# What a task's commands load: the agent's loop (v1 and LangGraph), the review, the sandbox's client, v0's tools.
TASK_MODULES = ("integrations.local_runner", "integrations.local_review", "sandbox.executor", "sandbox.runtime",
                "workspace", "agent")
PIN = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]*)\s*==\s*([^\s;]+)")
NUMERIC_VERSION = re.compile(r"\d+(?:\.\d+)*")
SHOWN = 6


def number(value: Any) -> str:
    return "unknown" if value is None else f"{value:,}"


def phase_lines(phase: Mapping[str, Any]) -> list[str]:
    """One phase of a task, as task.json keeps it; model text shown with its control characters made visible."""
    kind = phase["name"].rstrip("0123456789")
    if kind in ("code", "fix"):
        files = ", ".join(phase.get("files_written") or []) or "none"
        lines = [f"  phase {phase['name']}: {phase['status']} ({phase.get('result') or 'not ended'}), "
                 f"{phase.get('turns', 0)} turn(s), files written: {printable(files)}"]
        if phase.get("because"):
            lines.append(f"    because {printable('; '.join(phase['because']))}")
        if phase.get("report"):
            lines.append(f"    the coder's report (untrusted): {printable(phase['report'][:300])}")
        return lines
    if kind == "test":
        if phase["status"] != "done":
            return [f"  phase {phase['name']}: the tests, not run yet"]
        code = "a timeout" if phase.get("timed_out") else f"exit code {phase.get('exit_code')}"
        return [f"  phase {phase['name']}: the tests {'passed' if phase.get('passed') else 'did not pass'} ({code}), "
                f"on the clone's state {str(phase.get('tree'))[:12]}"]
    if phase["status"] != "done":
        return [f"  phase {phase['name']}: the review, not done yet"]
    if phase.get("not_reviewed"):
        return [f"  phase {phase['name']}: not reviewed: {phase['not_reviewed']}"]
    lines = [f"  phase {phase['name']}: {phase.get('verdict')} by {phase.get('provider')} "
             f"{phase.get('model') or '(its default model)'}, on the clone's state {str(phase.get('tree'))[:12]}; "
             f"{printable(str(phase.get('summary', ''))[:300])}"]
    lines += [f"    - {printable(i.get('file') or '(no file)')}: {printable(i.get('problem', '')[:300])}"
              for i in phase.get("issues") or []]
    return lines


def call_lines(call: Mapping[str, Any]) -> list[str]:
    """One model call as its tool reported it: nothing summed, nothing estimated, unknown left unknown."""
    usage = call.get("usage")
    head = (f"  {call.get('time')}  {call.get('role') or 'question'} ({call.get('purpose')}): {call.get('provider')} "
            f"{call.get('model') or '(its default model)'}"
            + (f", effort {printable(call['effort'])} given" if call.get("effort") else "")
            + f", account {printable(call.get('account') or 'unknown')} -> "
            f"{call.get('status')}; {call.get('mode') or '-'}"
            + (f", switch of {call['switch']}" if call.get("switch") else "")
            + (f"; sent {call['sent_chars']:,} characters" if isinstance(call.get("sent_chars"), int) else ""))
    if usage is None:
        return [head, "    counts: not reported (unknown, not 0)"]
    share = (f" ({usage.cached / usage.input:.1%} of input: a cache measure, not quota saved)"
             if isinstance(usage.input, int) and isinstance(usage.cached, int) and usage.input > 0 else "")
    return [head, f"    input {number(usage.input)}, cache read {number(usage.cached)}{share}, cache write "
                  f"{number(usage.cache_write)}, output {number(usage.output)}, reasoning {number(usage.reasoning)}; "
                  f"model requests {number(usage.model_requests)}, tool calls {number(usage.tool_calls)}; cost figure "
                  + (f"${usage.cost_reported:.6f} (the tool's own, not a bill)" if usage.cost_reported is not None
                     else "none reported"),
            f"    the model that answered: {printable(call.get('reported_model')) or 'not named by the tool'}"
            + (f"; the tool's own record names effort {printable(call['effort_reported'])}"
               if call.get("effort_reported") else
               "; the effort given is not reported back by the tool" if call.get("effort") else "")]


def merge(sums: list[Mapping[str, Any]]) -> dict[str, Any]:
    """Several local totals as one (profiles apart): counts added; a sum is the sum of the parts that have one."""
    def add(values: list[Any]) -> Any:
        found = [v for v in values if v is not None]
        return sum(found) if found else None
    out: dict[str, Any] = {}
    for key in ("calls", "answered", "failed", "uncertain", "retries", "switches", "total", "cost_reported"):
        out[key] = add([s.get(key) for s in sums])
    for key in ("tokens", "calls_reporting", "calls_not_reporting"):
        names = dict.fromkeys(name for s in sums for name in (s.get(key) or {}))
        out[key] = {name: add([(s.get(key) or {}).get(name) for s in sums]) for name in names}
    return out


def sum_lines(name: str, sums: Mapping[str, Any]) -> list[str]:
    tokens, reporting = sums.get("tokens") or {}, sums.get("calls_reporting") or {}
    parts = [f"{label} {number(tokens.get(key))} over {reporting.get(key, 0)} call(s)" for key, label in TOKEN_FIELDS]
    cost = sums.get("cost_reported")
    return [f"  {name}: {sums.get('calls') or 0} call(s): {sums.get('answered') or 0} answered, "
            f"{sums.get('failed') or 0} failed, {sums.get('uncertain') or 0} not known",
            f"    {', '.join(parts)}; the tools' own cost figures "
            + (f"${cost:.6f} over {reporting.get('cost_reported', 0)} call(s)" if cost is not None else "none reported")]
SCRIPT = r"integrations\local_tasks.py"
# The tests replace the sandbox (a Docker container in real use) with a stand-in through this hook, and the leftover
# check's Docker through the next (None with a stand-in sandbox: nothing is checked).
SANDBOX_FACTORY: Any = None
LEFTOVER_DOCKER: Any = None
ENVIRONMENT_DOCKER: Any = None             # `project set-environment`'s Docker (the tests' stand-in, else the real one)
PROGRESS: Any = None                       # told each event and model step of a task as it happens (the chat sets it)


class Flow:
    """One command of the task flow: the package's api, the profiles' accounts, and agent-platform's project records."""

    def __init__(self, api: ModuleType, args: argparse.Namespace, env: Mapping[str, str], out: TextIO,
                 err: TextIO) -> None:
        self.api, self.args, self.env, self.out, self.err = api, args, dict(env), out, err
        self.projects = Projects(Path(args.data).resolve() if args.data else data_home(env))
        self._accounts: dict[str, Any] = {}

    def say(self, *lines: str) -> None:
        for line in lines:
            print(line, file=self.out)

    def refuse(self, why: str) -> int:
        print(f"refused: {why}", file=self.err)
        return REFUSED

    def accounts(self, profile: str) -> Any:
        if profile not in self._accounts:
            self._accounts[profile] = self.api.LocalAccounts(home=Path(self.args.home) if self.args.home else None,
                                                             profile=profile, environ=self.env)
        return self._accounts[profile]

    def folder(self) -> tuple[Path, str]:
        directory = Path(self.args.dir).expanduser().resolve()
        if not directory.is_dir():
            raise ProjectError(f"not a folder: {directory}")
        return directory, self.api.project_key(directory)

    def role(self, name: str, spec: str, profile: str, alternatives: Sequence[str], codex_trial: bool = False,
             effort: str | None = None) -> Role:
        role = Role(profile, Choice.parse(spec), tuple(Choice.parse(a) for a in alternatives), codex_trial=codex_trial,
                    effort=effort)
        problems = role_problems(role, self.accounts(profile).providers(), self.api.CONTRACT)
        if not problems and role.effort is not None:
            why = effort_problem(self.levels(profile, role.choice), role.effort)
            if why:
                problems.append(f"effort: {why}")
        if problems:
            raise ProjectError(f"the {name}: " + "; ".join(problems))
        return role

    def levels(self, profile: str, choice: Choice) -> Mapping[str, Any] | None:
        """The package's own word on a model's effort levels (LocalAccounts.efforts, 0.4.6; nothing is started), or
        None when it gives none."""
        reader = getattr(self.accounts(profile), "efforts", None)
        if not callable(reader):
            return None
        try:
            found = reader(choice.provider, choice.model)
        except (ValueError, OSError):
            return None
        return found if isinstance(found, Mapping) else None

    @staticmethod
    def effort_of(given: str | None, current: Role, spec: str, profile: str) -> tuple[str | None, str | None]:
        """The effort a new choice gets: --effort as given ("default": none), else the current one while the profile,
        provider and model stay the same; and what to say when an earlier effort is not carried to another model."""
        if given is not None:
            return (None if given == DEFAULT_EFFORT else given), None
        if current.effort and (profile, Choice.parse(spec)) == (current.profile, current.choice):
            return current.effort, None
        if current.effort:
            return None, (f"  effort: the tool's own default; the earlier effort {current.effort} was chosen for "
                          f"{current.choice.text()} (profile {current.profile}): --effort sets one for this model")
        return None, None

    def effort_notes(self, role: Role) -> list[str]:
        """The role's alternatives that do not list its effort: the package passes them over (never with another
        level), said here so that it is no surprise."""
        if role.effort is None:
            return []
        notes = []
        for alternative in role.alternatives:
            why = effort_problem(self.levels(role.profile, alternative), role.effort)
            if why:
                notes.append(f"  alternative {alternative.text()}: {why}; the package passes it over for this role")
        return notes

    def trial_gate(self, roles: Mapping[str, Any]) -> str | None:
        """A role on Codex's model-only trial starts or moves a task on only while the package states the trial
        available and codex's Windows sandbox reads ready now (the package checks the sandbox again before every trial
        turn). None: no role is on the trial, or every one may go on."""
        for name in ROLES:
            role = Role.from_record(roles[name])
            if not role.codex_trial:
                continue
            check = getattr(self.accounts(role.profile), "trial_status", None)
            if check is None:
                return (f"the {name} is on Codex's model-only trial, and this local-ai-accounts has no trial_status() "
                        f"(an older version): nothing started")
            status = check(role.choice.provider)
            if not status.get("available"):
                return (f"the {name} is on Codex's model-only trial, which is not available: {status.get('why')}; "
                        f"nothing started")
            if not status.get("ready"):
                return (f"the {name} is on Codex's model-only trial, and codex's Windows sandbox is "
                        f"{status.get('sandbox')!r}, not ready: nothing started (the trial runs only with it working)")
        return None

    # --- project ----------------------------------------------------------------------------------------------------
    def project_init(self) -> int:
        directory, key = self.folder()
        if git_head(directory) is None:
            return self.refuse(f"{directory} is not a git repository with a commit: the task flow works on a clone of "
                               f"the project's last commit, never on the folder itself")
        a = self.args
        roles = {"coder": self.role("coder", a.coder, a.coder_profile, a.coder_alt or []),
                 "reviewer": self.role("reviewer", a.reviewer, a.reviewer_profile, a.reviewer_alt or [])}
        tests = {**TESTS, **({"args": a.test_arg} if a.test_arg else {}), "cwd": a.test_cwd or TESTS["cwd"],
                 "lock": a.lock, "timeout_s": a.test_timeout or TESTS["timeout_s"]}
        if a.test_command:
            tests.update(self.command_tests(a.test_command))
        limits = {**LIMITS, **{k: v for k, v in self.limit_args().items() if v is not None}}
        problems = tests_problems(tests) + limits_problems(limits)
        if problems:
            return self.refuse("; ".join(problems))
        self.projects.create(key, directory, roles, tests, limits)
        self.say(f"project {key}: {directory}")
        return self.project_show()

    def limit_args(self) -> dict[str, int | None]:
        a = self.args
        return {"review_rounds": a.review_rounds, "max_requests": a.max_requests, "max_minutes": a.max_minutes,
                "coder_turns": a.coder_turns, "fix_turns": a.fix_turns}

    def project_show(self) -> int:
        directory, key = self.folder()
        record = self.projects.require(key, directory)
        self.say(f"project {key}: {record['path']} (created {record['created']}, changed {record['updated']}, "
                 f"{len(record['history'])} earlier choice(s) kept in its history)")
        profiles: list[str] = []
        for name in ROLES:
            role = role_of(record, name)
            alternatives = ", ".join(alt.text() for alt in role.alternatives) or "none"
            self.say(f"  {name}: {role.text()}, profile {role.profile}; allowed alternatives (used by the "
                     f"package only after a used-up quota or a missing model, each checked by its gate): {alternatives}")
            if role.profile not in profiles:
                profiles.append(role.profile)
        tests = record["tests"]
        from integrations.local_lite import command_text, environment_text
        if tests.get("kind", "pytest") == "command":
            self.say(f"  tests: the project's own command `{printable(command_text(tests['command']))}` in "
                     f"{tests['cwd']}, in the Docker sandbox, at most {tests['timeout_s']} s; passed only when it ran "
                     f"and its exit code is 0")
        else:
            self.say(f"  tests: python -m pytest {' '.join(tests['args'])} in {tests['cwd']}, in the Docker sandbox, at "
                     f"most {tests['timeout_s']} s; dependencies: {tests['lock'] or 'none (the test tools only)'}")
        self.say(f"  test environment: {printable(environment_text(record.get('environment')))}")
        self.say("  limits: " + ", ".join(f"{k} {v}" for k, v in record["limits"].items()))
        used = {role_of(record, name).choice.provider for name in ROLES} | {
            alt.provider for name in ROLES for alt in role_of(record, name).alternatives}
        for profile in profiles:
            accounts = self.accounts(profile)
            conversations = accounts.conversations(directory)
            self.say(f"  local-ai-accounts profile {profile}: {len(conversations)} conversation(s) for this folder"
                     + (" (kept as they are)" if conversations else ""))
            for c in conversations:
                self.say(f"    {c['conversation']}  task {printable(c['task'])}, created {c['created']}, "
                         f"{c['calls']} call(s)")
            statements = [s for s in accounts.paid_setting_records() if s.get("provider") in used]
            for s in statements:
                self.say(f"    statement for {s['provider']}, account {printable(s.get('account'))}: made by you on "
                         f"{s.get('time')} with the package's own `confirm` (read here, never made here)")
        tasks = self.projects.tasks(key)
        self.say(f"  tasks: {len(tasks)}")
        for task in tasks:
            self.say(f"    {task.get('task')}  {task.get('status')}  created {task.get('created')}")
        return OK

    def project_set_role(self) -> int:
        directory, key = self.folder()
        record = self.projects.require(key, directory)
        a = self.args
        current = role_of(record, a.role)
        alternatives = [] if a.clear_alts or (a.codex_trial and a.alt is None) else (
            a.alt if a.alt is not None else [f"{alt.provider}:{alt.model}" if alt.model else alt.provider
                                             for alt in current.alternatives])
        effort, dropped = self.effort_of(a.effort, current, a.use, a.profile or current.profile)
        role = self.role(a.role, a.use, a.profile or current.profile, alternatives, codex_trial=a.codex_trial,
                         effort=effort)
        self.projects.change(key, directory, f"roles.{a.role}", role.as_record(), a.why)
        self.say(f"{a.role}: {role.text()}, profile {role.profile}; the earlier choice is kept in the "
                 f"project's history. A running task keeps its own until `task select` changes it.",
                 *([dropped] if dropped else []), *self.effort_notes(role))
        return OK

    def project_set_tests(self) -> int:
        directory, key = self.folder()
        record = self.projects.require(key, directory)
        a = self.args
        tests = dict(record["tests"])
        if a.test_arg:
            tests["args"] = a.test_arg
        if a.test_cwd:
            tests["cwd"] = a.test_cwd
        if a.no_lock:
            tests["lock"] = None
        elif a.lock:
            tests["lock"] = a.lock
        if a.test_timeout:
            tests["timeout_s"] = a.test_timeout
        if a.test_command and a.pytest:
            return self.refuse("--command and --pytest are each other's opposite; name one")
        if a.test_command:
            tests.update(self.command_tests(a.test_command))
        elif a.pytest:
            tests["kind"] = "pytest"
            tests.pop("command", None)
        problems = tests_problems(tests)
        if problems:
            return self.refuse("; ".join(problems))
        self.projects.change(key, directory, "tests", tests, a.why)
        return self.project_show()

    @staticmethod
    def command_tests(text: str) -> dict[str, Any]:
        """--command's text as Lite test settings: the argument list it names (POSIX quoting, no shell added)."""
        from integrations.local_lite import parse_command
        try:
            return {"kind": "command", "command": parse_command(text)}
        except ValueError as exc:
            raise ProjectError(str(exc)) from None

    def project_set_environment(self) -> int:
        """The project's test environment: an image on this computer that you approve (its image id is what is
        kept, so a moved tag is never used), or the default. Kept apart from the test command; nothing is pulled or
        built."""
        from integrations.local_lite import EnvironmentNotReady, approve_image
        from integrations.local_runner import real_docker
        directory, key = self.folder()
        self.projects.require(key, directory)
        a = self.args
        if a.default:
            environment = None
        else:
            try:
                environment = approve_image(a.image, ENVIRONMENT_DOCKER or real_docker())
            except EnvironmentNotReady as exc:
                return self.refuse(str(exc))
        self.projects.change(key, directory, "environment", environment, a.why)
        return self.project_show()

    def project_try_tests(self) -> int:
        """The project's tests once, as a task would run them, on a clone of its last commit (removed after), with no
        model: a check of the test command and its environment."""
        directory, key = self.folder()
        project = self.projects.require(key, directory)
        commit = git_head(directory)
        if commit is None:
            return self.refuse(f"{directory} has no commit: the tests run on a clone of the project's last commit")
        status, detail = self.runner().try_tests(project, directory, commit)
        self.say(f"tests on a clone of {commit[:10]} (no model was called): {status}",
                 *(f"  {printable(line)}" for line in detail.strip().splitlines()[-30:]))
        return {"passed": OK, "failed": NOT_COMPLETED}.get(status, REFUSED)

    def project_set_limits(self) -> int:
        directory, key = self.folder()
        record = self.projects.require(key, directory)
        limits = {**record["limits"], **{k: v for k, v in self.limit_args().items() if v is not None}}
        problems = limits_problems(limits)
        if problems:
            return self.refuse("; ".join(problems))
        self.projects.change(key, directory, "limits", limits, self.args.why)
        return self.project_show()

    # --- task -------------------------------------------------------------------------------------------------------
    def runner(self) -> Any:
        from integrations.local_runner import Runner
        return Runner(self.projects, self.accounts, sandbox=SANDBOX_FACTORY, docker=LEFTOVER_DOCKER, on_event=PROGRESS)

    def task_record(self) -> tuple[Any, dict[str, Any]]:
        directory, key = self.folder()
        self.projects.require(key, directory)
        runner = self.runner()
        return runner, runner.load(key, self.args.task)

    def statement(self) -> str:
        text = self.args.statement
        return sys.stdin.read() if text == "-" else text

    def task_run(self) -> int:
        from integrations.local_run import tracing_switched_on
        directory, key = self.folder()
        project = self.projects.require(key, directory)
        switched = tracing_switched_on(self.env)
        if switched:
            return self.refuse(f"tracing is switched on by {', '.join(switched)}: a task's state holds the project's "
                               f"code, so no task starts while it would be sent out (unset them, or set them to false)")
        commit = git_head(directory)
        if commit is None:
            return self.refuse(f"{directory} has no commit: a task works on a clone of the project's last commit")
        trial = self.trial_gate(project["roles"])
        if trial:
            return self.refuse(trial)
        runner = self.runner()
        record = runner.create(project, directory, commit, self.statement(), self.args.allow_dotenv_folder)
        self.say(f"task {record['task']}: a clone of commit {commit[:10]} in "
                 f"{runner.run_dir(key, record['task']) / 'worktree'} (the project folder is not touched)")
        return self.go(runner, record)

    def go(self, runner: Any, record: dict[str, Any], decision: dict[str, Any] | None = None,
           continuing: bool = False) -> int:
        """Move the task on while holding it (another process moving it on is refused); a stopped task that goes on
        first gets its own leftover sandbox containers removed (Runner.sweep). A role on Codex's model-only trial goes
        on only while trial_gate allows it."""
        trial = self.trial_gate(record["roles"])
        if trial:
            return self.refuse(trial)
        try:
            with runner.task_lock(record):
                if continuing:
                    record = runner.load(record["project"], record["task"])       # as the last holder left it
                    for line in runner.sweep(record):
                        self.say(line)
                record = runner.advance(record, decision)
        except KeyboardInterrupt:
            print("stopped: `task continue` goes on from the last step that was kept; a provider's call whose outcome "
                  "is not known is never sent again by itself", file=self.err)
            return FAILED
        return self.show_task(runner, record)

    def task_continue(self) -> int:
        runner, record = self.task_record()
        return self.go(runner, record, continuing=True)

    def decide(self, decision: str) -> int:
        from integrations.local_runner import waiting_pause
        runner, record = self.task_record()
        pause = waiting_pause(runner, record)
        if pause is None:
            return self.refuse(f"task {record['task']} waits for no approval; nothing ran")
        if self.args.pause != pause["id"]:
            return self.refuse(f"the task waits at pause {pause['id']}, not {self.args.pause}; nothing ran (an "
                               f"answer is bound to the pause it names)")
        return self.go(runner, record, {"approval_id": pause["id"], "decision": decision, "note": self.args.note},
                       continuing=True)

    def task_approve(self) -> int:
        return self.decide("approve")

    def task_reject(self) -> int:
        return self.decide("reject")

    def task_select(self) -> int:
        runner, record = self.task_record()
        a = self.args
        current = Role.from_record(record["roles"][a.role])
        alternatives = [] if a.clear_alts or (a.codex_trial and a.alt is None) else (
            a.alt if a.alt is not None else [f"{alt.provider}:{alt.model}" if alt.model else alt.provider
                                             for alt in current.alternatives])
        effort, dropped = self.effort_of(a.effort, current, a.use, a.profile or current.profile)
        chosen = self.role(a.role, a.use, a.profile or current.profile, alternatives, codex_trial=a.codex_trial,
                           effort=effort)
        runner.select(record, a.role, chosen, a.why)
        self.say(f"task {record['task']}: the {a.role} is now {chosen.text()} (profile {chosen.profile}) from "
                 f"its next call; the earlier choice is kept in the task's history. A provider that takes the "
                 f"conversation over gets all of it, and its first request carries this task's handover, made from "
                 f"its record (the goal, the owner's decisions, the work, the tests, open findings, why it stopped, "
                 f"the next step; no extra model call); nothing approved before is carried to a different operation.",
                 *([dropped] if dropped else []), *self.effort_notes(chosen))
        return self.show_task(runner, record)

    def task_status(self) -> int:
        runner, record = self.task_record()
        return self.show_task(runner, record)

    def task_list(self) -> int:
        directory, key = self.folder()
        self.projects.require(key, directory)
        tasks = self.projects.tasks(key)
        for task in tasks:
            self.say(f"{task['task']}  {task['status']}  created {task['created']}  "
                     f"{printable(task['statement'].splitlines()[0][:80])}")
        if not tasks:
            self.say("no task yet: `task run --dir ... \"what to change\"`")
        return OK

    def show_task(self, runner: Any, record: dict[str, Any]) -> int:
        from integrations.local_runner import waiting_pause
        where = f"--dir \"{record['project_path']}\" --task {record['task']}"
        reason = record.get("reason") or {}
        self.say(f"task {record['task']}: {record['status']}" + (f" ({reason['kind']}: {printable(reason['message'])})"
                                                                if reason else ""))
        self.say(f"  statement: {printable(record['statement'].splitlines()[0][:160])}")
        for name in ROLES:
            role = Role.from_record(record["roles"][name])
            self.say(f"  {name}: {role.choice.text()}" + (f", effort {role.effort}" if role.effort else "") +
                     f", profile {role.profile}")
        from integrations.local_handover import status_line
        self.say(*filter(None, (status_line(record, name) for name in ROLES)))
        for phase in record["phases"]:
            self.say(*phase_lines(phase))
        if record["status"] == "waiting":
            pause = waiting_pause(runner, record)
            if pause is not None:
                self.say(f"  waits for your decision, pause {pause['id']}: {printable(pause['description'])}",
                         f"    approve: {SCRIPT} task approve {where} --pause {pause['id']} [--note \"...\"]",
                         f"    reject:  {SCRIPT} task reject {where} --pause {pause['id']} [--note \"why\"]")
        self.unsettled_lines(record)
        steps, _ = runner.steps(record)
        for step in steps:
            if step.get("repaired"):
                self.say(f"  the {step.get('role')}'s reply to request {step.get('request_id')} was repaired: "
                         f"{step['repaired']}")
        used = runner.requests_used(record)
        self.say(f"  model calls: {used} of {record['limits']['max_requests']}; working time: "
                 f"{record['seconds'] / 60:.1f} of {record['limits']['max_minutes']} minutes; fix rounds: "
                 f"{sum(1 for p in record['phases'] if p['name'].startswith('fix'))} of "
                 f"{record['limits']['review_rounds']}")
        worktree = runner.run_dir(record["project"], record["task"]) / "worktree"
        hints = {"waiting": "approve or reject the pause above", "paused": f"remove the reason, then {SCRIPT} task "
                 f"continue {where} (or choose another model: task select)", "interrupted": f"{SCRIPT} task continue "
                 f"{where}", "coding": f"{SCRIPT} task continue {where}", "testing": f"{SCRIPT} task continue {where}",
                 "reviewing": f"{SCRIPT} task continue {where}",
                 "completed": f"{SCRIPT} task result {where} shows the change (new files too) and the git commands "
                              f"that take it into your project; the task never writes the project folder",
                 "not_completed": f"see the reason above; the clone keeps the work ({worktree}); {SCRIPT} task "
                                  f"result {where} shows it"}
        if record["status"] in hints:
            self.say(f"  next: {hints[record['status']]}")
        return {"waiting": WAITING, "paused": PAUSED, "not_completed": NOT_COMPLETED}.get(record["status"], OK)

    def unsettled_lines(self, record: Mapping[str, Any]) -> None:
        """This task's calls cut short, in every profile it used (an earlier one too, after a `task select`), each once;
        the package keeps them by conversation, so another task's never shows here."""
        from integrations.local_runner import task_profiles
        seen: set[str] = set()
        for profile in task_profiles(record):
            for name in ROLES:
                current = Role.from_record(record["roles"][name]).profile == profile
                for op in self.accounts(profile).unsettled(record["project_path"], record["conversations"][name]):
                    key = str(op.get("op") or (profile, op.get("provider"), op.get("time")))
                    if key in seen:
                        continue
                    seen.add(key)
                    if current:
                        self.say(f"  the {name}'s call to {op['provider']} at {op['time']} was cut short: whether it "
                                 f"was answered is not known, so the task sends nothing until you settle it, after "
                                 f"looking at the tool's own record:", f"    {op['settle']}")
                    else:
                        self.say(f"  the {name}'s earlier call to {op['provider']} at {op['time']} (profile "
                                 f"{profile}, which this task no longer uses for the {name}) was cut short: whether "
                                 f"it was answered is not known, and nothing of it was sent again; settle it after "
                                 f"looking at the tool's own record:", f"    {op['settle']}")

    def task_usage(self) -> int:
        runner, record = self.task_record()
        from integrations.local_runner import task_profiles
        names = list(record["conversations"].values())
        found = [self.accounts(profile).task_usage(record["project_path"], names) for profile in task_profiles(record)]
        self.say(f"task {record['task']}: its model calls, from local-ai-accounts' records of its conversations "
                 f"({', '.join(names)})", "reported by each tool for each call (not reported: unknown, never 0):")
        calls = sorted((c for part in found for c in part["calls"]), key=lambda c: str(c.get("time")))
        for call in calls:
            self.say(*call_lines(call))
        if not calls:
            self.say("  no call yet")
        roles = list(dict.fromkeys(role for part in found for role in part["by_role"]))
        self.say(f"local totals, by role and for the task: each sum over the calls that reported it; "
                 f"{LOCAL_SCOPE_NOTE}")
        for role in roles:
            self.say(*sum_lines(role, merge([part["by_role"][role] for part in found if role in part["by_role"]])))
        self.say(*sum_lines("the task", merge([part["total"] for part in found])))
        self.say("estimates: none; no documented conversion turns these counts into a plan's quota, so no remaining "
                 "quota is computed, and a cache share is a cache measure, not quota saved")
        steps, open_steps = runner.steps(record)          # the journal's too: whole after a hard stop, each once
        resumed = [s for s in steps
                   if s.get("mode") in ("resume", "update", "replace") and s.get("status") == "answered"]
        if resumed:
            sent = sum(s["resume_chars"] for s in resumed)
            whole = sum(s["new_chars"] for s in resumed)
            self.say(f"context: {len(resumed)} call(s) continued their session and sent {sent:,} characters, where "
                     f"new sessions would have needed {whole:,} (characters of text, not tokens or quota)")
        if open_steps:
            self.say(f"model steps with no recorded end: {len(open_steps)} (a call cut short: not taken as answered "
                     f"and never sent again by itself; `task status` shows how to settle it)")
        return OK

    def task_result(self) -> int:
        """The task's change and the commands that take it into the project; this module runs none of them."""
        runner, record = self.task_record()
        found = runner.publish(record)
        if not found["files"]:
            self.say(f"task {record['task']}: the clone holds no change against {record['base_commit'][:10]}")
            return OK
        clone = runner.run_dir(record["project"], record["task"]) / "worktree"
        project = record["project_path"]
        if record["status"] != "completed":
            reason = (record.get("reason") or {}).get("message")
            self.say(f"task {record['task']} is NOT completed ({record['status']}"
                     + (f": {printable(reason)}" if reason else "") + "): this change did not pass its required "
                     "checks; take it in only if you have checked it yourself")
        self.say(f"task {record['task']}: {len(found['files'])} file(s) changed against {found['base'][:10]}, kept "
                 f"as the commit {found['commit'][:10]} on the branch {found['branch']} of the task's clone:")
        self.say(*[f"  {status}  {printable(path)}" for status, path in found["files"]])
        self.say("look at it, in your project (nothing is changed by these two):",
                 f"  git -C \"{project}\" fetch \"{clone}\" {found['branch']}",
                 f"  git -C \"{project}\" diff {found['base'][:10]} FETCH_HEAD",
                 "take it in (your working tree clean first; the change arrives staged, not committed: test it and "
                 "commit it yourself):",
                 f"  git -C \"{project}\" merge --squash FETCH_HEAD",
                 "or, as a patch file:",
                 f"  git -C \"{project}\" apply --3way \"{found['patch']}\"")
        return OK if record["status"] == "completed" else NOT_COMPLETED

    def task_limits(self) -> int:
        runner, record = self.task_record()
        changes = {k: v for k, v in self.limit_args().items() if v is not None}
        problems = limits_problems({**record["limits"], **changes})
        if problems:
            return self.refuse("; ".join(problems))
        if record["status"] in ("completed", "not_completed"):
            return self.refuse(f"task {record['task']} has ended ({record['status']}); its limits no longer apply")
        runner.set_limits(record, changes, self.args.why)
        return self.show_task(runner, record)


def _same_version(installed: str, pinned: str) -> bool:
    """1.2 and 1.2.0, or 2026.07.22 and 2026.7.22, are one version; anything else is compared as written."""
    if NUMERIC_VERSION.fullmatch(installed) and NUMERIC_VERSION.fullmatch(pinned):
        def key(text: str) -> tuple[int, ...]:
            parts = [int(part) for part in text.split(".")]
            while len(parts) > 1 and parts[-1] == 0:
                parts.pop()
            return tuple(parts)
        return key(installed) == key(pinned)
    return installed.strip().lower() == pinned.strip().lower()


def _requirement_lines(path: Path) -> Iterator[tuple[int, str]]:
    """(line number, text) of a requirements file's lines that are not empty or a comment."""
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.split("#", 1)[0].strip()
        if line:
            yield number, line


def runtime_problems(requirements: Path | None = None,
                     version_of: Callable[[str], str] = importlib.metadata.version) -> list[str]:
    """What this Python lacks of the release's pinned runtime (`RUNTIME` unless named): a package not installed, one
    at another version, a line that is not a pin; empty when every pin holds, or when there is no such file."""
    path = RUNTIME if requirements is None else requirements
    if not path.is_file():
        return []
    problems: list[str] = []
    try:
        lines = list(_requirement_lines(path))
    except (OSError, UnicodeDecodeError) as exc:
        return [f"{path.name} cannot be read: {type(exc).__name__}"]
    for number, line in lines:
        pin = PIN.fullmatch(line)
        if pin is None:
            problems.append(f"line {number} is not a pinned requirement (name==version): {line!r}")
            continue
        name, pinned = pin[1], pin[2]
        try:
            installed = version_of(name)
        except importlib.metadata.PackageNotFoundError:
            problems.append(f"{name}=={pinned} is not installed")
            continue
        if not _same_version(installed, pinned):
            problems.append(f"{name} is {installed}, not {pinned}")
    return problems


def modules_problem() -> str | None:
    """Why the task flow's modules do not load in this Python, or None when they do: they are imported, nothing in
    them is called."""
    try:
        for name in TASK_MODULES:
            importlib.import_module(name)
    except Exception as exc:  # noqa: BLE001 - a check: whatever stops them loading is reported with its kind
        return f"{type(exc).__name__}: {printable(exc)}"
    return None


def _listed(problems: Sequence[str]) -> str:
    more = len(problems) - SHOWN
    return "; ".join(problems[:SHOWN]) + (f"; and {more} more" if more > 0 else "")


def not_ready(problems: Sequence[str]) -> str:
    """A command's refusal while the install is incomplete: what is missing, and the command that installs it."""
    return (f"not ready, so nothing was done: this Python ({sys.executable}) lacks what the task flow needs: "
            f"{_listed(problems)}.\nRun the release's Install.cmd again (README, \"How do I install it?\"); or, by "
            f"hand from the agent-platform folder, install it, then run `integrations\\local_tasks.py check` until it "
            f"says ready:\n  {INSTALL_COMMAND}")


def check(args: argparse.Namespace, env: Mapping[str, str], api: ModuleType | None, out: TextIO) -> int:
    """`check`: whether this install is ready, part by part (the pinned runtime, local-ai-accounts' version, contract
    and interface, the task flow's modules). Nothing is called (no model, account or Docker) and nothing is written."""
    def say(text: str) -> None:
        print(text, file=out)

    ready = True
    say(f"python: {sys.executable} ({platform.python_version()})")
    if not RUNTIME.is_file():
        say(f"pinned runtime: no {RUNTIME.name} next to integrations/ (a checkout of the repository, whose environment "
            f"comes from requirements.txt): not checked")
    else:
        problems = runtime_problems()
        try:
            count = sum(1 for _, line in _requirement_lines(RUNTIME) if PIN.fullmatch(line))
        except (OSError, UnicodeDecodeError):
            count = 0
        if problems:
            ready = False
            say(f"pinned runtime ({RUNTIME.name}): {len(problems)} of {count} not as pinned: {_listed(problems)}")
        else:
            say(f"pinned runtime ({RUNTIME.name}): {count} package(s) installed as pinned")
    module: ModuleType | None = None
    try:
        module = api or load_api(args.package or env.get(PACKAGE_VARIABLE))
        problems = contract_problems(module, TASKS)
    except NotEnabled as exc:
        problems = [str(exc)]
    except Exception as exc:  # noqa: BLE001 - a check: a package that does not even import is reported, not raised
        problems = [f"{type(exc).__name__}: {printable(exc)}"]
    if problems:
        ready = False
        say("local-ai-accounts: not usable: " + "; ".join(problems))
    else:
        version = package_version(module) if module is not None else None
        say(f"local-ai-accounts: {version or 'its version not stated'}, with the contract and the interface the task "
            f"flow needs")
    problem = modules_problem()
    ready = ready and problem is None
    say(f"the task flow's modules: do not load: {problem}" if problem else "the task flow's modules: loaded")
    if ready:
        say("ready: nothing was called (no model, account or Docker) and nothing was written")
        return OK
    say("not ready: run the release's Install.cmd again; or, by hand from the agent-platform folder, install it, then "
        "run this check again:")
    say(f"  {INSTALL_COMMAND}")
    return NOT_ENABLED


def _limit_options(command: argparse.ArgumentParser) -> None:
    command.add_argument("--review-rounds", type=int, help=f"fix rounds after a review (default {LIMITS['review_rounds']})")
    command.add_argument("--max-requests", type=int,
                         help=f"model calls per task, writer, reviewer and helpers together (default "
                              f"{LIMITS['max_requests']})")
    command.add_argument("--max-minutes", type=int, help=f"working minutes per task (default {LIMITS['max_minutes']})")
    command.add_argument("--coder-turns", type=int, help=f"model turns of the first coding (default {LIMITS['coder_turns']})")
    command.add_argument("--fix-turns", type=int, help=f"model turns of each fix (default {LIMITS['fix_turns']})")


def _test_options(command: argparse.ArgumentParser) -> None:
    command.add_argument("--command", dest="test_command",
                         help="Lite: the project's own test command instead of pytest, as one quoted "
                                           "text (\"npm test -- --run\"); no shell is added; passed only on exit "
                                           "code 0 of a run that happened")
    command.add_argument("--test-arg", action="append", help="a pytest argument (repeat for each)")
    command.add_argument("--test-cwd", help="the folder the tests run from, inside the project (default .)")
    command.add_argument("--lock", help="the project's requirements file for the sandbox image (default: none)")
    command.add_argument("--test-timeout", type=int, help="seconds (at most 600, the sandbox's limit)")


def parser() -> argparse.ArgumentParser:
    found = argparse.ArgumentParser(prog="local_tasks", description=__doc__.split("\n\n")[0])
    found.add_argument("--package", help=f"the local-ai-accounts folder (default: the installed package, else "
                                         f"${PACKAGE_VARIABLE})")
    found.add_argument("--home", help="local-ai-accounts' data folder (default: its own)")
    found.add_argument("--data", help="agent-platform's local data folder (default: AP_LOCAL_HOME, else local app data)")
    groups = found.add_subparsers(dest="group", required=True)
    project = groups.add_parser("project", help="a project's choices: writer, reviewer, tests, limits")
    commands = project.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="make a git repository folder a project of the task flow")
    init.add_argument("--dir", required=True)
    for name in ROLES:
        init.add_argument(f"--{name}", required=True, help="PROVIDER[:MODEL], a tool the package offers")
        init.add_argument(f"--{name}-profile", default="default", help="the local-ai-accounts profile (default)")
        init.add_argument(f"--{name}-alt", action="append", help="an allowed alternative PROVIDER[:MODEL] (repeat)")
    _test_options(init)
    _limit_options(init)
    show = commands.add_parser("show", help="the project's choices and what they map to in local-ai-accounts")
    show.add_argument("--dir", required=True)
    role = commands.add_parser("set-role", help="change who writes or reviews (kept in the history)")
    role.add_argument("--dir", required=True)
    role.add_argument("--role", required=True, choices=ROLES)
    role.add_argument("--use", required=True, help="PROVIDER[:MODEL]")
    role.add_argument("--profile", help="the local-ai-accounts profile (default: the role's current one)")
    role.add_argument("--alt", action="append", help="an allowed alternative (replaces the current ones; repeat)")
    role.add_argument("--clear-alts", action="store_true", help="no alternatives")
    role.add_argument("--codex-trial", action="store_true", help=CODEX_TRIAL_HELP)
    role.add_argument("--effort", help=EFFORT_HELP)
    role.add_argument("--why", help="a note kept with the change")
    tests = commands.add_parser("set-tests", help="how the project's tests run in the sandbox")
    tests.add_argument("--dir", required=True)
    _test_options(tests)
    tests.add_argument("--pytest", action="store_true", help="back to python -m pytest (the default)")
    tests.add_argument("--no-lock", action="store_true", help="no requirements file: the test tools only")
    environment = commands.add_parser("set-environment", help="Lite: the Docker image the tests run in, one already "
                                                              "on this computer that you approve (never pulled or "
                                                              "built), or the default")
    environment.add_argument("--dir", required=True)
    choice = environment.add_mutually_exclusive_group(required=True)
    choice.add_argument("--image", help="an image reference or id; its image id now is what is approved")
    choice.add_argument("--default", action="store_true", help="the default: the Python base, the requirements file")
    environment.add_argument("--why", help="a note kept with the change")
    trying = commands.add_parser("try-tests", help="run the project's tests once, as a task would, on a clone of its "
                                                   "last commit, with no model: a check of the command and the "
                                                   "environment")
    trying.add_argument("--dir", required=True)
    tests.add_argument("--why")
    limits = commands.add_parser("set-limits", help="the flow's rounds, requests, minutes and turns")
    limits.add_argument("--dir", required=True)
    _limit_options(limits)
    limits.add_argument("--why")
    task = groups.add_parser("task", help="a change to a project: coding, tests, review, fixes")
    steps = task.add_subparsers(dest="command", required=True)
    run = steps.add_parser("run", help="start a task on a clone of the project's last commit")
    run.add_argument("--dir", required=True)
    run.add_argument("--allow-dotenv-folder", action="store_true",
                     help="the commit holds dotenv files: work anyway (the task's tools still never read them)")
    run.add_argument("statement", help="what to change, or - to read it from stdin")
    for name, text in (("continue", "go on from where the task stopped"), ("status", "where the task stands"),
                       ("approve", "approve the operation the task waits at"),
                       ("reject", "reject the operation the task waits at"),
                       ("usage", "what the task's calls used, by role: as reported, local totals, no estimates"),
                       ("result", "the task's change, and the git commands that take it into your project"),
                       ("limits", "change this task's limits (kept with what they replaced)")):
        step = steps.add_parser(name, help=text)
        step.add_argument("--dir", required=True)
        step.add_argument("--task", required=True)
        if name in ("approve", "reject"):
            step.add_argument("--pause", required=True, help="the pause's id, as `task status` shows it")
            step.add_argument("--note", help="a note the model gets with the answer")
        if name == "limits":
            _limit_options(step)
            step.add_argument("--why")
    select = steps.add_parser("select", help="change who writes or reviews for this task, from its next call")
    select.add_argument("--dir", required=True)
    select.add_argument("--task", required=True)
    select.add_argument("--role", required=True, choices=ROLES)
    select.add_argument("--use", required=True, help="PROVIDER[:MODEL]")
    select.add_argument("--profile", help="the local-ai-accounts profile (default: the role's current one)")
    select.add_argument("--alt", action="append", help="an allowed alternative (replaces the current ones; repeat)")
    select.add_argument("--clear-alts", action="store_true")
    select.add_argument("--codex-trial", action="store_true", help=CODEX_TRIAL_HELP)
    select.add_argument("--effort", help=EFFORT_HELP)
    select.add_argument("--why")
    listing = steps.add_parser("list", help="the project's tasks")
    listing.add_argument("--dir", required=True)
    groups.add_parser("check", help="is this install ready? the pinned runtime, the package and the task flow's "
                                    "modules, each said; no model, account or Docker is used")
    return found


def main(argv: Sequence[str] | None = None, environ: Mapping[str, str] | None = None, api: ModuleType | None = None,
         out: TextIO | None = None, err: TextIO | None = None) -> int:
    out, err = out or sys.stdout, err or sys.stderr
    for stream in (out, err):
        if stream in (sys.stdout, sys.stderr) and callable(getattr(stream, "reconfigure", None)):
            stream.reconfigure(errors="backslashreplace")
    env = dict(os.environ if environ is None else environ)
    args = parser().parse_args(argv)
    if args.group == "check":
        return check(args, env, api, out)
    missing = runtime_problems()
    if missing:                              # an incomplete install: no command does anything (RUNTIME)
        print(not_ready(missing), file=err)
        return NOT_ENABLED
    try:
        module = api or load_api(args.package or env.get(PACKAGE_VARIABLE))
    except NotEnabled as exc:
        print(str(exc), file=err)
        return NOT_ENABLED
    problems = contract_problems(module, TASKS if args.group == "task" else PROJECTS)
    if problems:
        print("local-ai-accounts is not used: its contract is not the one the task flow relies on: "
              + "; ".join(problems), file=err)
        return NOT_ENABLED
    refusals: tuple[type[Exception], ...] = (ProjectError,)
    if args.group == "task" or getattr(args, "command", None) == "try-tests":   # the agent's loop (LangGraph) is
        # loaded only for the commands that run something of a task's: its steps, or the tests once
        try:
            from integrations.local_runner import TaskError
        except ImportError as exc:           # said as what is missing, not as a traceback
            print(not_ready([f"the task flow's modules do not load ({type(exc).__name__}: {printable(exc)})"]),
                  file=err)
            return NOT_ENABLED
        refusals = (ProjectError, TaskError)
    try:
        flow = Flow(module, args, env, out, err)
        return getattr(flow, f"{args.group}_{args.command.replace('-', '_')}")()
    except refusals as exc:
        return _refused(err, str(exc))
    except Exception as exc:                       # the package's own refusals: a bad profile, unreadable records
        print(f"{type(exc).__name__}: {printable(exc)}", file=err)
        return FAILED


def _refused(err: TextIO, why: str) -> int:
    print(f"refused: {why}", file=err)
    return REFUSED


if __name__ == "__main__":
    sys.exit(main())
