"""`ap`: the short command for the task flow's chat (outside the roadmap: a proposal; docs/local-tasks.md, section 12).

    ap chat                              the chat on the project whose folder you are in (its git top folder)
    ap chat --dir "C:\\work\\my project"   the chat on that folder
    ap setup [--name ap]                 once, with the release's own Python: `ap` in every new terminal
    ap setup --remove                    takes back what setup added

`ap setup` is run once from the release's agent-platform folder (`.venv\\Scripts\\python.exe integrations\\ap.py
setup`). It refuses a Python that is not the release's ready one (`local_tasks.py check`), and refuses to stand beside
another `ap` (a program on the PATH, or a PowerShell alias or function, which would run instead): nothing is replaced.
It writes a launcher into agent-platform's data folder (`bin\\ap.exe`: pip's own launcher, as pip makes every console
script, which runs this Python on this file, so no environment is activated; `bin\\ap.cmd` where pip's launcher is
not there) and adds that one folder to the user's PATH (HKCU\\Environment: the value's type and every other entry
kept; terminals opened from then on see it). `ap setup --remove` deletes its own launchers and takes the entry out
again. The old way, `.venv\\Scripts\\python.exe integrations\\local_chat.py --dir ...`, stays as it was.
"""

from __future__ import annotations

import argparse
import importlib.util
import io
import os
import platform
import re
import secrets
import shutil
import subprocess
import sys
import zipfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import ModuleType
from typing import Any, TextIO

if __package__ in (None, ""):          # run as a script (integrations\ap.py), or by its launcher: agent-platform/ on the
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))      # path

from integrations import local_chat, local_tasks  # noqa: E402
from integrations.local_projects import ProjectError, data_home  # noqa: E402

MARK = "agent-platform-local launcher"     # in every launcher setup writes: only those are replaced or removed
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,31}")
PIP_LAUNCHERS = {"amd64": "t64.exe", "x86_64": "t64.exe", "arm64": "t64-arm.exe", "aarch64": "t64-arm.exe",
                 "x86": "t32.exe", "i386": "t32.exe", "i686": "t32.exe"}
RUNS = (".exe", ".cmd", ".bat", ".com", ".ps1", ".py", ".pyw")      # what Windows or PowerShell runs by a bare name
SHADOWS = ("Alias", "Function", "Filter", "Cmdlet", "ExternalScript")  # PowerShell would run these before a program
USAGE_TEXT = """ap chat [--dir FOLDER]    the chat on the project you are in (its git top folder), or on FOLDER
ap setup [--name NAME]    once: `ap` in every new terminal (a launcher, and its folder on your user PATH)
ap setup --remove         takes back what setup added"""


# --- the user's PATH, as Windows keeps it -------------------------------------------------------------------------------
class UserPath:
    """The user's own PATH (HKCU\\Environment, or another key for a test): read and written with its value type kept.
    The system's PATH and other users' are never touched."""

    def __init__(self, key: str = "Environment") -> None:
        self.key = key

    def read(self) -> tuple[str, int]:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, self.key) as handle:
                value, kind = winreg.QueryValueEx(handle, "Path")
        except FileNotFoundError:
            return "", winreg.REG_EXPAND_SZ
        return str(value), kind

    def write(self, value: str, kind: int) -> None:
        import winreg
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, self.key, 0, winreg.KEY_SET_VALUE) as handle:
            winreg.SetValueEx(handle, "Path", 0, kind, value)

    def announce(self) -> None:
        """Tells Windows the environment changed, so the terminals opened from now on read the new PATH."""
        import ctypes
        result = ctypes.c_ulong()
        ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "Environment", 0x0002, 5000, ctypes.byref(result))


def same_folder(entry: str, folder: Path) -> bool:
    expanded = os.path.expandvars(entry.strip().strip('"'))
    return bool(expanded) and (os.path.normcase(os.path.normpath(expanded))
                               == os.path.normcase(os.path.normpath(str(folder))))


def add_to_path(user: Any, folder: Path) -> bool:
    """`folder` at the end of the user's PATH, once (True when it was added); nothing else in it changes. A value that
    ends with ';' keeps its ending after the new entry, so that taking the entry out gives the value back exactly."""
    value, kind = user.read()
    if any(same_folder(entry, folder) for entry in value.split(";")):
        return False
    user.write(f"{value}{folder};" if value.endswith(";") else f"{value};{folder}" if value else str(folder), kind)
    return True


def remove_from_path(user: Any, folder: Path) -> bool:
    """`folder` out of the user's PATH (True when it was there); every other entry as it was."""
    value, kind = user.read()
    entries = value.split(";")
    kept = [entry for entry in entries if not same_folder(entry, folder)]
    if len(kept) == len(entries):
        return False
    user.write(";".join(kept), kind)
    return True


# --- the launchers ------------------------------------------------------------------------------------------------------
def pip_launcher() -> bytes | None:
    """pip's own launcher for this machine (the one pip puts in front of every console script it installs), read from
    pip's files without importing pip; None where it is not."""
    name = PIP_LAUNCHERS.get(platform.machine().lower())
    spec = importlib.util.find_spec("pip")
    if name is None or spec is None or spec.origin is None:
        return None
    path = Path(spec.origin).parent / "_vendor" / "distlib" / name
    return path.read_bytes() if path.is_file() else None


def exe_launcher(stub: bytes, python: Path, script: Path) -> bytes:
    """A launcher made as pip makes one: its launcher, a '#!' line naming the interpreter (quoted: a path may hold
    spaces), and a zip whose __main__.py runs `script` with the arguments it was given. Ctrl+C reaches the chat alone:
    no batch file asks "Terminate batch job?" afterwards."""
    entry = (f"# {MARK}: runs {script.name} with the Python that wrote it (`ap setup --remove` deletes it)\n"
             f"import runpy, sys\nSCRIPT = {str(script)!r}\nsys.argv[0] = SCRIPT\n"
             f"runpy.run_path(SCRIPT, run_name='__main__')\n")
    bundle = io.BytesIO()
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.writestr("__main__.py", entry)
    return stub + f'#!"{python}"\n'.encode("utf-8") + bundle.getvalue()


def cmd_launcher(python: Path, script: Path) -> bytes:
    """A batch file for where pip's launcher is not there; in the console's code page, as cmd reads it."""
    import locale
    text = (f"@rem {MARK} (ap setup wrote it; ap setup --remove deletes it)\r\n"
            f'@"{python}" "{script}" %*\r\n')
    return text.encode(oem_encoding() or locale.getpreferredencoding(False))


def oem_encoding() -> str | None:
    try:
        import ctypes
        return f"cp{ctypes.windll.kernel32.GetOEMCP()}"
    except (ImportError, AttributeError, OSError):
        return None


def is_ours(path: Path) -> bool:
    try:
        return MARK.encode("ascii") in path.read_bytes()
    except OSError:
        return False


class SetupError(Exception):
    """A launcher could be neither deleted nor set aside: nothing more was changed."""


def take_away(path: Path) -> str | None:
    """Deletes one of setup's launchers. One that is running (`ap setup` typed as `ap`: Windows does not delete a
    running program's file) is renamed aside instead, for a later setup to delete; its new name, or None. A file that
    something holds open (a program reading it this very moment) cannot be renamed either: SetupError."""
    try:
        path.unlink()
        return None
    except PermissionError:
        pass
    aside = path.with_name(f"{path.name}.{secrets.token_hex(4)}.old")
    try:
        path.rename(aside)
    except OSError as exc:
        raise SetupError(f"{path} is in use and could not be set aside ({exc.strerror or exc}): close what runs it, "
                         f"then run setup again; nothing was changed") from None
    return aside.name


def clear_aside(folder: Path) -> None:
    """Launchers set aside by an earlier setup, deleted once nothing runs them."""
    for path in folder.glob("*.old") if folder.is_dir() else []:
        if is_ours(path):
            try:
                path.unlink()
            except OSError:
                pass                                     # still running: the next setup deletes it


def launchers(folder: Path) -> list[Path]:
    """Setup's launchers in `folder` (not the ones set aside)."""
    return [path for path in folder.iterdir()
            if path.suffix.lower() in (".exe", ".cmd") and is_ours(path)] if folder.is_dir() else []


# --- what else answers to the name ---------------------------------------------------------------------------------------
def others_on_path(name: str, folders: Sequence[str], extensions: Sequence[str], mine: Path) -> list[str]:
    """Programs named `name` in these folders, by every extension Windows or PowerShell runs, but setup's own."""
    found: list[str] = []
    for folder in dict.fromkeys(f.strip().strip('"') for f in folders if f.strip()):
        for extension in dict.fromkeys(e.lower() for e in extensions):
            candidate = Path(os.path.expandvars(folder)) / f"{name}{extension}"
            if candidate.is_file() and not (same_folder(folder, mine) and is_ours(candidate)):
                found.append(str(candidate))
    return found


def powershell_names(name: str) -> list[str] | None:
    """What Windows PowerShell, with the user's profile, knows by `name` (its command types: Alias, Function,
    Application, ...), or None when it could not be asked. `name` is checked by NAME first."""
    exe = shutil.which("powershell.exe") or shutil.which("powershell")
    if not exe or not NAME.fullmatch(name):
        return None
    script = f"Get-Command -Name '{name}' -All -ErrorAction SilentlyContinue | ForEach-Object {{ $_.CommandType.ToString() }}"
    try:
        done = subprocess.run([exe, "-NoLogo", "-NonInteractive", "-Command", script], capture_output=True, text=True,
                              timeout=60, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return [line.strip() for line in done.stdout.splitlines() if line.strip()]


USER_PATH: Any = None                   # the tests' stand-in for the user's PATH (None: the registry's)
SHELL_NAMES: Any = powershell_names     # the tests replace PowerShell with a stand-in


# --- the commands ---------------------------------------------------------------------------------------------------------
def top_folder(cwd: Path) -> Path | None:
    done = subprocess.run(["git", "-C", str(cwd), "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                          check=False)
    return Path(done.stdout.strip()).resolve() if done.returncode == 0 and done.stdout.strip() else None


def chat(argv: list[str], env: Mapping[str, str], api: ModuleType | None, stdin: TextIO, out: TextIO, err: TextIO,
         cwd: Path) -> int:
    if not any(arg == "--dir" or arg.startswith("--dir=") for arg in argv) and not {"-h", "--help"} & set(argv):
        top = top_folder(cwd)
        if top is None:
            print(f"{cwd} is not inside a git repository: run `ap chat` in your project's folder, or name it: "
                  f'ap chat --dir "<the project\'s folder>"', file=err)
            return local_tasks.USAGE
        argv = ["--dir", str(top), *argv]
    return local_chat.main(argv, environ=env, api=api, stdin=stdin, out=out, err=err)


def setup(args: argparse.Namespace, env: Mapping[str, str], api: ModuleType | None, out: TextIO, err: TextIO) -> int:
    def say(*lines: str) -> None:
        for line in lines:
            print(line, file=out)

    if os.name != "nt":
        print("ap setup is for Windows; elsewhere run `python integrations/ap.py chat` or make an alias for it",
              file=err)
        return local_tasks.REFUSED
    name = args.name
    if not NAME.fullmatch(name):
        print(f"refused: {name!r} is not a command name (a letter, then letters, digits, - or _)", file=err)
        return local_tasks.USAGE
    try:
        folder = data_home(env) / "bin"
    except ProjectError as exc:
        print(f"refused: {exc}", file=err)
        return local_tasks.REFUSED
    user = USER_PATH or UserPath()
    try:
        return remove(name, folder, user, say) if args.remove else install(name, folder, user, env, api, say)
    except SetupError as exc:
        print(f"refused: {exc}", file=err)
        return local_tasks.REFUSED


def install(name: str, folder: Path, user: Any, env: Mapping[str, str], api: ModuleType | None, say: Any) -> int:
    check = io.StringIO()
    if local_tasks.main(["check"], environ=env, api=api, out=check, err=check) != local_tasks.OK:
        say(*check.getvalue().rstrip("\n").splitlines(),
            f"not set up: `{name}` would start this Python, which is not ready for the chat; run setup with the "
            f"release's own Python once `check` says ready (.venv\\Scripts\\python.exe integrations\\ap.py setup)")
        return local_tasks.NOT_ENABLED
    value, _ = user.read()
    folders = [*env.get("PATH", "").split(os.pathsep), *value.split(";")]
    extensions = [*RUNS, *env.get("PATHEXT", "").split(";")]
    found = others_on_path(name, folders, [e for e in extensions if e], folder)
    kinds = SHELL_NAMES(name)
    shadows = sorted({kind for kind in kinds or [] if kind in SHADOWS})
    if found or shadows:
        say(f"not set up: another `{name}` exists, and setup never replaces one; nothing was changed:",
            *(f"  {path}" for path in found), *(f"  PowerShell has a {kind} named {name}, which would run instead"
                                               for kind in shadows),
            f"  choose another name: .venv\\Scripts\\python.exe integrations\\ap.py setup --name <name>")
        return local_tasks.REFUSED
    script, python = Path(__file__).resolve(), Path(sys.executable)
    stub = pip_launcher()
    folder.mkdir(parents=True, exist_ok=True)
    clear_aside(folder)
    for path in (folder / f"{name}.exe", folder / f"{name}.cmd"):
        if path.exists() and is_ours(path):
            take_away(path)                              # ours, from an earlier setup: made again below
    if stub is not None:
        launcher, how = folder / f"{name}.exe", "pip's launcher"
        launcher.write_bytes(exe_launcher(stub, python, script))
    else:
        launcher, how = folder / f"{name}.cmd", "a batch file (pip's launcher is not in this Python)"
        launcher.write_bytes(cmd_launcher(python, script))
    added = add_to_path(user, folder)
    if added:
        user.announce()
    say("ready: this Python has what the chat needs",
        f"launcher: {launcher} ({how}: it runs {python} on {script})",
        f"your PATH: {'added' if added else 'already holds'} {folder} (only that entry"
        + ("; terminals opened from now on see it)" if added else ")"),
        *([] if kinds is not None else [f"note: PowerShell could not be asked whether it knows `{name}` already"]),
        f'open a new terminal window, then: {name} chat (in a project\'s folder), or {name} chat --dir '
        f'"C:\\work\\my project"',
        "  VS Code's own terminals keep the PATH VS Code started with: close VS Code and open it again first (or, in "
        "a terminal already open: $env:Path = [Environment]::GetEnvironmentVariable(\"Path\", \"Machine\") + \";\" + "
        "[Environment]::GetEnvironmentVariable(\"Path\", \"User\"))",
        f"to take it back: {name} setup --remove")
    return local_tasks.OK


def remove(name: str, folder: Path, user: Any, say: Any) -> int:
    clear_aside(folder)
    removed, aside = [], []
    for path in (folder / f"{name}.exe", folder / f"{name}.cmd"):
        if path.exists() and is_ours(path):
            removed.append(str(path))
            renamed = take_away(path)
            if renamed:
                aside.append(renamed)
    left = launchers(folder)
    taken = not left and remove_from_path(user, folder)
    if taken:
        user.announce()
    if folder.is_dir() and not any(folder.iterdir()):
        folder.rmdir()
    say(*(f"removed: {path}" for path in removed) or [f"no launcher named {name} of setup's in {folder}"],
        *(f"  it was running, so it was set aside as {aside_name}: delete {folder} once no {name} runs"
          for aside_name in aside),
        f"your PATH: {folder} " + ("taken out" if taken else
                                   "kept: other launchers of setup's are there" if left else "was not in it"))
    return local_tasks.OK


def setup_parser() -> argparse.ArgumentParser:
    found = argparse.ArgumentParser(prog="ap setup", description="once: `ap` in every new terminal")
    found.add_argument("--name", default="ap", help="the command's name (default ap)")
    found.add_argument("--remove", action="store_true", help="take back what setup added")
    return found


def main(argv: Sequence[str] | None = None, environ: Mapping[str, str] | None = None, api: ModuleType | None = None,
         stdin: TextIO | None = None, out: TextIO | None = None, err: TextIO | None = None,
         cwd: Path | None = None) -> int:
    out, err, stdin = out or sys.stdout, err or sys.stderr, stdin or sys.stdin
    env = dict(os.environ if environ is None else environ)
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("help", "-h", "--help"):
        print(USAGE_TEXT, f"this ap: {sys.executable} running {Path(__file__).resolve()}", sep="\n", file=out)
        return local_tasks.OK
    if argv[0] == "chat":
        return chat(argv[1:], env, api, stdin, out, err, Path.cwd() if cwd is None else cwd)
    if argv[0] == "setup":
        return setup(setup_parser().parse_args(argv[1:]), env, api, out, err)
    print(f"unknown: {argv[0]}\n{USAGE_TEXT}", file=err)
    return local_tasks.USAGE


if __name__ == "__main__":
    sys.exit(main())
