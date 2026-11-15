"""The runtime image for a project's tests: the policy's pinned base, the project's locked dependencies and
pinned test tools (runtime_image/). Built once, with network and outside any sandbox run; runs then use it
by its immutable id, through SandboxExecutor(image=...).

    image = ensure_image(policy, repo, commit)      # "sha256:..."; builds only when an input changed
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import tempfile
from pathlib import Path

from sandbox.executor import _IMAGE_ID, Policy, SandboxError, _docker

FILES = Path(__file__).resolve().parent / "runtime_image"
LABEL = "agent-platform.sandbox.runtime=1"
BUILD_TIMEOUT_S = 1800


def image_tag(base: str, dockerfile: bytes, lock: bytes, tools: bytes) -> str:
    """A tag named after every input, so a changed input builds a new image instead of reusing a stale one."""
    digest = hashlib.sha256(b"\0".join([base.encode("utf-8"), dockerfile, lock, tools])).hexdigest()[:16]
    return f"agent-platform-sandbox-runtime:{digest}"


def ensure_image(policy: Policy, repo: Path, commit: str, lock_path: str = "api/requirements.lock") -> str:
    """The image for `repo`'s lock at `commit`, built if it does not exist yet; returned by its id."""
    shown = subprocess.run(["git", "-C", str(repo), "show", f"{commit}:{lock_path}"], capture_output=True,
                           check=False)
    if shown.returncode != 0:
        raise SandboxError(f"no {lock_path} at {commit[:10]} in {repo}")
    lock = shown.stdout
    dockerfile, tools = (FILES / "Dockerfile").read_bytes(), (FILES / "test-tools.txt").read_bytes()
    tag = image_tag(policy.image, dockerfile, lock, tools)
    cli_env = {k: v for k, v in os.environ.items() if k not in policy.redact_env}

    found = _docker(["image", "inspect", "--format", "{{.Id}}", tag], cli_env)
    if found.returncode == 0:
        return found.stdout.strip()
    with tempfile.TemporaryDirectory() as context:
        for name, data in (("Dockerfile", dockerfile), ("requirements.lock", lock), ("test-tools.txt", tools)):
            (Path(context) / name).write_bytes(data)
        built = _docker(["build", "--quiet", "--build-arg", f"BASE={policy.image}", "--label", LABEL,
                         "--tag", tag, context], cli_env, timeout=BUILD_TIMEOUT_S)
    image = built.stdout.strip()
    if built.returncode != 0 or not _IMAGE_ID.fullmatch(image):
        raise SandboxError(f"building {tag} failed: {built.stderr.strip()[-1000:]}")
    return image
