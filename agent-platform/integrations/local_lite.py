"""Lite tests (outside the roadmap: a proposal; docs/local-tasks.md, section 10): a project's own test command, run
from its own folder, in a Docker environment the user approved, for projects that are not tested with pytest.

- **The command** (`project set-tests --command`): an argument list, with no shell added (the user may name one),
  run from the project's test folder in the read-only, networkless sandbox, as the pytest default is.
- **The environment** (`project set-environment --image`), kept apart from the command: an image already on this
  computer, named by the user; what is approved is its image id, so a tag moved since is never used. The task flow
  never pulls or builds one; a later automatic set-up would be another kind of environment beside "image".
- **Passed means exit code 0 of a run that happened.** A command whose program is not in the environment (exit code
  126 or 127, or Docker's "executable file not found"), an environment that is not on this computer, or a sandbox
  that could not run is "not run" (TestsNotRun, EnvironmentNotReady): the task pauses with the reason, and it never
  counts as passed.

Without a command the tests are `python -m pytest`, as before; without an approved environment they run in the
default image (the pinned Python base with the project's requirements file and the test tools). This module is the
plain part (no LangGraph, so `project` commands stay light); the workspace that runs the command is
local_runner.LiteWorkspace.
"""

from __future__ import annotations

import re
import shlex
from collections.abc import Callable, Mapping
from typing import Any

from integrations.local_projects import now

IMAGE_ID = re.compile(r"sha256:[0-9a-f]{64}")
NOT_FOUND = ("executable file not found", "no such file or directory", "not found in $path")
NOT_RUN_CODES = (126, 127)                # a shell's "not executable" and "not found"


class EnvironmentNotReady(Exception):
    """The approved environment cannot be used now (not on this computer, Docker not reachable): nothing ran."""


def parse_command(text: str) -> list[str]:
    """A command line as the argument list it names (POSIX quoting: "a b" or 'a b' is one argument)."""
    try:
        return shlex.split(text, posix=True)
    except ValueError as exc:
        raise ValueError(f"the test command cannot be read ({exc})") from None


def command_text(command: list[str]) -> str:
    return shlex.join(command)


def approve_image(reference: str, docker: Callable[[list[str]], Any]) -> dict[str, Any]:
    """The environment record for an image on this computer that the user names: its reference as given and the image
    id it has now, which is what is approved. EnvironmentNotReady when it is not here (nothing is pulled)."""
    reference = reference.strip()
    if not reference or len(reference) > 300 or any(ord(c) < 32 for c in reference):
        raise EnvironmentNotReady("name the image by its reference (name:tag, name@sha256:…) or its image id")
    found = _inspect(reference, docker)
    if found is None:
        raise EnvironmentNotReady(f"{reference} is not on this computer: the task flow pulls and builds nothing; "
                                  f"pull, build or load it yourself, then approve it")
    return {"kind": "image", "image": reference, "id": found, "approved": now()}


def ready_image(environment: Mapping[str, Any], docker: Callable[[list[str]], Any]) -> str:
    """The approved image's id when that very image is on this computer now; EnvironmentNotReady otherwise."""
    if environment.get("kind") != "image" or not IMAGE_ID.fullmatch(str(environment.get("id"))):
        raise EnvironmentNotReady(f"the approved environment is not one this version uses ({environment.get('kind')!r})")
    found = _inspect(environment["id"], docker)
    if found != environment["id"]:
        raise EnvironmentNotReady(f"the approved environment {environment.get('image')} (image "
                                  f"{environment['id'][7:19]}) is not on this computer now: the task flow pulls and "
                                  f"builds nothing; bring that image back (docker pull, build or load) or approve "
                                  f"another with `project set-environment`, then `task continue`")
    return environment["id"]


def _inspect(reference: str, docker: Callable[[list[str]], Any]) -> str | None:
    try:
        done = docker(["image", "inspect", "--format", "{{.Id}}", reference])
    except Exception as exc:  # noqa: BLE001 - Docker not installed or not answering: said, never a pass
        raise EnvironmentNotReady(f"Docker could not be asked about the environment ({exc}); start Docker Desktop, "
                                  f"then try again") from None
    image = done.stdout.strip() if done.returncode == 0 else ""
    return image if IMAGE_ID.fullmatch(image) else None


def environment_text(environment: Mapping[str, Any] | None) -> str:
    if not environment:
        return ("the default (the pinned Python base with the project's requirements file and the test tools, "
                "built once per requirements file)")
    return (f"the approved image {environment.get('image')} (id {str(environment.get('id'))[7:19]}), approved "
            f"{environment.get('approved')}; the task flow never pulls or builds it")


def not_run_reason(message: str, program: str) -> str:
    lowered = message.lower()
    if any(sign in lowered for sign in NOT_FOUND):
        return f"the test command's program {program!r} is not in the test environment ({message.strip()[-200:]})"
    return f"the sandbox could not run the tests ({message.strip()[-300:]})"
