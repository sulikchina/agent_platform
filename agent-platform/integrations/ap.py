"""`ap`: the short command for the task flow's chat (outside the roadmap: a proposal; docs/local-tasks.md, section 12).

    ap chat                              the chat of the folder the terminal is in (that very folder)
    ap start                             the same: start, or go on with, this folder's chat
    ap chat --dir "C:\\work\\my project"   the chat of that folder (a relative one is the terminal's folder's)
    ap setup [--name ap] [--package F]   once, with the release's own Python: `ap` in every new terminal
    ap setup --remove                    takes back what setup added
    ap help                              which launcher, Python, code and local-ai-accounts this `ap` runs

A chat belongs to one folder, by its full path (the owner's word of 2026-11-24): `D:\\proje` and `D:\\proje\\test` keep
two chats even in one git repository, and `.` is the full path. Any folder opens one, a git repository or not: a task
asks for git, the writer and the reviewer when it is asked for (local_chat.py).

`ap setup` is run once from the release's agent-platform folder (`.venv\\Scripts\\python.exe integrations\\ap.py
setup`). It refuses a Python that is not the release's ready one (`local_tasks.py check`), and refuses to stand beside
another `ap` (a program on the PATH, or a PowerShell alias or function, which would run instead): nothing is replaced.
It writes a launcher into agent-platform's data folder (`bin\\ap.exe`: pip's own launcher, as pip makes every console
script, which runs this Python on this file, so no environment is activated; `bin\\ap.cmd` where pip's launcher is
not there) and adds that one folder to the user's PATH (HKCU\\Environment: the value's type and every other entry
kept; terminals opened from then on see it). With `--package <folder>` (or LAI_PACKAGE set while it runs) the launcher
also names that local-ai-accounts folder for its own run, so no terminal needs LAI_PACKAGE; one set in a terminal still
wins. `ap setup --remove` deletes its own launchers and takes the entry out again. The old way,
`.venv\\Scripts\\python.exe integrations\\local_chat.py --dir ...`, stays as it was.
"""

from __future__ import annotations

import argparse
import importlib.util
import io
import json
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
from integrations.lai_package import MODULE, PACKAGE_VARIABLE, NotEnabled, load_api, package_version  # noqa: E402
from integrations.local_projects import ProjectError, data_home  # noqa: E402

MARK = "agent-platform-local launcher"     # in every launcher setup writes: only those are replaced or removed
# What a launcher tells the run it starts: its own path, and the package folder when it named one (LAI_PACKAGE).
LAUNCHER_VARIABLE, LAUNCHER_PACKAGE = "AP_LAUNCHER", "AP_LAUNCHER_PACKAGE"
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,31}")
PIP_LAUNCHERS = {"amd64": "t64.exe", "x86_64": "t64.exe", "arm64": "t64-arm.exe", "aarch64": "t64-arm.exe",
                 "x86": "t32.exe", "i386": "t32.exe", "i686": "t32.exe"}
RUNS = (".exe", ".cmd", ".bat", ".com", ".ps1", ".py", ".pyw")      # what Windows or PowerShell runs by a bare name
SHADOWS = ("Alias", "Function", "Filter", "Cmdlet", "ExternalScript")  # PowerShell would run these before a program
USAGE_TEXT = """ap chat [--dir FOLDER]    the chat of the folder you are in (that very folder), or of FOLDER
ap start [--dir FOLDER]   the same: start, or go on with, the folder's own chat
ap setup [--name NAME] [--package FOLDER]
                          once: `ap` in every new terminal (a launcher, and its folder on your user PATH), with
                          that local-ai-accounts folder (default: LAI_PACKAGE, if set)
ap setup --remove         takes back what setup added
ap help                   this text, and which launcher, Python, code and local-ai-accounts this `ap` runs"""
# What `ap` says in the user's language (the owner's request of 2026-11-27): the one chosen at install (`ap setup
# --language`) or in the chat (`/language`), kept in agent-platform's data folder (settings.json); English when none.
# Commands, options, paths and versions stay as they are.
LANGUAGES = ("en", "tr", "ru")
TEXT: dict[str, dict[str, str]] = {
    "usage": {"en": USAGE_TEXT,
              "tr": """ap chat [--dir KLASÖR]    bulunduğunuz klasörün (tam o klasörün) ya da KLASÖR'ün sohbeti
ap start [--dir KLASÖR]   aynısı: klasörün kendi sohbetini başlatır ya da sürdürür
ap setup [--name AD] [--package KLASÖR] [--language en|tr|ru]
                          bir kez: her yeni terminalde `ap` (bir başlatıcı ve klasörü kullanıcı PATH'inizde),
                          o local-ai-accounts klasörüyle (varsayılan: tanımlıysa LAI_PACKAGE) ve o dille
ap setup --remove         setup'ın eklediklerini geri alır
ap help                   bu metin; bu `ap`'nin hangi başlatıcıyı, Python'u, kodu ve
                          local-ai-accounts'u çalıştırdığı""",
              "ru": """ap chat [--dir ПАПКА]     чат папки, в которой вы находитесь (именно этой папки), или ПАПКИ
ap start [--dir ПАПКА]    то же: начать или продолжить собственный чат папки
ap setup [--name ИМЯ] [--package ПАПКА] [--language en|tr|ru]
                          один раз: `ap` в каждом новом терминале (запускатель и его папка в PATH пользователя),
                          с этой папкой local-ai-accounts (по умолчанию LAI_PACKAGE, если задан) и этим языком
ap setup --remove         отменяет то, что добавил setup
ap help                   этот текст и какой запускатель, Python, код и local-ai-accounts запускает этот `ap`"""},
    "launcher_line": {"en": "this ap's launcher: {launcher}", "tr": "bu ap'nin başlatıcısı: {launcher}",
                      "ru": "запускатель этого ap: {launcher}"},
    "code_line": {"en": "this ap: {python} running {script}", "tr": "bu ap: {python}, {script} dosyasını çalıştırıyor",
                  "ru": "этот ap: {python} запускает {script}"},
    "release_line": {"en": "agent-platform-local {release} (installed release: {manifest})",
                     "tr": "agent-platform-local {release} (kurulu sürüm: {manifest})",
                     "ru": "agent-platform-local {release} (установленный выпуск: {manifest})"},
    "pkg_not_enabled": {"en": "local-ai-accounts: not enabled: {why}", "tr": "local-ai-accounts: etkin değil: {why}",
                        "ru": "local-ai-accounts: не подключён: {why}"},
    "pkg_broken": {"en": "local-ai-accounts: not enabled: it could not be loaded ({why})",
                   "tr": "local-ai-accounts: etkin değil: yüklenemedi ({why})",
                   "ru": "local-ai-accounts: не подключён: не удалось загрузить ({why})"},
    "pkg_folder": {"en": "local-ai-accounts {version} from {folder} ({why})",
                   "tr": "local-ai-accounts {version}, {folder} klasöründen ({why})",
                   "ru": "local-ai-accounts {version} из {folder} ({why})"},
    "pkg_named": {"en": "named by the launcher {launcher}", "tr": "başlatıcı {launcher} adını verdi",
                  "ru": "указан запускателем {launcher}"},
    "pkg_installed": {"en": "local-ai-accounts {version} installed in this Python ({file})",
                      "tr": "local-ai-accounts {version}, bu Python'a kurulu ({file})",
                      "ru": "local-ai-accounts {version}, установлен в этот Python ({file})"},
    "not_windows": {"en": "ap setup is for Windows; elsewhere run `python integrations/ap.py chat` or make an alias "
                          "for it",
                    "tr": "ap setup Windows içindir; başka sistemlerde `python integrations/ap.py chat` çalıştırın ya "
                          "da onun için bir alias tanımlayın",
                    "ru": "ap setup — для Windows; в других системах запускайте `python integrations/ap.py chat` или "
                          "сделайте для этого alias"},
    "bad_name": {"en": "refused: {name} is not a command name (a letter, then letters, digits, - or _)",
                 "tr": "reddedildi: {name} bir komut adı değil (bir harf, sonra harfler, rakamlar, - ya da _)",
                 "ru": "отклонено: {name} — не имя команды (буква, затем буквы, цифры, - или _)"},
    "bad_language": {"en": "refused: {value} is not one of en, tr, ru; nothing was changed",
                     "tr": "reddedildi: {value} en, tr, ru değerlerinden biri değil; hiçbir şey değiştirilmedi",
                     "ru": "отклонено: {value} — не en, tr или ru; ничего не изменено"},
    "refused": {"en": "refused: {why}", "tr": "reddedildi: {why}", "ru": "отклонено: {why}"},
    "no_package": {"en": "refused: {package} holds no {module}/ package (the folder LAI_PACKAGE names holds it); "
                         "nothing was changed",
                   "tr": "reddedildi: {package} içinde {module}/ paketi yok (LAI_PACKAGE'ın gösterdiği klasör onu "
                         "içerir); hiçbir şey değiştirilmedi",
                   "ru": "отклонено: в {package} нет пакета {module}/ (он лежит в папке, которую называет "
                         "LAI_PACKAGE); ничего не изменено"},
    "not_ready": {"en": "not set up: `{name}` would start this Python, which is not ready for the chat; run setup with "
                        "the release's own Python once `check` says ready (.venv\\Scripts\\python.exe "
                        "integrations\\ap.py setup)",
                  "tr": "kurulmadı: `{name}` bu Python'u başlatırdı, ama bu Python sohbet için hazır değil; `check` "
                        "ready diyene kadar kurulumu tamamlayın, sonra setup'ı sürümün kendi Python'uyla çalıştırın "
                        "(.venv\\Scripts\\python.exe integrations\\ap.py setup)",
                  "ru": "не установлено: `{name}` запускал бы этот Python, который не готов для чата; запустите setup "
                        "Python'ом самого выпуска, когда `check` скажет ready (.venv\\Scripts\\python.exe "
                        "integrations\\ap.py setup)"},
    "another": {"en": "not set up: another `{name}` exists, and setup never replaces one; nothing was changed:",
                "tr": "kurulmadı: başka bir `{name}` var ve setup hiçbir zaman onun yerine geçmez; hiçbir şey "
                      "değiştirilmedi:",
                "ru": "не установлено: уже есть другой `{name}`, и setup никогда его не заменяет; ничего не изменено:"},
    "shadow": {"en": "  PowerShell has a {kind} named {name}, which would run instead",
               "tr": "  PowerShell'de {name} adında bir {kind} var; onun yerine o çalışırdı",
               "ru": "  в PowerShell есть {kind} с именем {name}, который запустился бы вместо него"},
    "other_name": {"en": "  choose another name: .venv\\Scripts\\python.exe integrations\\ap.py setup --name <name>",
                   "tr": "  başka bir ad seçin: .venv\\Scripts\\python.exe integrations\\ap.py setup --name <ad>",
                   "ru": "  выберите другое имя: .venv\\Scripts\\python.exe integrations\\ap.py setup --name <имя>"},
    "ready": {"en": "ready: this Python has what the chat needs",
              "tr": "hazır: bu Python sohbetin ihtiyaçlarını taşıyor",
              "ru": "готово: в этом Python есть всё, что нужно чату"},
    "launcher": {"en": "launcher: {launcher} ({how}: it runs {python} on {script}{named})",
                 "tr": "başlatıcı: {launcher} ({how}: {script} dosyasını {python} ile çalıştırır{named})",
                 "ru": "запускатель: {launcher} ({how}: запускает {script} через {python}{named})"},
    "how_exe": {"en": "pip's launcher", "tr": "pip'in başlatıcısı", "ru": "запускатель pip"},
    "how_cmd": {"en": "a batch file (pip's launcher is not in this Python)",
                "tr": "bir toplu iş dosyası (bu Python'da pip'in başlatıcısı yok)",
                "ru": "пакетный файл (в этом Python нет запускателя pip)"},
    "named_folder": {"en": " with local-ai-accounts from {package} (unless a terminal sets {variable} itself)",
                     "tr": "; local-ai-accounts {package} klasöründen (bir terminal {variable} tanımlamadıkça)",
                     "ru": "; local-ai-accounts из {package} (если терминал сам не задаёт {variable})"},
    "named_installed": {"en": " with the local-ai-accounts installed in this Python",
                        "tr": "; local-ai-accounts bu Python'a kurulu olan",
                        "ru": "; local-ai-accounts, установленный в этот Python"},
    "path_added": {"en": "your PATH: added {folder} (only that entry; terminals opened from now on see it)",
                   "tr": "PATH'iniz: {folder} eklendi (yalnız bu girdi; bundan sonra açılan terminaller onu görür)",
                   "ru": "ваш PATH: добавлена {folder} (только эта запись; её видят терминалы, открытые с этого "
                         "момента)"},
    "path_had": {"en": "your PATH: already holds {folder} (only that entry)",
                 "tr": "PATH'iniz: {folder} zaten içinde (yalnız bu girdi)",
                 "ru": "ваш PATH: уже содержит {folder} (только эта запись)"},
    "shell_unknown": {"en": "note: PowerShell could not be asked whether it knows `{name}` already",
                      "tr": "not: PowerShell'e `{name}` adını zaten bilip bilmediği sorulamadı",
                      "ru": "примечание: не удалось спросить PowerShell, знает ли он уже `{name}`"},
    "open_terminal": {"en": "open a new terminal window in any folder (Explorer: right-click, Open in Terminal), then: "
                            "{name} chat or {name} start; {name} help says what it runs",
                      "tr": "herhangi bir klasörde yeni bir terminal penceresi açın (Gezgin: sağ tık, Terminalde aç), "
                            "sonra: {name} chat ya da {name} start; {name} help neyi çalıştırdığını söyler",
                      "ru": "откройте новое окно терминала в любой папке (Проводник: правый щелчок, «Открыть в "
                            "Терминале»), затем: {name} chat или {name} start; {name} help скажет, что он запускает"},
    "vscode": {"en": "  VS Code's own terminals keep the PATH VS Code started with: close VS Code and open it again "
                     "first (or, in a terminal already open: {refresh})",
               "tr": "  VS Code'un kendi terminalleri VS Code'un açıldığı andaki PATH'i tutar: önce VS Code'u kapatıp "
                     "yeniden açın (ya da zaten açık bir terminalde: {refresh})",
               "ru": "  собственные терминалы VS Code хранят PATH, с которым VS Code запустился: сначала закройте и "
                     "снова откройте VS Code (или в уже открытом терминале: {refresh})"},
    "take_back": {"en": "to take it back: {name} setup --remove", "tr": "geri almak için: {name} setup --remove",
                  "ru": "чтобы отменить: {name} setup --remove"},
    "language_kept": {"en": "language: English (kept for ap and every chat; /language changes it)",
                      "tr": "dil: Türkçe (ap ve her sohbet için saklandı; /language değiştirir)",
                      "ru": "язык: русский (сохранён для ap и каждого чата; /language меняет его)"},
    "removed": {"en": "removed: {path}", "tr": "kaldırıldı: {path}", "ru": "удалено: {path}"},
    "no_launcher": {"en": "no launcher named {name} of setup's in {folder}",
                    "tr": "{folder} içinde setup'ın {name} adlı başlatıcısı yok",
                    "ru": "в {folder} нет запускателя setup с именем {name}"},
    "set_aside": {"en": "  it was running, so it was set aside as {aside}: delete {folder} once no {name} runs",
                  "tr": "  çalışıyordu, bu yüzden {aside} olarak kenara kondu: hiçbir {name} çalışmadığında {folder} "
                        "klasörünü silin",
                  "ru": "  он работал, поэтому отложен как {aside}: удалите {folder}, когда ни один {name} не будет "
                        "запущен"},
    "path_taken": {"en": "your PATH: {folder} taken out", "tr": "PATH'iniz: {folder} çıkarıldı",
                   "ru": "ваш PATH: {folder} удалена"},
    "path_kept": {"en": "your PATH: {folder} kept: other launchers of setup's are there",
                  "tr": "PATH'iniz: {folder} kaldı: orada setup'ın başka başlatıcıları var",
                  "ru": "ваш PATH: {folder} оставлена: там есть другие запускатели setup"},
    "path_absent": {"en": "your PATH: {folder} was not in it", "tr": "PATH'iniz: {folder} içinde değildi",
                    "ru": "ваш PATH: {folder} в нём не было"},
    "unknown": {"en": "unknown: {word}", "tr": "bilinmeyen: {word}", "ru": "неизвестно: {word}"},
}
LANGUAGE_NAMES = {"en": "English", "tr": "Türkçe", "ru": "русский"}
SETTINGS = "settings.json"                    # agent-platform's data folder: the user's language (local_chat's too)
REFRESH = ('$env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + '
           '[Environment]::GetEnvironmentVariable("Path", "User")')
# Tests only (an end-to-end install in a scratch environment): the HKCU key that stands for the user's environment,
# so that the real user PATH is never written; unset, it is HKCU\Environment, Windows' own.
ENVIRONMENT_KEY = "AP_USER_ENVIRONMENT_KEY"


def language_of(env: Mapping[str, str]) -> str:
    """The user's language as kept in agent-platform's data folder (settings.json); English when none is kept."""
    try:
        found = json.loads((data_home(env) / SETTINGS).read_text(encoding="utf-8"))
    except (OSError, ValueError, ProjectError):
        return "en"
    chosen = found.get("language") if isinstance(found, dict) else None
    return chosen if chosen in LANGUAGES else "en"


def keep_language(env: Mapping[str, str], language: str) -> None:
    """The language into settings.json (its other keys kept), as the chat's /language keeps it."""
    path = data_home(env) / SETTINGS
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        found = {}
    path.parent.mkdir(parents=True, exist_ok=True)
    found = {**(found if isinstance(found, dict) else {}), "language": language}
    path.write_text(json.dumps(found, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def release_of(script: Path) -> tuple[str, Path] | None:
    """The installed release this code belongs to (its MANIFEST.json, two folders above the integrations folder, as
    the installer lays it out), or None (a development checkout)."""
    manifest = script.resolve().parents[2] / "MANIFEST.json"
    try:
        found = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return (str(found["release"]), manifest) if isinstance(found, dict) and found.get("release") else None


# --- the user's PATH, as Windows keeps it -------------------------------------------------------------------------------
class UserPath:
    """The user's own PATH (HKCU\\Environment, or another key for a test): read and written with its value type kept.
    The system's PATH and other users' are never touched."""

    def __init__(self, key: str | None = None) -> None:
        self.key = key or os.environ.get(ENVIRONMENT_KEY) or "Environment"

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


def exe_launcher(stub: bytes, python: Path, script: Path, package: Path | None = None) -> bytes:
    """A launcher made as pip makes one: its launcher, a '#!' line naming the interpreter (quoted: a path may hold
    spaces), and a zip whose __main__.py runs `script` with the arguments it was given. Ctrl+C reaches the chat alone:
    no batch file asks "Terminate batch job?" afterwards. With `package`, the run gets that local-ai-accounts folder
    as LAI_PACKAGE unless the terminal sets one itself; the run also learns the launcher's own path."""
    entry = (f"# {MARK}: runs {script.name} with the Python that wrote it (`ap setup --remove` deletes it)\n"
             f"import os, runpy, sys\nSCRIPT = {str(script)!r}\nPACKAGE = {str(package) if package else None!r}\n"
             f"os.environ[{LAUNCHER_VARIABLE!r}] = sys.argv[0]\n"
             f"if PACKAGE and not os.environ.get({PACKAGE_VARIABLE!r}):\n"
             f"    os.environ[{PACKAGE_VARIABLE!r}] = os.environ[{LAUNCHER_PACKAGE!r}] = PACKAGE\n"
             f"sys.argv[0] = SCRIPT\n"
             f"runpy.run_path(SCRIPT, run_name='__main__')\n")
    bundle = io.BytesIO()
    with zipfile.ZipFile(bundle, "w") as archive:
        archive.writestr("__main__.py", entry)
    return stub + f'#!"{python}"\n'.encode("utf-8") + bundle.getvalue()


def cmd_launcher(python: Path, script: Path, package: Path | None = None) -> bytes:
    """A batch file for where pip's launcher is not there; in the console's code page, as cmd reads it. What it sets
    stays in its own run (setlocal)."""
    import locale
    named = (f'@if not defined {PACKAGE_VARIABLE} (set "{PACKAGE_VARIABLE}={package}" & '
             f'set "{LAUNCHER_PACKAGE}={package}")\r\n') if package else ""
    text = (f"@rem {MARK} (ap setup wrote it; ap setup --remove deletes it)\r\n"
            f"@setlocal\r\n"
            f'@set "{LAUNCHER_VARIABLE}=%~f0"\r\n'
            f"{named}"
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
def in_folder(argv: list[str], cwd: Path) -> list[str]:
    """The chat's arguments with its folder: `--dir` as given (a relative one is the terminal's folder's, so `.` is
    that folder's full path), else the terminal's folder itself. Never its git top folder: a folder inside a repository
    keeps a chat of its own."""
    if {"-h", "--help"} & set(argv):
        return argv
    found: list[str] = []
    named, at = False, 0
    while at < len(argv):
        arg = argv[at]
        if arg == "--dir" and at + 1 < len(argv):
            value = argv[at + 1]
            found += ["--dir", value if value.startswith("~") else str(cwd / value)]
            named, at = True, at + 2
            continue
        if arg.startswith("--dir="):
            value = arg.partition("=")[2]
            found.append("--dir=" + (value if value.startswith("~") else str(cwd / value)))
            named = True
        else:
            found.append(arg)
        at += 1
    return found if named else ["--dir", str(cwd), *found]


def chat(argv: list[str], env: Mapping[str, str], api: ModuleType | None, stdin: TextIO, out: TextIO, err: TextIO,
         cwd: Path) -> int:
    return local_chat.main(in_folder(argv, cwd), environ=env, api=api, stdin=stdin, out=out, err=err)


def package_line(env: Mapping[str, str], language: str = "en") -> str:
    """Which local-ai-accounts this `ap` loads, and why that one: the folder LAI_PACKAGE names (as the launcher named
    it, or as the terminal set it), else the one installed in this Python; or why none is used."""
    folder = env.get(PACKAGE_VARIABLE)
    try:
        api = load_api(folder)
    except NotEnabled as exc:
        return TEXT["pkg_not_enabled"][language].format(why=exc)
    except Exception as exc:  # noqa: BLE001 - a broken package is said, never raised from `ap help`
        return TEXT["pkg_broken"][language].format(why=f"{type(exc).__name__}: {exc}")
    version = package_version(api)
    if folder:
        launcher = env.get(LAUNCHER_VARIABLE)
        why = (TEXT["pkg_named"][language].format(launcher=launcher)
               if launcher and env.get(LAUNCHER_PACKAGE) == folder else PACKAGE_VARIABLE)
        return TEXT["pkg_folder"][language].format(version=version, folder=folder, why=why)
    module = sys.modules.get(MODULE)
    return TEXT["pkg_installed"][language].format(version=version, file=getattr(module, "__file__", None))


def help_text(env: Mapping[str, str], language: str | None = None) -> str:
    """`ap help`, in the user's language: the commands, then which launcher, release, Python, code and
    local-ai-accounts this `ap` runs."""
    language = language or language_of(env)
    launcher = env.get(LAUNCHER_VARIABLE)
    script = Path(__file__).resolve()
    release = release_of(script)
    return "\n".join([TEXT["usage"][language],
                      *([TEXT["launcher_line"][language].format(launcher=launcher)] if launcher else []),
                      *([TEXT["release_line"][language].format(release=release[0], manifest=release[1])]
                        if release else []),
                      TEXT["code_line"][language].format(python=sys.executable, script=script),
                      package_line(env, language)])


def setup(args: argparse.Namespace, env: Mapping[str, str], api: ModuleType | None, out: TextIO, err: TextIO) -> int:
    def say(*lines: str) -> None:
        for line in lines:
            print(line, file=out)

    if args.language is not None and args.language not in LANGUAGES:
        print(TEXT["bad_language"][language_of(env)].format(value=args.language), file=err)
        return local_tasks.USAGE
    language = args.language or language_of(env)
    if os.name != "nt":
        print(TEXT["not_windows"][language], file=err)
        return local_tasks.REFUSED
    name = args.name
    if not NAME.fullmatch(name):
        print(TEXT["bad_name"][language].format(name=repr(name)), file=err)
        return local_tasks.USAGE
    try:
        folder = data_home(env) / "bin"
    except ProjectError as exc:
        print(TEXT["refused"][language].format(why=exc), file=err)
        return local_tasks.REFUSED
    user = USER_PATH or UserPath(env.get(ENVIRONMENT_KEY))
    package: Path | None = None
    if not args.remove and (args.package or env.get(PACKAGE_VARIABLE)):
        package = Path(args.package or env[PACKAGE_VARIABLE]).expanduser().resolve()
        if not (package / MODULE / "__init__.py").is_file():
            print(TEXT["no_package"][language].format(package=package, module=MODULE), file=err)
            return local_tasks.REFUSED
        env = {**env, PACKAGE_VARIABLE: str(package)}        # the check below loads the package the launcher names
    try:
        if args.remove:
            return remove(name, folder, user, say, language)
        done = install(name, folder, user, env, api, say, package, language)
    except SetupError as exc:
        print(TEXT["refused"][language].format(why=exc), file=err)
        return local_tasks.REFUSED
    if done == local_tasks.OK and args.language:
        keep_language(env, args.language)                    # chosen at install: ap and every chat speak it
        say(TEXT["language_kept"][args.language])
    return done


def install(name: str, folder: Path, user: Any, env: Mapping[str, str], api: ModuleType | None, say: Any,
            package: Path | None = None, language: str = "en") -> int:
    check = io.StringIO()
    if local_tasks.main(["check"], environ=env, api=api, out=check, err=check) != local_tasks.OK:
        say(*check.getvalue().rstrip("\n").splitlines(), TEXT["not_ready"][language].format(name=name))
        return local_tasks.NOT_ENABLED
    value, _ = user.read()
    folders = [*env.get("PATH", "").split(os.pathsep), *value.split(";")]
    extensions = [*RUNS, *env.get("PATHEXT", "").split(";")]
    found = others_on_path(name, folders, [e for e in extensions if e], folder)
    kinds = SHELL_NAMES(name)
    shadows = sorted({kind for kind in kinds or [] if kind in SHADOWS})
    if found or shadows:
        say(TEXT["another"][language].format(name=name), *(f"  {path}" for path in found),
            *(TEXT["shadow"][language].format(kind=kind, name=name) for kind in shadows), TEXT["other_name"][language])
        return local_tasks.REFUSED
    script, python = Path(__file__).resolve(), Path(sys.executable)
    stub = pip_launcher()
    folder.mkdir(parents=True, exist_ok=True)
    clear_aside(folder)
    for path in (folder / f"{name}.exe", folder / f"{name}.cmd"):
        if path.exists() and is_ours(path):
            take_away(path)                              # ours, from an earlier setup: made again below
    if stub is not None:
        launcher, how = folder / f"{name}.exe", TEXT["how_exe"][language]
        launcher.write_bytes(exe_launcher(stub, python, script, package))
    else:
        launcher, how = folder / f"{name}.cmd", TEXT["how_cmd"][language]
        launcher.write_bytes(cmd_launcher(python, script, package))
    added = add_to_path(user, folder)
    if added:
        user.announce()
    named = (TEXT["named_folder"][language].format(package=package, variable=PACKAGE_VARIABLE) if package
             else TEXT["named_installed"][language])
    say(TEXT["ready"][language],
        TEXT["launcher"][language].format(launcher=launcher, how=how, python=python, script=script, named=named),
        TEXT["path_added" if added else "path_had"][language].format(folder=folder),
        *([] if kinds is not None else [TEXT["shell_unknown"][language].format(name=name)]),
        TEXT["open_terminal"][language].format(name=name), TEXT["vscode"][language].format(refresh=REFRESH),
        TEXT["take_back"][language].format(name=name))
    return local_tasks.OK


def remove(name: str, folder: Path, user: Any, say: Any, language: str = "en") -> int:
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
    say(*(TEXT["removed"][language].format(path=path) for path in removed) or
        [TEXT["no_launcher"][language].format(name=name, folder=folder)],
        *(TEXT["set_aside"][language].format(aside=aside_name, folder=folder, name=name) for aside_name in aside),
        TEXT["path_taken" if taken else "path_kept" if left else "path_absent"][language].format(folder=folder))
    return local_tasks.OK


def setup_parser() -> argparse.ArgumentParser:
    found = argparse.ArgumentParser(prog="ap setup", description="once: `ap` in every new terminal")
    found.add_argument("--name", default="ap", help="the command's name (default ap)")
    found.add_argument("--remove", action="store_true", help="take back what setup added")
    found.add_argument("--package", help=f"the local-ai-accounts folder the launcher names for its runs (default: "
                                         f"{PACKAGE_VARIABLE}, if set; else the one installed in this Python)")
    found.add_argument("--language", help="en, tr or ru: the language ap and every chat speak, kept with setup "
                                          "(the chat's /language changes it later)")
    return found


def main(argv: Sequence[str] | None = None, environ: Mapping[str, str] | None = None, api: ModuleType | None = None,
         stdin: TextIO | None = None, out: TextIO | None = None, err: TextIO | None = None,
         cwd: Path | None = None) -> int:
    out, err, stdin = out or sys.stdout, err or sys.stderr, stdin or sys.stdin
    env = dict(os.environ if environ is None else environ)
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("help", "-h", "--help"):
        print(help_text(env), file=out)
        return local_tasks.OK
    if argv[0] in ("chat", "start"):
        return chat(argv[1:], env, api, stdin, out, err, Path.cwd() if cwd is None else cwd)
    if argv[0] == "setup":
        return setup(setup_parser().parse_args(argv[1:]), env, api, out, err)
    language = language_of(env)
    print(TEXT["unknown"][language].format(word=argv[0]) + "\n" + TEXT["usage"][language], file=err)
    return local_tasks.USAGE


if __name__ == "__main__":
    sys.exit(main())
