"""How agent-platform finds local-ai-accounts and checks it before anything runs (outside the roadmap: a proposal;
docs/local-tasks.md).

local-ai-accounts is a separate package (its own INTEGRATION.md is the contract). It is found in one of two places,
never by a fixed path:

1. the folder named by --package or LAI_PACKAGE (the one that holds local_ai_accounts/), for work on the package
   itself; it is loaded from there without changing sys.path, so nothing else in that folder can shadow a module;
2. else the distribution installed in this Python environment (`pip install local_ai_accounts-<version>-py3-none-any.whl`,
   docs/local-tasks.md), whose files must be the ones imported.

Either way it is used only when its version is one this code was written for (SUPPORTED), its contract says what
agent-platform relies on (EXPECTED_CONTRACT) and it has the interface the caller needs: the door's read-only questions
(integrations/local_accounts.py) or, in addition, the task flow's model-only turns (integrations/local_tasks.py).
Anything else is NotEnabled with the reason, and nothing runs. Standard library only.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import importlib.util
import inspect
import re
import sys
from collections.abc import Callable, Mapping
from pathlib import Path
from types import ModuleType
from typing import Any

PACKAGE_VARIABLE = "LAI_PACKAGE"
DISTRIBUTION = "local-ai-accounts"
MODULE = "local_ai_accounts"
# The versions this code was written for: at least the first, below the second. 0.4.0 added the task flow's interface
# (model-only turns, usage by role, the mapping views) and a package that installs as a wheel.
SUPPORTED = ("0.4.0", "0.5.0")
VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)")

# What agent-platform relies on (the package's INTEGRATION.md): a package whose contract says otherwise is not used.
EXPECTED_CONTRACT: dict[str, Any] = {
    "version": 1, "writes_project_files": False, "runs_project_commands": False,
    "uses_agent_platform_sandbox": False, "uses_agent_platform_approval_gate": False, "answers_are_untrusted": True,
    "paid_routes": "refused", "keys_passed_to_tools": False, "unknown_counts": "None, never 0",
    "local_totals": "this profile's calls only", "estimates": "none",
    "registry": "offered, not_offered, runs_shell_commands, support"}
# What each caller needs, each level including the ones before it: the door's read-only questions; the task flow's
# project records (the folder's key, its conversations, the user's statements, read only); the task flow's model-only
# turns (CONTRACT["api"] 2). Each method with these parameters.
DOOR, PROJECTS, TASKS = "door", "projects", "tasks"
LEVELS = {DOOR: (DOOR,), PROJECTS: (DOOR, PROJECTS), TASKS: (DOOR, PROJECTS, TASKS)}
METHODS: dict[str, dict[str, tuple[str, ...]]] = {
    DOOR: {"providers": (), "models": (), "selection": (), "usage": (),
           "ask": ("task", "provider", "model", "context_file", "request_id", "timeout", "keep_choice",
                   "allowed_providers")},
    PROJECTS: {"conversations": (), "paid_setting_records": ()},
    TASKS: {"turn": ("task", "role", "resume_prompt", "new_prompt", "provider", "model", "alternatives",
                     "request_id", "timeout", "new_session"),
            "task_usage": ("tasks",), "unsettled": ("task",)},
}
# What a model-only turn must be (the package's CONTRACT["model_only_turns"]): no tool of the CLI's, in a folder of
# the profile's own that holds nothing of the project.
MODEL_ONLY = {"tools": "none", "workdir": "a private empty folder of the profile"}


class NotEnabled(Exception):
    """local-ai-accounts cannot be used here: not named, not found, not a supported version, or not the contract this
    code relies on."""


def parse_version(text: Any) -> tuple[int, int, int] | None:
    found = VERSION.fullmatch(str(text or "").strip())
    return (int(found[1]), int(found[2]), int(found[3])) if found else None


def version_problem(version: Any) -> str | None:
    """Why this version of the package is not used, or None when it is supported."""
    found = parse_version(version)
    low, high = (parse_version(edge) for edge in SUPPORTED)
    if found is None:
        return f"its version {version!r} is not a version number"
    if not low <= found < high:
        return f"its version {version} is not supported here (at least {SUPPORTED[0]}, below {SUPPORTED[1]})"
    return None


def installed() -> tuple[ModuleType, str] | None:
    """The distribution installed in this environment, imported, with its version; None when it is not installed.
    The imported files must be the distribution's own, so a folder of the same name on sys.path cannot stand in."""
    try:
        distribution = importlib.metadata.distribution(DISTRIBUTION)
    except importlib.metadata.PackageNotFoundError:
        return None
    module = importlib.import_module(MODULE)
    expected = Path(str(distribution.locate_file(f"{MODULE}/__init__.py"))).resolve()
    if Path(str(getattr(module, "__file__", ""))).resolve() != expected:
        raise NotEnabled(f"the imported {MODULE} ({getattr(module, '__file__', None)}) is not the installed "
                         f"distribution's ({expected})")
    return module, distribution.version


def _from_folder(folder: str) -> ModuleType:
    init = Path(folder).expanduser().resolve() / MODULE / "__init__.py"
    if not init.is_file():
        raise NotEnabled(f"{folder} holds no {MODULE}/ package")
    loaded = sys.modules.get(MODULE)
    if loaded is not None:
        if Path(str(getattr(loaded, "__file__", ""))).resolve() != init:
            raise NotEnabled(f"another {MODULE} is loaded already ({getattr(loaded, '__file__', None)})")
        return loaded
    spec = importlib.util.spec_from_file_location(MODULE, init, submodule_search_locations=[str(init.parent)])
    if spec is None or spec.loader is None:
        raise NotEnabled(f"{init} cannot be loaded")
    module = importlib.util.module_from_spec(spec)
    sys.modules[MODULE] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        del sys.modules[MODULE]
        raise
    return module


def load_api(folder: str | None, find_installed: Callable[[], tuple[ModuleType, str] | None] | None = None
             ) -> ModuleType:
    """The package's api module: from `folder` when one is named, else the installed distribution; refused unless its
    version is supported."""
    if folder:
        package, version = _from_folder(folder), None
    else:
        found = (find_installed or installed)()
        if found is None:
            raise NotEnabled(f"local-ai-accounts is not enabled: install its wheel into this environment "
                             f"(docs/local-tasks.md), or set {PACKAGE_VARIABLE} (or --package) to its folder, the one "
                             f"that holds {MODULE}/")
        package, version = found
    own = getattr(package, "__version__", None)
    if version is not None and own != version:
        raise NotEnabled(f"the installed distribution says {version}, its code says {own}")
    problem = version_problem(own)
    if problem:
        raise NotEnabled(f"local-ai-accounts is not used: {problem}")
    return importlib.import_module(f"{MODULE}.api")


def contract_problems(api: ModuleType, need: str = DOOR) -> list[str]:
    """Where the package's contract or interface differs from what `need` (DOOR, PROJECTS or TASKS, each including
    the ones before it) relies on; empty when it holds."""
    contract = getattr(api, "CONTRACT", None)
    if not isinstance(contract, Mapping):
        return ["it states no CONTRACT"]
    problems = [f"{key} is {contract.get(key)!r}, not {value!r}" for key, value in EXPECTED_CONTRACT.items()
                if contract.get(key) != value]
    shell = contract.get("providers_running_shell_commands")
    if not isinstance(shell, list) or not all(isinstance(name, str) for name in shell):
        problems.append("it does not say which tools run shell commands (providers_running_shell_commands)")
    needs = LEVELS[need]
    if PROJECTS in needs and not callable(getattr(api, "project_key", None)):
        problems.append("it has no project_key() (an older version)")
    if TASKS in needs:
        level = contract.get("api")
        if not isinstance(level, int) or isinstance(level, bool) or level < 2:
            problems.append(f"its interface level is {level!r}, and the task flow needs 2 (an older version)")
        only = contract.get("model_only_turns")
        if not isinstance(only, Mapping) or any(only.get(key) != value for key, value in MODEL_ONLY.items()):
            problems.append("it does not state model-only turns as the task flow needs them (no tool of the CLI's, "
                            "a private empty folder)")
    accounts = getattr(api, "LocalAccounts", None)
    if accounts is None:
        return [*problems, "it has no LocalAccounts"]
    for group in needs:
        for name, parameters in METHODS[group].items():
            method = getattr(accounts, name, None)
            if not callable(method):
                problems.append(f"it has no {name}()")
                continue
            missing = [p for p in parameters if p not in inspect.signature(method).parameters]
            if missing:
                problems.append(f"its {name}() has no {', '.join(missing)} (an older version)")
    return problems


def takes_effort(api: ModuleType) -> bool:
    """Whether this package takes an effort level (0.4.6, CONTRACT["effort"]): ask() and turn() with `effort`, and
    efforts() for a model's levels. An older one takes none: it is still used, and no effort is ever asked of it."""
    contract = getattr(api, "CONTRACT", None)
    accounts = getattr(api, "LocalAccounts", None)
    if not isinstance(contract, Mapping) or not isinstance(contract.get("effort"), Mapping) or accounts is None:
        return False
    try:
        return callable(getattr(accounts, "efforts", None)) and all(
            "effort" in inspect.signature(getattr(accounts, name)).parameters for name in ("ask", "turn"))
    except (AttributeError, TypeError, ValueError):
        return False


def package_version(api: ModuleType) -> str | None:
    """The version of the package `api` belongs to, when it says (a stand-in in the tests may not)."""
    package = sys.modules.get(api.__name__.rpartition(".")[0])
    return getattr(package, "__version__", None) if package is not None else None
