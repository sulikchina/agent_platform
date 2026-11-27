"""Setup and connection help in the chat's `/models` (outside the roadmap: a proposal; docs/local-tasks.md, section 11;
the owner's request of 2026-11-26).

Each provider's own definition names its official install page, its Windows command, the programs it is found as and
its sign-in (the ACP agents': local_antigravity.AGENTS; the package's tools': local-ai-accounts' adapters, 0.4.9's
providers() rows). What the user sees of a provider leads to the next step they can take, from one menu whose items
are the same for every provider (the owner's request of 2026-11-27): Sign in, Setup help, Documentation, Re-check,
Back.

- Sign in: the provider's official sign-in (local_sign_in, the same operation as /connect), run only when the user
  chooses it; shown, and not chosen, while the program is not installed or the provider is blocked (why said);
- Setup help, an item of its own: the official page and Windows command, the programs looked for and the file found;
  the command copied to the clipboard when the user chooses; Re-check. Nothing is ever installed here: the user runs
  the command;
- Documentation, an item of its own: the official page opened in the user's browser, and nothing run; a page that
  cannot be opened is left alone on a line to copy.

The state said above the menu: not installed; found, but it did not run (the file's path and a short reason); a
sign-in needed; a sign-in state that cannot be read ("sign-in state unknown"); blocked. Ready: the caller goes on to
the account's models.

Re-check looks where the program was looked for, and also in the PATH a new terminal would get: Windows keeps it in
the registry (the machine's Path, then the user's, as an installer leaves them). Those folders join the chat's
environment after this terminal's own, so that the program detected is the one started; when it is found only there,
one sentence says that this terminal does not have it yet. Nothing here calls a model.

Standard library only.
"""

from __future__ import annotations

import os
import re
import signal
import subprocess
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from integrations import local_console
from integrations.local_accounts import printable
from integrations.local_console import Item

# The states a provider can be found in before it is ready, and what the user can do next.
NOT_FOUND, NOT_STARTED, NEEDS_SIGN_IN, UNKNOWN, BLOCKED = "not found", "not started", "sign in", "unknown", "blocked"
COPY_IT, OPEN_SIGN_IN, RECHECK, OPEN_DOCS, BACK = "copy", "open sign-in", "recheck", "open docs", "back"
SETUP = "setup"
# An https address the browser may be asked to open: an official page, or the address of a sign-in attempt (its query
# included). Windows opens it as an address, through no shell.
PAGE = re.compile(r"^https://[^\s\"'<>\\^`{|}\x00-\x1f\x7f]{1,4000}$")
NO_WINDOW: dict[str, Any] = ({"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else {})

TEXT: dict[str, dict[str, str]] = {
    "title": {"en": "{title} — setup and connection", "tr": "{title} — kurulum ve bağlantı",
              "ru": "{title} — установка и подключение"},
    "state_not found": {"en": "  state: not installed — no {names} in PATH's folders",
                        "tr": "  durum: kurulu değil — PATH klasörlerinde {names} yok",
                        "ru": "  состояние: не установлен — в папках PATH нет {names}"},
    "state_not started": {"en": "  state: found but did not run: {path} — {why}",
                          "tr": "  durum: bulundu ama çalışmadı: {path} — {why}",
                          "ru": "  состояние: найден, но не запустился: {path} — {why}"},
    "state_sign in": {"en": "  state: installed ({path}) — sign-in needed: {why}",
                      "tr": "  durum: kurulu ({path}) — giriş gerekiyor: {why}",
                      "ru": "  состояние: установлен ({path}) — нужен вход: {why}"},
    "state_unknown": {"en": "  state: installed ({path}) — sign-in state unknown: {why}",
                      "tr": "  durum: kurulu ({path}) — giriş durumu bilinmiyor: {why}",
                      "ru": "  состояние: установлен ({path}) — состояние входа неизвестно: {why}"},
    "state_blocked": {"en": "  state: not used here — {why}", "tr": "  durum: burada kullanılmıyor — {why}",
                      "ru": "  состояние: здесь не используется — {why}"},
    "next_not found": {"en": "  next: Setup help (install it yourself with the official command), then Re-check",
                       "tr": "  sonraki adım: Kurulum yardımı (resmî komutla kendiniz kurun), sonra Yeniden denetle",
                       "ru": "  дальше: «Помощь по установке» (установите сами официальной командой), затем "
                             "«Проверить снова»"},
    "next_not started": {"en": "  next: Re-check; if it still does not run, install it again (Setup help)",
                         "tr": "  sonraki adım: Yeniden denetle; yine çalışmazsa yeniden kurun (Kurulum yardımı)",
                         "ru": "  дальше: «Проверить снова»; если всё равно не запускается, переустановите («Помощь "
                               "по установке»)"},
    "next_sign in": {"en": "  next: Sign in; when the sign-in ends, the chat checks again and opens its models",
                     "tr": "  sonraki adım: Giriş yap; giriş bitince sohbet yeniden denetler ve modellerini açar",
                     "ru": "  дальше: «Войти»; когда вход завершится, чат проверит снова и откроет его модели"},
    "next_unknown": {"en": "  next: Sign in, or Re-check", "tr": "  sonraki adım: Giriş yap ya da Yeniden denetle",
                     "ru": "  дальше: «Войти» или «Проверить снова»"},
    "page": {"en": "  official page: {page}", "tr": "  resmî sayfa: {page}", "ru": "  официальная страница: {page}"},
    "windows": {"en": "  Windows (PowerShell): {command}", "tr": "  Windows (PowerShell): {command}",
                "ru": "  Windows (PowerShell): {command}"},
    "no_facts": {"en": "  its official page and command: not given by this local-ai-accounts (0.4.9 and later give "
                       "them)",
                 "tr": "  resmî sayfası ve komutu: bu local-ai-accounts sürümü vermiyor (0.4.9 ve sonrası verir)",
                 "ru": "  официальная страница и команда: эта версия local-ai-accounts их не даёт (их дают 0.4.9 и "
                       "новее)"},
    "programs": {"en": "  programs looked for: {names}", "tr": "  aranan programlar: {names}",
                 "ru": "  искомые программы: {names}"},
    "found_file": {"en": "  file found: {path}", "tr": "  bulunan dosya: {path}", "ru": "  найденный файл: {path}"},
    "through_package": {"en": "through local-ai-accounts, for profile {profile}",
                        "tr": "local-ai-accounts üzerinden, {profile} profili için",
                        "ru": "через local-ai-accounts, для профиля {profile}"},
    "or": {"en": " or ", "tr": " ya da ", "ru": " или "},
    "menu": {"en": "{title}: what next?", "tr": "{title}: sonraki adım?", "ru": "{title}: что дальше?"},
    "setup_title": {"en": "{title} — setup", "tr": "{title} — kurulum", "ru": "{title} — установка"},
    "setup_menu": {"en": "{title} — setup: what next?", "tr": "{title} — kurulum: sonraki adım?",
                   "ru": "{title} — установка: что дальше?"},
    "do_copy": {"en": "Copy the install command", "tr": "Kurulum komutunu kopyala",
                "ru": "Скопировать команду установки"},
    "do_sign_in": {"en": "Sign in: {command}", "tr": "Giriş yap: {command}", "ru": "Войти: {command}"},
    "do_setup": {"en": "Setup help: the official install page and command",
                 "tr": "Kurulum yardımı: resmî kurulum sayfası ve komutu",
                 "ru": "Помощь по установке: официальная страница и команда"},
    "do_docs": {"en": "Documentation: opens in your browser, nothing is run",
                "tr": "Belgeler: tarayıcıda açılır, hiçbir şey çalıştırılmaz",
                "ru": "Документация: откроется в браузере, ничего не запускается"},
    "off_install": {"en": "install it first (Setup help)", "tr": "önce kurun (Kurulum yardımı)",
                    "ru": "сначала установите («Помощь по установке»)"},
    "off_none": {"en": "no sign-in can be opened from here", "tr": "buradan açılabilen bir giriş yok",
                 "ru": "отсюда вход не открыть"},
    "off_not_started": {"en": "it did not run: Re-check first", "tr": "çalışmadı: önce Yeniden denetle",
                        "ru": "не запустился: сначала «Проверить снова»"},
    "opened": {"en": "opened in your browser: {page}", "tr": "tarayıcınızda açıldı: {page}",
               "ru": "открыто в браузере: {page}"},
    "not_opened": {"en": "could not open your browser ({why}); copy this address:",
                   "tr": "tarayıcınız açılamadı ({why}); bu adresi kopyalayın:",
                   "ru": "не удалось открыть браузер ({why}); скопируйте этот адрес:"},
    "do_recheck": {"en": "Re-check (no model call)", "tr": "Yeniden denetle (model çağrısı yok)",
                   "ru": "Проверить снова (без вызова модели)"},
    "do_back": {"en": "Back", "tr": "Geri", "ru": "Назад"},
    "copied": {"en": "copied to the clipboard: {command}", "tr": "panoya kopyalandı: {command}",
               "ru": "скопировано в буфер обмена: {command}"},
    "not_copied": {"en": "could not copy ({why}): select the command above",
                   "tr": "kopyalanamadı ({why}): yukarıdaki komutu seçin",
                   "ru": "не удалось скопировать ({why}): выделите команду выше"},
    "checking": {"en": "checking again (no model call)…", "tr": "yeniden denetleniyor (model çağrısı yok)…",
                 "ru": "проверяю снова (без вызова модели)…"},
    "new_terminal": {"en": "This terminal still has the PATH from before the install: the chat uses {path} directly; "
                           "open a new terminal to type {program} yourself.",
                     "tr": "Bu terminal kurulumdan önceki PATH'i kullanıyor: sohbet {path} dosyasını doğrudan "
                           "kullanır; {program} komutunu kendiniz yazmak için yeni bir terminal açın.",
                     "ru": "В этом терминале ещё PATH до установки: чат использует {path} напрямую; чтобы набирать "
                           "{program} самим, откройте новый терминал."},
    "passive": {"en": "not installed · Enter: setup help", "tr": "kurulu değil · Enter: kurulum yardımı",
                "ru": "не установлен · Enter: помощь по установке"},
}


def text(language: str, key: str, **values: Any) -> str:
    return TEXT[key][language].format(**values)


@dataclass(frozen=True)
class Facts:
    """What a provider's definition says of its setup, as the menu shows it: its title, official install page and
    Windows command (None: not given), the programs it is looked for as, how it signs in, said beside the Sign in item
    ("opens your browser"; a package tool's: "through local-ai-accounts, for profile default"), the command that item
    names (None: no sign-in can be opened from here) and the official page Documentation opens (None: no such item)."""
    title: str
    page: str | None
    windows: str | None
    programs: tuple[str, ...]
    sign_in: str | None
    sign_in_command: str | None
    docs: str | None = None


@dataclass(frozen=True)
class State:
    """Where a provider stands before it is ready: one of NOT_FOUND, NOT_STARTED, NEEDS_SIGN_IN, UNKNOWN, BLOCKED,
    the file found (its path) and why, as short as the provider said it."""
    kind: str
    path: str | None = None
    why: str | None = None


def short(value: Any, limit: int = 200) -> str:
    found = " ".join(printable(value).split())
    return found if len(found) <= limit else found[:limit - 1] + "…"


def lines(language: str, facts: Facts, state: State) -> list[str]:
    """The menu's lines: its title, the state and the next step."""
    names = TEXT["or"][language].join(facts.programs)
    found = [text(language, "title", title=facts.title),
             text(language, f"state_{state.kind}", names=names, path=printable(state.path or "?"),
                  why=short(state.why or "?"))]
    if f"next_{state.kind}" in TEXT:
        found.append(text(language, f"next_{state.kind}"))
    return found


def setup_lines(language: str, facts: Facts, state: State) -> list[str]:
    """Setup help's lines: the official page and Windows command, the programs looked for, the file found."""
    found = [text(language, "setup_title", title=facts.title)]
    if facts.page and facts.windows:
        found += [text(language, "page", page=facts.page), text(language, "windows", command=facts.windows)]
    else:
        found.append(TEXT["no_facts"][language])
    found.append(text(language, "programs", names=", ".join(facts.programs)))
    if state.path and state.kind != NOT_FOUND:
        found.append(text(language, "found_file", path=printable(state.path)))
    return found


def sign_in_item(language: str, facts: Facts, state: State) -> Item:
    """Sign in, the same item for every provider: chosen only when it can run (its program found and started, a
    sign-in its definition names, the provider not blocked); else shown with why beside it."""
    label = text(language, "do_sign_in", command=printable(facts.sign_in_command or facts.programs[0]))
    if facts.sign_in_command is not None and state.kind in (NEEDS_SIGN_IN, UNKNOWN):
        return Item(label, note=facts.sign_in or "")
    why = (TEXT["off_install"][language] if state.kind == NOT_FOUND else
           TEXT["off_not_started"][language] if state.kind == NOT_STARTED else
           short(state.why) if state.kind == BLOCKED and state.why else TEXT["off_none"][language])
    return Item(label, enabled=False, note=why)


def show(chat: Any, facts: Facts, state: State) -> str | None:
    """The connection menu of a provider that is not ready (the owner's request of 2026-11-27): its lines once, then
    the same items for every provider: Sign in, Setup help (a screen of its own: the install command copied, Re-check),
    Documentation (when its definition names a page), Re-check, Back; the likeliest step highlighted first. The
    documentation and a copy are done here and the menu shown again; returns OPEN_SIGN_IN or RECHECK for the caller to
    do, None for Back (Esc, Enter alone)."""
    language = chat.language
    chat.say(*lines(language, facts, state))
    steps = [OPEN_SIGN_IN, SETUP, *([OPEN_DOCS] if facts.docs else []), RECHECK, BACK]
    signing = sign_in_item(language, facts, state)
    labels = {SETUP: TEXT["do_setup"][language], OPEN_DOCS: TEXT["do_docs"][language],
              RECHECK: TEXT["do_recheck"][language], BACK: TEXT["do_back"][language]}
    items = [signing, *(Item(labels[step]) for step in steps[1:])]
    likeliest = (OPEN_SIGN_IN if state.kind in (NEEDS_SIGN_IN, UNKNOWN) and signing.enabled else
                 SETUP if state.kind == NOT_FOUND else RECHECK if state.kind in (NOT_STARTED, UNKNOWN) else BACK)
    start = steps.index(likeliest)
    while True:
        index = chat.choose_item(text(language, "menu", title=facts.title), items, start)
        if index is None or steps[index] == BACK:
            return None
        if steps[index] in (OPEN_SIGN_IN, RECHECK):
            return steps[index]
        start = index
        if steps[index] == OPEN_DOCS:
            open_docs(chat, str(facts.docs))
        elif setup_help(chat, facts, state) == RECHECK:
            return RECHECK


def setup_help(chat: Any, facts: Facts, state: State) -> str | None:
    """Setup help, an item of its own: the official page and Windows command, the programs looked for and the file
    found; Copy the install command (done here), Re-check (returned to the caller), Back (None: the menu again)."""
    language = chat.language
    chat.say(*setup_lines(language, facts, state))
    steps = [*([COPY_IT] if facts.windows else []), RECHECK, BACK]
    labels = {COPY_IT: TEXT["do_copy"][language], RECHECK: TEXT["do_recheck"][language],
              BACK: TEXT["do_back"][language]}
    items = [Item(labels[step]) for step in steps]
    start = 0
    while True:
        index = chat.choose_item(text(language, "setup_menu", title=facts.title), items, start)
        if index is None or steps[index] == BACK:
            return None
        if steps[index] == RECHECK:
            return RECHECK
        start = index
        why = COPY(str(facts.windows))
        chat.say(text(language, "copied", command=facts.windows) if why is None else
                 text(language, "not_copied", why=short(why)))


def open_docs(chat: Any, page: str) -> None:
    """Documentation: the official page opened in the user's browser (nothing run); one that cannot be opened is left
    alone on a line to copy."""
    why = OPEN_PAGE(page)
    if why is None:
        chat.say(text(chat.language, "opened", page=page))
    else:
        chat.say(text(chat.language, "not_opened", why=short(why)), page)


# --- Re-check: the PATH a new terminal would get ------------------------------------------------------------------
def system_path() -> str | None:
    """The PATH a new terminal gets on Windows: the machine's Path, then the user's, from the registry, with their
    variables expanded; None elsewhere or when neither can be read. The user's is read from the key that
    AP_USER_ENVIRONMENT_KEY names under HKCU when it is set (an end-to-end test's own key, as ap.py's), else from
    HKCU\\Environment."""
    if os.name != "nt":
        return None
    try:
        import winreg
    except ImportError:
        return None
    found = []
    user_key = os.environ.get("AP_USER_ENVIRONMENT_KEY") or "Environment"
    for root, key in ((winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
                      (winreg.HKEY_CURRENT_USER, user_key)):
        try:
            with winreg.OpenKey(root, key) as handle:
                value, kind = winreg.QueryValueEx(handle, "Path")
        except OSError:
            continue
        if isinstance(value, str) and value.strip():
            found.append(winreg.ExpandEnvironmentStrings(value) if kind == winreg.REG_EXPAND_SZ else value)
    return os.pathsep.join(found) or None


def path_name(env: Mapping[str, str]) -> str:
    """The PATH variable's own name in `env` (Windows spells it as it likes)."""
    if os.name == "nt":
        return next((name for name in env if name.upper() == "PATH"), "PATH")
    return "PATH"


def folder_key(folder: str) -> str:
    return os.path.normcase(os.path.normpath(folder.strip().strip('"')))


def merged_path(env: Mapping[str, str]) -> tuple[str, list[str]]:
    """This terminal's PATH, then each folder of a new terminal's (SYSTEM_PATH) that it lacks, in that order; and those
    folders."""
    current = env.get(path_name(env)) or ""
    have = {folder_key(part) for part in current.split(os.pathsep) if part.strip()}
    added: list[str] = []
    for part in (SYSTEM_PATH() or "").split(os.pathsep):
        part = part.strip()
        if part and folder_key(part) not in have:
            have.add(folder_key(part))
            added.append(part)
    if not added:
        return current, []
    return os.pathsep.join([*([current.rstrip(os.pathsep)] if current.strip() else []), *added]), added


def take_new_path(chat: Any) -> list[str]:
    """Re-check's first step: the chat's environment takes the folders a new terminal would have and it lacks, from
    now on (the package's queries, its sign-ins and the ACP agents all start from it); those folders."""
    merged, added = merged_path(chat.env)
    if added:
        chat.env[path_name(chat.env)] = merged
        chat.path_added = [*getattr(chat, "path_added", []), *added]
    return added


def new_terminal(chat: Any, path: str | None, program: str) -> str | None:
    """The one sentence, once per file, when the program was found only in a folder this terminal's PATH lacks."""
    if not path:
        return None
    added = {folder_key(folder) for folder in getattr(chat, "path_added", [])}
    told = getattr(chat, "path_told", set())
    if folder_key(str(Path(path).parent)) not in added or folder_key(path) in told:
        return None
    chat.path_told = {*told, folder_key(path)}
    return text(chat.language, "new_terminal", path=printable(path), program=printable(program))


# --- the clipboard and the sign-in ------------------------------------------------------------------------------
def copy_text(value: str) -> str | None:
    """`value` on Windows' clipboard, through its own clipboard functions; None once there, else why not."""
    if os.name != "nt":
        return "no Windows clipboard here"
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GlobalAlloc.argtypes, kernel32.GlobalAlloc.restype = [wintypes.UINT, ctypes.c_size_t], wintypes.HANDLE
        kernel32.GlobalLock.argtypes, kernel32.GlobalLock.restype = [wintypes.HANDLE], ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes, kernel32.GlobalFree.argtypes = [wintypes.HANDLE], [wintypes.HANDLE]
        user32.OpenClipboard.argtypes, user32.OpenClipboard.restype = [wintypes.HWND], wintypes.BOOL
        user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
        user32.SetClipboardData.restype = wintypes.HANDLE
        data = (value + "\0").encode("utf-16-le")
        memory = kernel32.GlobalAlloc(0x0002, len(data))                            # GMEM_MOVEABLE
        pointer = kernel32.GlobalLock(memory) if memory else None
        if not pointer:
            if memory:
                kernel32.GlobalFree(memory)
            return "no memory for the clipboard"
        ctypes.memmove(pointer, data, len(data))
        kernel32.GlobalUnlock(memory)
        if not user32.OpenClipboard(None):
            kernel32.GlobalFree(memory)
            return "the clipboard is in use by another program"
        try:
            user32.EmptyClipboard()
            if not user32.SetClipboardData(13, memory):                             # CF_UNICODETEXT
                kernel32.GlobalFree(memory)
                return "the clipboard did not take it"
        finally:
            user32.CloseClipboard()
        return None
    except (OSError, AttributeError, ValueError, TypeError) as exc:
        return printable(exc)


def open_page(page: str) -> str | None:
    """An https address in the user's browser: an official page of a provider's documentation (its definition's), or
    the address of a sign-in attempt its CLI printed (local_sign_in). Windows' own way of opening an address (through
    no shell), else Python's webbrowser; None once asked to open it, else why not."""
    if not PAGE.match(page):
        return "not an https address"
    try:
        if os.name == "nt":
            os.startfile(page)                                                  # type: ignore[attr-defined]
            return None
        import webbrowser
        return None if webbrowser.open(page) else "no browser found"
    except (OSError, ValueError) as exc:
        return printable(exc)


def end_tree(process: subprocess.Popen) -> None:
    """A process ended with every process it started (an npm launcher's node, for one): Windows' own taskkill /T
    by its full path (a planted taskkill is never run), else the process group it started in."""
    if process.poll() is not None:
        return
    if os.name == "nt":
        taskkill = Path(os.environ.get("SystemRoot") or r"C:\Windows") / "System32" / "taskkill.exe"
        subprocess.run([str(taskkill), "/T", "/F", "/PID", str(process.pid)], capture_output=True, check=False,
                       **NO_WINDOW)
        return
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except OSError:
        process.kill()


def interactive(chat: Any) -> bool:
    """Whether a sign-in can use the chat's terminal (local_sign_in): its input is this process's own console or a
    terminal."""
    if chat.console is not None:
        return isinstance(chat.console, local_console.WindowsConsole)
    try:
        return bool(chat.stdin.isatty())
    except (AttributeError, OSError, ValueError):
        return False


# What the tests replace: the registry's PATH, the clipboard and the browser (a sign-in's run: local_sign_in).
SYSTEM_PATH: Callable[[], str | None] = system_path
COPY: Callable[[str], str | None] = copy_text
OPEN_PAGE: Callable[[str], str | None] = open_page
