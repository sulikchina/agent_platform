"""sandbox/executor: runs untrusted code (what the agent writes or changes) in a throwaway Docker container.

Roadmap Stage 2. Every rule comes from policy.yaml and is either enforced or the policy is refused
(PolicyError), never silently ignored. Reasons: THREAT_MODEL.md. Specification: tests/test_executor.py.

    executor = SandboxExecutor(Policy.load("sandbox/policy.yaml"), workspace=worktree)
    result = executor.run(["python", "-m", "pytest", "-q"], task_id="ha-03")

One container per run: created with the policy's flags, started attached, killed by name on timeout
(killing only the docker client leaves the container running, measured), and always removed.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import IO

import yaml

REDACTED = "[REDACTED]"
MIN_SECRET_CHARS = 8            # shorter values would redact ordinary text; real keys are far longer
DOCKER_TIMEOUT_S = 120          # create, kill, inspect, rm
PULL_TIMEOUT_S = 600
KILL_GRACE_S = 30               # for the docker client to exit once its container is killed
READ_CHUNK = 64 * 1024
LOG_FIELDS = ("time", "task_id", "correlation_id", "argv", "image", "exit_code", "timed_out", "truncated",
              "duration_s")

_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_PINNED = re.compile(r"[^@\s]+@sha256:[0-9a-f]{64}")
_IMAGE_ID = re.compile(r"sha256:[0-9a-f]{64}")     # a local image's id: content-addressed like a digest
_SIZE = re.compile(r"[1-9][0-9]*[kmg]")
_USER = re.compile(r"([0-9]+):([0-9]+)")
_LABEL = re.compile(r"[\w.-]+=[\w.-]*")

# Every key the policy must have, with its type. A missing or unknown key is refused, so a typo cannot
# switch a rule off.
_SCHEMA = {
    "version": int,
    "backend": str,
    "image": {"ref": str, "require_digest": bool},
    "workspace": {"container_path": str, "mode": str, "output_path": str},
    "filesystem": {"read_only_root": bool, "tmpfs": dict},
    "user": str,
    "network": str,
    "limits": {"timeout_s": (int, float), "cpus": (int, float), "memory": str, "pids": int,
               "output_bytes": int, "output_keep": str},
    "env": {"allow": list, "defaults": dict},
    "secrets": {"passed_to_sandbox": list, "redact_env": list},
    "security": {"cap_drop": list, "no_new_privileges": bool},
    "cleanup": {"remove": str, "label": str},
    "action_log": {"path": str, "fields": list},
}


class SandboxError(Exception):
    """The sandbox could not run a request (Docker failed, bad workspace)."""


class PolicyError(SandboxError):
    """A policy this executor cannot enforce, or a request the policy forbids."""


def _require(ok: object, message: str) -> None:
    if not ok:
        raise PolicyError(message)


def _check_shape(doc: object, schema: dict, where: str) -> None:
    _require(isinstance(doc, dict), f"{where} must be a mapping")
    missing, unknown = schema.keys() - doc.keys(), doc.keys() - schema.keys()
    _require(not missing and not unknown, f"{where}: missing {sorted(missing)}, unknown {sorted(map(str, unknown))}")
    for key, kind in schema.items():
        value, name = doc[key], f"{where}.{key}"
        if isinstance(kind, dict):
            _check_shape(value, kind, name)
        else:   # bool is an int in Python, so it only counts where a bool is expected
            _require(isinstance(value, kind) and (kind is bool or not isinstance(value, bool)),
                     f"{name} has the wrong type: {value!r}")


@dataclass(frozen=True)
class Policy:
    """policy.yaml after checking; every field is a rule the executor enforces."""

    image: str
    require_digest: bool
    container_path: str
    workspace_readonly: bool
    output_path: str                # where an output folder is mounted, if a caller gives one
    read_only_root: bool
    tmpfs: dict[str, str]
    user: str
    network: str
    timeout_s: float
    cpus: float
    memory: str
    pids: int
    output_bytes: int
    env_allow: frozenset[str]
    env_defaults: dict[str, str]
    redact_env: frozenset[str]
    cap_drop: tuple[str, ...]
    no_new_privileges: bool
    label: str
    action_log: Path                # a relative path in the file is read from the file's folder
    log_fields: tuple[str, ...]

    @classmethod
    def load(cls, path: str | Path) -> Policy:
        path = Path(path)
        try:
            doc = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as e:
            raise PolicyError(f"{path} is not valid YAML: {e}") from e
        _check_shape(doc, _SCHEMA, "policy")
        image, ws, fs, limits = doc["image"], doc["workspace"], doc["filesystem"], doc["limits"]
        env, secrets, log = doc["env"], doc["secrets"], doc["action_log"]
        user = _USER.fullmatch(doc["user"])

        _require(doc["version"] == 1, "unknown policy version")
        _require(doc["backend"] == "docker", "only the docker backend is implemented")
        _require(_PINNED.fullmatch(image["ref"]) or not image["require_digest"],
                 f"the image must be pinned by digest (name@sha256:...): {image['ref']}")
        _require(ws["container_path"].startswith("/") and ws["mode"] in ("rw", "ro"),
                 "workspace needs an absolute container_path and mode rw or ro")
        _require(ws["output_path"].startswith("/") and ws["output_path"] != ws["container_path"],
                 "workspace.output_path must be absolute and differ from container_path")
        _require(all(isinstance(p, str) and p.startswith("/") and isinstance(s, str) and _SIZE.fullmatch(s)
                     for p, s in fs["tmpfs"].items()), "filesystem.tmpfs maps absolute paths to sizes like 64m")
        _require(user and int(user[1]) != 0 and int(user[2]) != 0, 'user must be "uid:gid" and not root')
        _require(doc["network"] == "none", "only network: none is implemented (there is no egress allowlist)")
        _require(min(limits["timeout_s"], limits["cpus"], limits["pids"], limits["output_bytes"]) > 0,
                 "limits must be positive")
        _require(_SIZE.fullmatch(limits["memory"]), "limits.memory must be a size like 1g")
        _require(limits["output_keep"] == "tail", "only output_keep: tail is implemented")
        _require(all(isinstance(n, str) and _NAME.fullmatch(n) for n in [*env["allow"], *secrets["redact_env"]]),
                 "env.allow and secrets.redact_env hold variable names")
        _require(all(n in env["allow"] and isinstance(v, str) for n, v in env["defaults"].items()),
                 "env.defaults gives allowed names string values")
        _require(not set(env["allow"]) & set(secrets["redact_env"]), "a secret's name cannot be on env.allow")
        _require(secrets["passed_to_sandbox"] == [], "passing secrets into the sandbox is not implemented")
        _require(all(isinstance(c, str) for c in doc["security"]["cap_drop"]), "security.cap_drop holds names")
        _require(doc["cleanup"]["remove"] == "always", "only cleanup.remove: always is implemented")
        _require(_LABEL.fullmatch(doc["cleanup"]["label"]), "cleanup.label must be key=value")
        _require(all(f in LOG_FIELDS for f in log["fields"]), f"action_log.fields must come from {LOG_FIELDS}")

        return cls(
            image=image["ref"],
            require_digest=image["require_digest"],
            container_path=ws["container_path"],
            workspace_readonly=ws["mode"] == "ro",
            output_path=ws["output_path"],
            read_only_root=fs["read_only_root"],
            tmpfs=dict(fs["tmpfs"]),
            user=doc["user"],
            network=doc["network"],
            timeout_s=limits["timeout_s"],
            cpus=limits["cpus"],
            memory=limits["memory"],
            pids=limits["pids"],
            output_bytes=limits["output_bytes"],
            env_allow=frozenset(env["allow"]),
            env_defaults=dict(env["defaults"]),
            redact_env=frozenset(secrets["redact_env"]),
            cap_drop=tuple(doc["security"]["cap_drop"]),
            no_new_privileges=doc["security"]["no_new_privileges"],
            label=doc["cleanup"]["label"],
            action_log=(path.parent / log["path"]).resolve(),
            log_fields=tuple(log["fields"]),
        )


@dataclass(frozen=True)
class RunResult:
    exit_code: int | None       # None after a timeout
    stdout: str                 # secrets redacted; at most limits.output_bytes of UTF-8, keeping the end
    stderr: str                 # the same
    timed_out: bool
    truncated: bool             # stdout or stderr was cut
    duration_s: float


class SandboxExecutor:
    """Runs commands for one workspace (the task's worktree) under one policy.

    `image` replaces the policy's image, e.g. with a runtime image built on it for a project's tests; it must
    be pinned the same way (name@sha256:... or a local image id).

    For grading (THREAT_MODEL T13): `read_only` mounts the workspace read-only, and `output_dir`, an existing
    empty folder, is mounted writable at the policy's `output_path` for results such as a coverage report."""

    def __init__(self, policy: Policy, workspace: str | Path, action_log: str | Path | None = None,
                 image: str | None = None, read_only: bool = False, output_dir: str | Path | None = None) -> None:
        self.policy = policy
        self.image = image or policy.image
        if policy.require_digest and not (_PINNED.fullmatch(self.image) or _IMAGE_ID.fullmatch(self.image)):
            raise PolicyError(f"the image must be pinned (name@sha256:... or sha256:<id>): {self.image}")
        self.workspace = _mount_source(workspace, "workspace")
        self.read_only = read_only or policy.workspace_readonly
        self.output_dir = None if output_dir is None else _mount_source(output_dir, "output folder")
        if self.output_dir is not None and any(self.output_dir.iterdir()):
            # Anything already there could pass for a result of this run.
            raise PolicyError(f"the output folder must be empty: {self.output_dir}")
        self.output_path = policy.output_path
        self.action_log = Path(action_log) if action_log is not None else policy.action_log
        self._image_ready = False

    def run(self, argv: list[str], timeout_s: float | None = None, env: dict[str, str] | None = None,
            task_id: str | None = None, workdir: str | None = None, correlation_id: str | None = None) -> RunResult:
        """`workdir`: an existing folder of the workspace, relative to it (e.g. "api"); default its root.
        `correlation_id`: logged with the run, so it can be traced to the call that made it (Stage 3's v1)."""
        env = env or {}
        secrets = self._secret_values()
        timeout = self._check_request(argv, timeout_s, env, secrets)
        container_workdir = self._container_workdir(workdir)
        # The docker client never needs a secret, so it does not get one either.
        cli_env = {k: v for k, v in os.environ.items() if k not in self.policy.redact_env}
        self._ensure_image(cli_env)
        name = f"sbx-{uuid.uuid4().hex[:12]}"
        # Room for a whole secret ahead of the kept end, so redaction never leaves part of one behind.
        keep = self.policy.output_bytes + max((len(s.encode("utf-8")) for s in secrets), default=0)
        try:
            created = _docker(["create", "--name", name, *self._flags(env, container_workdir), self.image, *argv],
                              cli_env)
            if created.returncode != 0:
                raise SandboxError(f"docker create failed: {created.stderr.strip()[-500:]}")
            exit_code, timed_out, duration, out, err = self._start(name, timeout, keep, secrets, cli_env)
        finally:
            _remove(name, cli_env)
        stdout, cut_out = _finish(out, secrets, self.policy.output_bytes)
        stderr, cut_err = _finish(err, secrets, self.policy.output_bytes)
        result = RunResult(exit_code, stdout, stderr, timed_out, cut_out or cut_err, duration)
        self._log(result, argv, task_id, correlation_id)
        return result

    def _secret_values(self) -> list[str]:
        values = {os.environ.get(name, "") for name in self.policy.redact_env}
        return sorted((v for v in values if len(v) >= MIN_SECRET_CHARS), key=len, reverse=True)

    def _check_request(self, argv: list[str], timeout_s: float | None, env: dict[str, str],
                       secrets: list[str]) -> float:
        if not argv or not all(isinstance(a, str) for a in argv):
            raise PolicyError("argv must be a non-empty list of strings")
        if any(secret in arg for arg in argv for secret in secrets):
            raise PolicyError("the command holds a secret's value; no secret may enter the sandbox")
        for name, value in env.items():
            if name not in self.policy.env_allow:
                raise PolicyError(f"this variable may not be set in the sandbox: {name}")
            if not isinstance(value, str) or any(secret in value for secret in secrets):
                raise PolicyError(f"{name} must be a string without a secret's value")
        timeout = self.policy.timeout_s if timeout_s is None else timeout_s
        if not 0 < timeout <= self.policy.timeout_s:
            raise PolicyError(f"timeout_s must be above 0 and at most the policy's {self.policy.timeout_s}")
        return timeout

    def _container_workdir(self, workdir: str | None) -> str:
        if workdir is None:
            return self.policy.container_path
        relative = PurePosixPath(workdir)
        inside = (self.workspace / workdir).resolve()
        within = inside == self.workspace or self.workspace in inside.parents
        if relative.is_absolute() or ".." in relative.parts or not within or not inside.is_dir():
            raise PolicyError(f"workdir must be an existing folder inside the workspace: {workdir}")
        return f"{self.policy.container_path}/{inside.relative_to(self.workspace).as_posix()}"

    def _flags(self, env: dict[str, str], workdir: str) -> list[str]:
        p = self.policy
        mount = f"type=bind,source={self.workspace},target={p.container_path}"
        flags = [
            "--label", p.label,
            "--pull", "never",              # the image is checked or pulled beforehand, by digest
            "--log-driver", "none",         # the daemon keeps no copy of the output (it would grow unbounded)
            "--network", p.network,
            "--user", p.user,
            "--cpus", str(p.cpus),
            "--memory", p.memory,
            "--memory-swap", p.memory,      # equal to --memory: no swap on top
            "--pids-limit", str(p.pids),
            "--mount", mount + (",readonly" if self.read_only else ""),
            "--workdir", workdir,
        ]
        if self.output_dir is not None:
            flags += ["--mount", f"type=bind,source={self.output_dir},target={p.output_path}"]
        if p.read_only_root:
            flags.append("--read-only")
        for path, size in p.tmpfs.items():
            flags += ["--tmpfs", f"{path}:rw,size={size}"]
        for capability in p.cap_drop:
            flags += ["--cap-drop", capability]
        if p.no_new_privileges:
            flags += ["--security-opt", "no-new-privileges"]
        for name, value in {**p.env_defaults, **env}.items():
            flags += ["--env", f"{name}={value}"]     # always with a value: a bare NAME copies the host's
        return flags

    def _ensure_image(self, cli_env: dict[str, str]) -> None:
        if self._image_ready:
            return
        if _docker(["image", "inspect", "--format", "{{.Id}}", self.image], cli_env).returncode != 0:
            # Pinned by digest, so pulling cannot change what runs. The pull uses the Docker daemon's
            # network, never the sandbox's.
            pulled = _docker(["pull", "--quiet", self.image], cli_env, timeout=PULL_TIMEOUT_S)
            if pulled.returncode != 0:
                raise SandboxError(f"could not pull {self.image}: {pulled.stderr.strip()[-500:]}")
        self._image_ready = True

    def _start(self, name: str, timeout: float, keep: int, secrets: list[str],
               cli_env: dict[str, str]) -> tuple[int | None, bool, float, _Tail, _Tail]:
        started = time.monotonic()
        client = subprocess.Popen(["docker", "start", "--attach", name], stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, env=cli_env)
        out, err = _Tail(client.stdout, keep), _Tail(client.stderr, keep)
        timed_out = False
        try:
            client.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            _docker(["kill", name], cli_env)    # stops every process in the container
            try:
                client.wait(timeout=KILL_GRACE_S)
            except subprocess.TimeoutExpired:
                client.kill()
                client.wait()
        duration = round(time.monotonic() - started, 3)
        out.join()
        err.join()
        exit_code = None if timed_out else _exit_code(name, err, secrets, cli_env)
        return exit_code, timed_out, duration, out, err

    def _log(self, result: RunResult, argv: list[str], task_id: str | None, correlation_id: str | None) -> None:
        values = {
            "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "task_id": task_id,
            "correlation_id": correlation_id,
            "argv": argv,                   # a secret here was refused before the run
            "image": self.image,
            "exit_code": result.exit_code,
            "timed_out": result.timed_out,
            "truncated": result.truncated,
            "duration_s": result.duration_s,
        }
        self.action_log.parent.mkdir(parents=True, exist_ok=True)
        with self.action_log.open("a", encoding="utf-8") as f:
            f.write(json.dumps({k: values[k] for k in self.policy.log_fields}, ensure_ascii=False) + "\n")


class _Tail(threading.Thread):
    """Reads a stream to its end, keeping only the last `keep` bytes, so a flood cannot fill the host's memory."""

    def __init__(self, stream: IO[bytes], keep: int) -> None:
        super().__init__(daemon=True)
        self.stream, self.keep = stream, keep
        self.data, self.total = bytearray(), 0
        self.start()

    def run(self) -> None:
        for chunk in iter(lambda: self.stream.read(READ_CHUNK), b""):
            self.total += len(chunk)
            self.data += chunk
            if len(self.data) > 2 * self.keep:
                del self.data[:-self.keep]
        del self.data[:-self.keep]
        self.stream.close()


def _docker(args: list[str], env: dict[str, str], timeout: float = DOCKER_TIMEOUT_S) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["docker", *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                              env=env, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise SandboxError(f"docker {args[0]} failed: {e}") from e


def _exit_code(name: str, err: _Tail, secrets: list[str], cli_env: dict[str, str]) -> int:
    # Docker's own record, not the client's: a client that ended early must not pass for a finished run.
    state = _docker(["inspect", "--format", "{{.State.Status}} {{.State.ExitCode}}", name], cli_env)
    status, _, code = state.stdout.strip().partition(" ")
    if state.returncode != 0 or status != "exited":
        detail = _redact(_decode(bytes(err.data[-500:]), cut=True), secrets)
        raise SandboxError(f"the container did not run to its end ({status or state.stderr.strip()}): {detail}")
    return int(code)


def _mount_source(path: str | Path, what: str) -> Path:
    source = Path(path).resolve()
    if not source.is_dir():
        raise SandboxError(f"the {what} is not a directory: {source}")
    if "," in str(source):          # would end the --mount option early
        raise SandboxError(f"the {what} path must not contain a comma: {source}")
    return source


def _remove(name: str, cli_env: dict[str, str]) -> None:
    removed = _docker(["rm", "--force", name], cli_env)
    if removed.returncode != 0 and "no such container" not in removed.stderr.lower():
        raise SandboxError(f"could not remove container {name}: {removed.stderr.strip()}")


def _decode(data: bytes, cut: bool) -> str:
    if cut:   # the cut may have split a character: start at the next whole one
        data = data[next((i for i, b in enumerate(data[:4]) if b & 0xC0 != 0x80), 0):]
    return data.decode("utf-8", errors="replace")


def _redact(text: str, secrets: list[str]) -> str:
    for secret in secrets:
        text = text.replace(secret, REDACTED)
    return text


def _finish(tail: _Tail, secrets: list[str], cap: int) -> tuple[str, bool]:
    """The stream as returned: decoded, secrets redacted, then cut to `cap` bytes keeping the end."""
    lost = tail.total > len(tail.data)
    text = _redact(_decode(bytes(tail.data), cut=lost), secrets)
    encoded = text.encode("utf-8")
    if len(encoded) <= cap:
        return text, lost
    return _decode(encoded[-cap:], cut=True), True
