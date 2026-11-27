"""Projects of the local task flow: who writes the code and who reviews it (a local-ai-accounts profile, a provider, a
model and the alternatives the owner allows), how the project's tests run, and the flow's limits (outside the
roadmap: a proposal; docs/local-tasks.md).

A project is a git repository folder on this computer. Its record lives in agent-platform's own data folder
(AP_LOCAL_HOME, else %LOCALAPPDATA%\\agent-platform-local, or $XDG_DATA_HOME / ~/.local/share), never inside the project
and never inside a git checkout, where a record could be committed. Its id is local-ai-accounts' own key for the folder
(api.project_key: the hash of the resolved path), so the package's conversations for the folder are found by it, and
the task flow's run folders sit under runs/<id>/.

A choice is checked against the package before it is kept: the provider must be one the package offers and one that
can answer model-only turns (CONTRACT["model_only_turns"]); Codex cannot, since its turns run shell commands it chooses.
Codex's model-only trial (local-ai-accounts 0.4.4) is the one exception, and only on the owner's explicit
`--codex-trial`, only while the package states it available (it is locked until verified), and with no alternatives.
Every change keeps what it replaced in the record's history; nothing is deleted. Standard library only.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

HOME_VARIABLE = "AP_LOCAL_HOME"
APP_DIR = "agent-platform-local"
SCHEMA = 1
ROLES = ("coder", "reviewer")
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")            # a profile, as local-ai-accounts names one
MODEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,99}$")          # checked again by the package before each call
PROVIDER = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
# An effort level (local-ai-accounts 0.4.6): a short word as the tool names it (low, medium, high, xhigh, max); the
# package gives it only when the role's model lists it, checked before every call. "default" on a command line: none,
# the tool's own default.
EFFORT = re.compile(r"^[a-z][a-z0-9_-]{0,15}$")
DEFAULT_EFFORT = "default"
LIMITS = {"review_rounds": 2, "max_requests": 60, "max_minutes": 120, "coder_turns": 40, "fix_turns": 25}
LIMIT_RANGES = {"review_rounds": (0, 5), "max_requests": (1, 500), "max_minutes": (1, 24 * 60),
                "coder_turns": (1, 200), "fix_turns": (1, 200)}
TESTS = {"args": ["-q", "-p", "no:cacheprovider"], "cwd": ".", "lock": None, "timeout_s": 300}
TEST_TIMEOUT_MAX = 600                    # sandbox/policy.yaml's limit
SAFE_ARG = re.compile(r"^[A-Za-z0-9_./:=@,+-]{1,200}$")          # a pytest argument: no shell is involved, but no
SAFE_PATH = re.compile(r"^(?!/)(?!.*\.\.)[A-Za-z0-9_./-]{1,200}$")  # odd character reaches the container either
# Lite tests (integrations/local_lite.py): the project's own command, an argument list with no shell added, each
# argument printable; and the environment, kept apart: an approved image by its id.
TEST_KINDS = ("pytest", "command")
COMMAND_ARG = re.compile(r"[^\x00-\x1f\x7f]{1,300}")
COMMAND_MAX_ARGS = 40
IMAGE_ID = re.compile(r"sha256:[0-9a-f]{64}")


class ProjectError(Exception):
    """A project or a choice that cannot be used, with the reason; nothing was written."""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def git_checkout_above(path: Path) -> Path | None:
    for folder in (path, *path.parents):
        if (folder / ".git").exists():
            return folder
    return None


def data_home(environ: Mapping[str, str] | None = None) -> Path:
    """agent-platform's own local data folder: AP_LOCAL_HOME, else the user's local app data. Refused inside a git
    checkout."""
    env = os.environ if environ is None else environ
    if env.get(HOME_VARIABLE):
        home = Path(env[HOME_VARIABLE])
    elif sys.platform == "win32":
        base = env.get("LOCALAPPDATA")
        home = (Path(base) if base else Path.home() / "AppData" / "Local") / APP_DIR
    else:
        base = env.get("XDG_DATA_HOME")
        home = (Path(base) if base else Path.home() / ".local" / "share") / APP_DIR
    home = home.expanduser().resolve()
    checkout = git_checkout_above(home)
    if checkout is not None:
        raise ProjectError(f"the data folder {home} is inside the git checkout {checkout}, where the records (which "
                           f"hold the project's code) could be committed; set {HOME_VARIABLE} to a folder outside "
                           f"every repository")
    return home


def write_json(path: Path, data: Any) -> None:
    """Atomically, UTF-8 with LF line endings."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    os.replace(temporary, path)


def read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, json.JSONDecodeError) as exc:
        raise ProjectError(f"{path} cannot be read: {exc}") from None


@dataclass(frozen=True)
class Choice:
    provider: str
    model: str | None = None

    @classmethod
    def parse(cls, spec: str) -> Choice:
        """"provider" or "provider:model" (a model may hold "/" or further ":")."""
        provider, _, model = spec.strip().partition(":")
        return cls(provider, model or None)

    def text(self) -> str:
        return f"{self.provider}:{self.model}" if self.model else f"{self.provider} (its default model)"


@dataclass(frozen=True)
class Role:
    profile: str
    choice: Choice
    alternatives: tuple[Choice, ...] = field(default_factory=tuple)
    # The owner's explicit choice of Codex's model-only trial (local-ai-accounts 0.4.4, CONTRACT["model_only_trial"]):
    # off unless `--codex-trial` names it, and kept only while the package states the trial available.
    codex_trial: bool = False
    # The effort level given to the role's tool on every call (local-ai-accounts 0.4.6, CONTRACT["effort"]); None: the
    # tool's own default, nothing given. It belongs to the role's profile, provider and model, and goes with them.
    effort: str | None = None

    def as_record(self) -> dict[str, Any]:
        record = {"profile": self.profile, "provider": self.choice.provider, "model": self.choice.model,
                  "alternatives": [asdict(alt) for alt in self.alternatives]}
        if self.codex_trial:
            record["codex_trial"] = True
        if self.effort:
            record["effort"] = self.effort
        return record

    @classmethod
    def from_record(cls, record: Mapping[str, Any]) -> Role:
        effort = record.get("effort")
        return cls(str(record["profile"]), Choice(str(record["provider"]), record.get("model")),
                   tuple(Choice(str(a["provider"]), a.get("model")) for a in record.get("alternatives") or []),
                   codex_trial=record.get("codex_trial") is True,
                   effort=effort if isinstance(effort, str) and EFFORT.match(effort) else None)

    def text(self) -> str:
        return (self.choice.text() + (f", effort {self.effort}" if self.effort else "") +
                (" on Codex's model-only trial (your explicit choice)" if self.codex_trial else ""))


def model_only(contract: Mapping[str, Any]) -> tuple[set[str], dict[str, str]]:
    """The providers that can answer a model-only turn, and why the others cannot (the package's own words)."""
    found = contract.get("model_only_turns") if isinstance(contract.get("model_only_turns"), Mapping) else {}
    providers = {str(p) for p in found.get("providers") or []}
    refused = {str(k): str(v) for k, v in (found.get("refused") or {}).items()}
    return providers, refused


def model_only_trial(contract: Mapping[str, Any], provider: str) -> tuple[bool, str]:
    """Whether the package states a provider's model-only trial available, and why not (the package's own words)."""
    found = contract.get("model_only_trial")
    providers = found.get("providers") if isinstance(found, Mapping) else None
    entry = providers.get(provider) if isinstance(providers, Mapping) else None
    if not isinstance(entry, Mapping):
        return False, "the package states no model-only trial for it (local-ai-accounts 0.4.4 states Codex's)"
    return entry.get("available") is True, str(entry.get("why") or "no reason given")


def choice_problems(choice: Choice, rows: Sequence[Mapping[str, Any]], contract: Mapping[str, Any],
                    trial: bool = False) -> list[str]:
    """Why this provider and model cannot write or review in the task flow; empty when they can be kept. The package
    checks each call again (its gate: sign-in, statements, prices), so this is the first check, not the only one. With
    `trial` (the owner's --codex-trial), Codex is kept only while the package states its model-only trial available:
    the trial's own turns then switch its tools off, and the package refuses a trial turn unless codex's Windows sandbox
    reads ready, and its answer unless the turn made one model request and no tool call."""
    problems = []
    if not PROVIDER.match(choice.provider):
        return [f"{choice.provider!r} is not a provider name"]
    if choice.model is not None and not MODEL.match(choice.model):
        problems.append(f"the model name {choice.model!r} has characters a model name does not have")
    row = next((r for r in rows if r.get("provider") == choice.provider), None)
    if row is None:
        return [*problems, f"{choice.provider} is not a tool local-ai-accounts knows"]
    if not row.get("offered"):
        problems.append(f"{choice.provider} is not offered: {row.get('not_offered') or row.get('blocked')}")
    elif row.get("blocked"):
        problems.append(f"{choice.provider} is blocked: {row['blocked']}")
    if trial:
        if choice.provider != "codex":
            return [*problems, "the model-only trial (--codex-trial) is Codex's only"]
        available, why = model_only_trial(contract, choice.provider)
        return problems if available else [*problems, f"codex's model-only trial is not available: {why}"]
    able, refused = model_only(contract)
    if choice.provider not in able:
        why = refused.get(choice.provider) or "the package does not state that it can answer without tools"
        problems.append(f"{choice.provider} cannot answer a model-only turn: {why}")
    if row.get("runs_shell_commands") is not False:
        problems.append(f"{choice.provider}'s turns run, or may run, shell commands it chooses (the package's "
                        f"runs_shell_commands: {row.get('runs_shell_commands')!r}), which could run the project's code "
                        f"on this computer, outside agent-platform's sandbox")
    return problems


def role_problems(role: Role, rows: Sequence[Mapping[str, Any]], contract: Mapping[str, Any]) -> list[str]:
    problems = [] if NAME.match(role.profile) else [f"{role.profile!r} is not a profile name"]
    problems += choice_problems(role.choice, rows, contract, trial=role.codex_trial)
    if role.effort is not None and not EFFORT.match(role.effort):
        problems.append(f"{role.effort!r} is not an effort level (low, medium, high, xhigh, max, or {DEFAULT_EFFORT})")
    elif role.effort is not None and not isinstance(contract.get("effort"), Mapping):
        problems.append("this local-ai-accounts takes no effort level (an older version: 0.4.6 takes one)")
    if role.codex_trial and role.alternatives:
        problems.append("a role on Codex's model-only trial takes no alternatives: the trial has no fallback")
    seen = {role.choice}
    for alternative in role.alternatives:
        if alternative in seen:
            problems.append(f"the alternative {alternative.text()} is named twice")
        seen.add(alternative)
        problems += [f"alternative {alternative.text()}: {p}" for p in choice_problems(alternative, rows, contract)]
    return problems


def tests_problems(tests: Mapping[str, Any]) -> list[str]:
    """What is wrong with a project's test settings: pytest's (the default: `args`) or a command of its own (Lite:
    `kind` "command" and `command`), with `cwd`, `lock` and `timeout_s` for both."""
    problems = []
    kind = tests.get("kind", "pytest")
    if kind not in TEST_KINDS:
        problems.append(f"tests.kind is pytest or command, not {kind!r}")
    if kind == "command":
        command = tests.get("command")
        if not (isinstance(command, list) and 1 <= len(command) <= COMMAND_MAX_ARGS
                and all(isinstance(a, str) and COMMAND_ARG.fullmatch(a) for a in command)):
            problems.append(f"the test command is 1..{COMMAND_MAX_ARGS} arguments of 1..300 printable characters "
                            f"each (no shell is involved)")
        return problems + _common_test_problems(tests)
    args = tests.get("args")
    if not isinstance(args, list) or not all(isinstance(a, str) and SAFE_ARG.match(a) for a in args):
        problems.append("test arguments are pytest arguments of letters, digits and _ . / : = @ , + - only")
    return problems + _common_test_problems(tests)


def environment_problems(environment: Any) -> list[str]:
    """An approved test environment (local_lite.approve_image), or None for the default."""
    if environment is None:
        return []
    if not isinstance(environment, Mapping) or environment.get("kind") != "image":
        return ["the environment is an approved image (kind image) or the default"]
    problems = []
    if not IMAGE_ID.fullmatch(str(environment.get("id"))):
        problems.append("the approved image has no image id (sha256:…)")
    if not (isinstance(environment.get("image"), str) and COMMAND_ARG.fullmatch(environment["image"])):
        problems.append("the approved image has no reference")
    return problems


def _common_test_problems(tests: Mapping[str, Any]) -> list[str]:
    problems = []
    for key in ("cwd", "lock"):
        value = tests.get(key)
        if value is not None and (not isinstance(value, str) or not SAFE_PATH.match(value)):
            problems.append(f"tests.{key} must be a relative path inside the project, without '..'")
    timeout = tests.get("timeout_s")
    if not isinstance(timeout, int) or isinstance(timeout, bool) or not 1 <= timeout <= TEST_TIMEOUT_MAX:
        problems.append(f"tests.timeout_s must be 1..{TEST_TIMEOUT_MAX} seconds (the sandbox's limit)")
    return problems


def limits_problems(limits: Mapping[str, Any]) -> list[str]:
    problems = []
    for key, (low, high) in LIMIT_RANGES.items():
        value = limits.get(key)
        if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
            problems.append(f"limits.{key} must be a whole number {low}..{high}")
    unknown = sorted(set(limits) - set(LIMIT_RANGES))
    if unknown:
        problems.append(f"unknown limits: {', '.join(unknown)}")
    return problems


def git_head(directory: Path) -> str | None:
    """The commit the project's HEAD names (git rev-parse, which runs nothing of the project's); None when none."""
    done = subprocess.run(["git", "-C", str(directory), "rev-parse", "--verify", "--quiet", "HEAD^{commit}"],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    return done.stdout.strip() if done.returncode == 0 and done.stdout.strip() else None


class Projects:
    """The project records under one data folder."""

    def __init__(self, home: Path) -> None:
        self.home = home

    def record_file(self, key: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{16}", key):
            raise ProjectError(f"not a project id: {key!r}")
        return self.home / "projects" / f"{key}.json"

    def runs(self, key: str) -> Path:
        self.record_file(key)
        return self.home / "runs" / key

    def load(self, key: str) -> dict[str, Any] | None:
        record = read_json(self.record_file(key))
        if record is not None and (not isinstance(record, dict) or record.get("schema") != SCHEMA):
            raise ProjectError(f"the record of project {key} is not one this version reads (schema {SCHEMA})")
        return record

    def require(self, key: str, directory: Path) -> dict[str, Any]:
        record = self.load(key)
        if record is None:
            raise ProjectError(f"{directory} is not a project of the task flow yet: run `project init --dir "
                               f"{directory}` first")
        return record

    def create(self, key: str, directory: Path, roles: Mapping[str, Role], tests: Mapping[str, Any],
               limits: Mapping[str, Any]) -> dict[str, Any]:
        if self.load(key) is not None:
            raise ProjectError(f"{directory} is a project already (id {key}); change it with set-role, set-tests or "
                               f"set-limits")
        time = now()
        record = {"schema": SCHEMA, "project": key, "path": str(directory.resolve()), "created": time,
                  "updated": time, "roles": {name: roles[name].as_record() for name in ROLES},
                  "tests": dict(tests), "limits": dict(limits), "history": []}
        write_json(self.record_file(key), record)
        return record

    def change(self, key: str, directory: Path, part: str, value: Any, why: str | None = None) -> dict[str, Any]:
        """Replace one part ("roles.coder", "roles.reviewer", "tests" or "limits"), keeping what it replaced."""
        record = self.require(key, directory)
        section, _, name = part.partition(".")
        holder = record[section] if name else record
        slot = name or section
        before = holder.get(slot)
        if before == value:
            return record
        holder[slot] = value
        record["updated"] = now()
        record["history"].append({"time": record["updated"], "part": part, "before": before, "after": value,
                                  "why": why})
        write_json(self.record_file(key), record)
        return record

    def tasks(self, key: str) -> list[dict[str, Any]]:
        """The task flow's tasks of this project, newest first, as their task.json files say."""
        found = []
        folder = self.runs(key)
        if folder.is_dir():
            for path in folder.glob("*/task.json"):
                record = read_json(path)
                if isinstance(record, dict):
                    found.append(record)
        return sorted(found, key=lambda r: str(r.get("created", "")), reverse=True)


def role_of(record: Mapping[str, Any], name: str) -> Role:
    return Role.from_record(record["roles"][name])


def effort_problem(found: Mapping[str, Any] | None, effort: str) -> str | None:
    """Why `effort` cannot be given to a model, from the package's own word on its levels (LocalAccounts.efforts:
    `efforts`, None when not known, and `basis`), or None when it can. No other level is ever put in its place: a max
    the model does not take is said, never lowered."""
    if not isinstance(found, Mapping):
        return f"the model's effort levels could not be read, so effort {effort} is not set"
    model = found.get("model") or "its default model"
    levels, basis = found.get("efforts"), found.get("basis") or "the package"
    if not isinstance(levels, list):
        return f"the effort levels of {model} are not known here ({basis}), so effort {effort} is not set"
    if not levels:
        return f"{model} takes no effort level ({basis}), so effort {effort} is not set"
    if effort not in levels:
        return (f"{model} does not take effort {effort} (its levels: {', '.join(map(str, levels))}; {basis}); no "
                f"other level is set in its place")
    return None
