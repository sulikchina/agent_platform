"""The shared sign-in (outside the roadmap: a proposal; docs/local-tasks.md, section 11; the owner's request of
2026-11-27): one "Sign in" for every provider of the chat's `/models`, and `/connect` the same operation.

A provider's own definition says how its official sign-in goes (an ACP agent's: local_antigravity.Agent; a package
tool's: local-ai-accounts' adapter, 0.4.10's setup facts), and its caller makes a Plan of it: the command, with the
file its detection found and its profile's environment (a package tool's is local-ai-accounts' `connect` for that
profile, so that the sign-in lands in that profile's folder), and one of two ways it goes:

- ADDRESS: it prints the address of this attempt (and a device code, when it uses one) as plain lines, as read in its
  installed version. It runs with its output read here as it comes and shown, each line of its own after RELAY, while
  what the user types still goes to it (a code it asks to paste is typed to it, never read by the chat). The address
  is shown alone on a line, to copy, and opened in the browser by the chat, unless the CLI opens it itself (then that
  is said, and no second window is opened); a browser that cannot be opened is said, and the same address stays on
  the screen to copy. A device code is shown with its verification address, together.
- SCREEN: the sign-in is done inside the CLI's own screen (Kimi Code's /login, Qwen Code's /auth, OpenCode's providers
  login, or any CLI whose sign-in's output was not read in its installed version): it runs in this terminal,
  attached, after one line saying what to do there. With no terminal (piped input) its output is read and shown.

Nothing a sign-in prints is kept: no address, code or token goes into the chat's records (its transcript, its state)
or any log of it; only the screen shows them, and the callers note the command and its exit code alone. Ctrl+C
reaches the CLI too (one console), which ends it, else it is ended with its processes after CTRL_C_WAIT; a sign-in
that has not ended after SIGN_IN_WAIT is ended the same way. Nothing here calls a model.

Standard library only.
"""

from __future__ import annotations

import codecs
import queue
import re
import subprocess
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any

from integrations import local_setup
from integrations.local_accounts import printable

ADDRESS, SCREEN = "address", "screen"
QUIET = 0.4                # no output for this long: what was held back is shown (an address waits so long for a code)
DRAIN = 1.0                # after the CLI ended, its output is read this much longer at most (a process it left)
SIGN_IN_WAIT = 900.0       # a sign-in that has not ended by then is ended with its processes
CTRL_C_WAIT = 5.0          # after Ctrl+C, the CLI is given this long to end by itself
RELAY = "  │ "             # before each line of the CLI's own
STOPPED, TOO_LONG = "stopped", "too long"

# The sequences a terminal reads (colours, cursor moves, titles, links), taken out of what is shown; a terminal link's
# own target (OSC 8) is read first, since a CLI may write its address there (Claude Code does).
LINK = re.compile(r"\x1b\]8;[^;\x07\x1b]*;([^\x07\x1b]*)(?:\x07|\x1b\\)")
ESCAPES = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[[0-?]*[ -/]*[@-~]|\x1b[PX^_][^\x1b]*\x1b\\|"
                     r"\x1b[@-Z\\-_]")
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
URL = re.compile(r"https?://[^\s<>\"'`]+")
LOCAL = re.compile(r"^https?://(?:localhost|127(?:\.\d{1,3}){3}|\[::1\]|0\.0\.0\.0)(?:[:/?#]|$)", re.I)
# A device code as CLIs print one (RFC 8628's user code: groups of capitals and digits joined by hyphens, a letter
# among them): on a line of its own after a line that names a code, or after "code:" on the same line.
CODE = r"(?=[0-9-]*[A-Z])[A-Z0-9]{3,12}(?:-[A-Z0-9]{3,12}){1,3}"
CODE_ALONE = re.compile(rf"^\s*({CODE})\s*$")
CODE_AFTER = re.compile(rf"(?i:\bcode\b)[^:\n]{{0,40}}:\s*({CODE})(?![A-Z0-9-])")
NAMES_CODE = re.compile(r"(?i)\bcode\b")

TEXT: dict[str, dict[str, str]] = {
    "starting": {"en": "starting {command}, {title}'s own sign-in; the chat waits until it ends (Ctrl+C stops it)…",
                 "tr": "{command} başlatılıyor, {title} programının kendi girişi; sohbet bitmesini bekler (Ctrl+C "
                       "durdurur)…",
                 "ru": "запуск {command}, собственного входа {title}; чат ждёт его завершения (Ctrl+C остановит)…"},
    "screen": {"en": "{title}'s own sign-in opens in this terminal: {how}; when it ends (or you leave it), the chat "
                     "checks again",
               "tr": "{title} kendi girişini bu terminalde açar: {how}; bitince (ya da ondan çıkınca) sohbet yeniden "
                     "denetler",
               "ru": "{title} откроет свой вход в этом терминале: {how}; когда он завершится (или вы выйдете из "
                     "него), чат проверит снова"},
    "follow": {"en": "follow its steps", "tr": "ekrandaki adımları izleyin", "ru": "следуйте шагам на экране"},
    "address": {"en": "{title} — the sign-in address of this attempt:", "tr": "{title} — bu girişe ait adres:",
                "ru": "{title} — адрес входа для этой попытки:"},
    "device": {"en": "{title} — sign in with a device code: open the address and enter the code there",
               "tr": "{title} — cihaz koduyla giriş: adresi açın ve kodu orada girin",
               "ru": "{title} — вход по коду устройства: откройте адрес и введите там код"},
    "code": {"en": "  code: {code}", "tr": "  kod: {code}", "ru": "  код: {code}"},
    "code_alone": {"en": "{title} — a device code: enter it where {program} says",
                   "tr": "{title} — cihaz kodu: {program} programının söylediği yere girin",
                   "ru": "{title} — код устройства: введите его там, где укажет {program}"},
    "opened": {"en": "opened in your browser; sign in there, and the chat goes on when {program} says it is done",
               "tr": "tarayıcınızda açıldı; orada giriş yapın, {program} bittiğini söyleyince sohbet devam eder",
               "ru": "открыто в браузере; войдите там, и чат продолжит, когда {program} сообщит о завершении"},
    "cli_opens": {"en": "{program} opens it in your browser itself; if it did not open, copy the address above",
                  "tr": "{program} bunu tarayıcınızda kendisi açar; açılmadıysa yukarıdaki adresi kopyalayın",
                  "ru": "{program} сам откроет его в браузере; если не открылось, скопируйте адрес выше"},
    "not_opened": {"en": "could not open your browser ({why}): copy the address above and open it yourself",
                   "tr": "tarayıcınız açılamadı ({why}): yukarıdaki adresi kopyalayıp kendiniz açın",
                   "ru": "не удалось открыть браузер ({why}): скопируйте адрес выше и откройте его сами"},
    "ended": {"en": "the sign-in ended (exit code {code})", "tr": "giriş bitti (çıkış kodu {code})",
              "ru": "вход завершён (код {code})"},
    "not_run": {"en": "! the sign-in did not run: {why}", "tr": "! giriş çalışmadı: {why}",
                "ru": "! вход не выполнился: {why}"},
    "stopped": {"en": "the sign-in was stopped with Ctrl+C, with its processes",
                "tr": "giriş Ctrl+C ile süreçleriyle birlikte durduruldu",
                "ru": "вход остановлен по Ctrl+C вместе с его процессами"},
    "too long": {"en": "! the sign-in did not end within {seconds} s: it was stopped with its processes",
                 "tr": "! giriş {seconds} sn içinde bitmedi: süreçleriyle birlikte durduruldu",
                 "ru": "! вход не завершился за {seconds} с: остановлен вместе с его процессами"},
}


def text(language: str, key: str, **values: Any) -> str:
    return TEXT[key][language].format(**values)


@dataclass(frozen=True)
class Plan:
    """One provider's official sign-in, as its definition gives it: its title and program (as the lines name them),
    the command (`argv`, with the file found) and how it is said (`shown`), where it runs and with what environment,
    how it goes (ADDRESS or SCREEN), whether the CLI opens the address itself (`opens_browser`), and what to do in its
    own screen (`how`, a SCREEN's)."""
    title: str
    program: str
    argv: tuple[str, ...]
    shown: str
    cwd: Path
    env: Mapping[str, str]
    output: str = SCREEN
    opens_browser: bool | None = None
    how: str | None = None


def run(chat: Any, plan: Plan) -> int | None:
    """The sign-in the user chose, said before and after: in this terminal for a SCREEN when the chat has one, else
    with its output read here (local_setup.interactive). Its exit code; None when it did not run or end (said)."""
    language = chat.language
    attached = plan.output == SCREEN and local_setup.interactive(chat)
    if attached:
        chat.say(text(language, "screen", title=plan.title, how=plan.how or TEXT["follow"][language]))
    chat.say(text(language, "starting", command=printable(plan.shown), title=plan.title))
    code, why = ATTACHED(plan) if attached else watch(chat, plan)
    if code is not None:
        chat.say(text(language, "ended", code=code))
        return code
    chat.say(text(language, "stopped") if why == STOPPED else
             text(language, "too long", seconds=int(SIGN_IN_WAIT)) if why == TOO_LONG else
             text(language, "not_run", why=local_setup.short(why)))
    return None


def attached(plan: Plan) -> tuple[int | None, str]:
    """A SCREEN's sign-in in this terminal: the CLI's own screen, questions and browser; the chat waits until it ends.
    Ctrl+C reaches it too, which ends it, else it is ended with its processes after CTRL_C_WAIT."""
    try:
        process = subprocess.Popen(list(plan.argv), cwd=str(plan.cwd), env=dict(plan.env))
    except OSError as exc:
        return None, local_setup.short(exc)
    try:
        return process.wait(), ""
    except KeyboardInterrupt:
        stop(process)
        return None, STOPPED


def stop(process: subprocess.Popen) -> None:
    """After Ctrl+C: the CLI, which got it too, given CTRL_C_WAIT to end, else ended with its processes."""
    try:
        process.wait(timeout=CTRL_C_WAIT)
    except subprocess.TimeoutExpired:
        END_TREE(process)
        process.wait()


def pump(stream: IO[bytes], chunks: queue.Queue) -> None:
    """The CLI's output, as it comes, into `chunks`; None once it is closed."""
    try:
        while True:
            data = stream.read1(4096) if hasattr(stream, "read1") else stream.read(4096)   # type: ignore[attr-defined]
            if not data:
                break
            chunks.put(data)
    except (OSError, ValueError):
        pass
    finally:
        chunks.put(None)


def watch(chat: Any, plan: Plan) -> tuple[int | None, str]:
    """The sign-in with its output read here and shown as it comes (Reader); its input the chat's terminal when it has
    one (what the user types goes to the CLI), else none. Its exit code and "", or None and why not."""
    terminal = local_setup.interactive(chat)
    try:
        process = subprocess.Popen(list(plan.argv), cwd=str(plan.cwd), env=dict(plan.env),
                                   stdin=None if terminal else subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, **({} if terminal else local_setup.NO_WINDOW))
    except OSError as exc:
        return None, local_setup.short(exc)
    chunks: queue.Queue = queue.Queue()
    threading.Thread(target=pump, args=(process.stdout, chunks), daemon=True).start()
    reader = Reader(chat, plan, plan.output == ADDRESS)
    deadline, ended = time.monotonic() + SIGN_IN_WAIT, None
    try:
        while True:
            try:
                data = chunks.get(timeout=QUIET)
            except queue.Empty:
                reader.quiet()
                if process.poll() is not None:
                    ended = ended or time.monotonic()
                    if time.monotonic() - ended >= DRAIN:
                        break                          # a process it left still holds its output: not waited for
                if time.monotonic() > deadline:
                    reader.stopped = True                  # ended here: nothing is opened any more
                    reader.finish()
                    END_TREE(process)
                    process.wait()
                    return None, TOO_LONG
                continue
            if data is None:
                break
            reader.feed(data)
            reader.tick()
        reader.finish()
        try:
            return process.wait(timeout=max(0.1, deadline - time.monotonic())), ""
        except subprocess.TimeoutExpired:
            END_TREE(process)
            process.wait()
            return None, TOO_LONG
    except KeyboardInterrupt:
        stop(process)
        reader.stopped = True                          # nothing is opened after the user's Ctrl+C
        reader.finish()
        return None, STOPPED


def clean(raw: str) -> str:
    """A line as a terminal shows it: its escape sequences out, only what it wrote last over itself, no control
    character."""
    found = ESCAPES.sub("", raw)
    if "\r" in found:
        found = next((part for part in reversed(found.split("\r")) if part.strip()), "")
    return CONTROL.sub("", found).rstrip()


def addresses(raw: str, plain: str) -> list[str]:
    """The sign-in addresses in a line, in order: an https address that is not this computer's own (a CLI's local
    server for the browser's answer is no address to open), from a terminal link's target or its text."""
    found: list[str] = []
    for url in [*LINK.findall(raw), *URL.findall(plain)]:
        url = url.rstrip(".,;:!?)]}'\"")
        if url.startswith("https://") and not LOCAL.match(url) and not CONTROL.search(url) and url not in found:
            found.append(url)
    return found


class Reader:
    """What a sign-in prints, read as it comes and shown: each line of its own after RELAY; with `parse` (ADDRESS),
    the address of this attempt and a device code held back from its lines and shown in a block of their own (the
    address alone on a line; the code beside it), the lines that came after the address shown after that block."""

    def __init__(self, chat: Any, plan: Plan, parse: bool) -> None:
        self.chat, self.plan, self.parse = chat, plan, parse
        self.decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self.partial = ""                          # what came after the last line break
        self.address: str | None = None            # the address of this attempt, once read
        self.code: str | None = None               # a device code, once read
        self.found_at = 0.0                        # when the address was read
        self.shown = False                         # their block shown
        self.held: list[str] = []                  # the lines that came after the address, until its block
        self.last = ""                             # the last line read (a code comes after a line naming one)
        self.stopped = False                       # stopped (Ctrl+C, too long): no block shown, no browser opened

    def say(self, *lines: str) -> None:
        self.chat.say(*lines)

    def feed(self, data: bytes) -> None:
        found = self.partial + self.decoder.decode(data)
        *lines, self.partial = found.split("\n")
        for line in lines:
            self.line(line)

    def tick(self) -> None:
        """A block held QUIET since its address was read is shown even while the CLI keeps writing."""
        if self.address is not None and not self.shown and time.monotonic() - self.found_at >= QUIET:
            self.block()

    def quiet(self) -> None:
        """Nothing came for QUIET: the block and what waited for it, then a prompt with no line break (a CLI waiting
        for the user's typing) shown."""
        self.block()
        if clean(self.partial).strip():
            line, self.partial = self.partial, ""
            self.line(line)
            self.block()

    def finish(self) -> None:
        rest, self.partial = self.partial + self.decoder.decode(b"", final=True), ""
        if rest:
            self.line(rest)
        self.block()
        self.release()

    def line(self, raw: str) -> None:
        plain = clean(raw)
        if not plain.strip():
            return
        if self.parse:
            found = addresses(raw, plain)
            code = self.code_in(plain)
            self.last = plain
            if found and self.address is None:
                self.address, self.found_at = found[0], time.monotonic()
                self.code = self.code or code
                return                                 # its block says it
            if self.address is not None and self.address in found:
                return                                 # said again: its block says it
            if code and (code == self.code or self.code is None and not self.shown):
                if self.code is None:
                    self.code = code
                    if self.address is not None:
                        self.block()
                return
        if self.address is not None and not self.shown:
            self.held.append(plain)
            return
        self.say(RELAY + printable(plain))

    def code_in(self, plain: str) -> str | None:
        after = CODE_AFTER.search(plain)
        if after:
            return after[1]
        alone = CODE_ALONE.match(plain)
        return alone[1] if alone and NAMES_CODE.search(self.last) else None

    def block(self) -> None:
        """The address of this attempt alone on a line (with a device code beside it), then opened in the browser
        unless the CLI opens it itself; a browser that cannot be opened said, the address left to copy."""
        if self.shown or self.stopped or (self.address is None and self.code is None):
            return
        self.shown = True
        plan, language = self.plan, self.chat.language
        if self.address is None:
            self.say(text(language, "code_alone", title=plan.title, program=plan.program),
                     text(language, "code", code=self.code))
        else:
            self.say(text(language, "device" if self.code else "address", title=plan.title), self.address,
                     *([text(language, "code", code=self.code)] if self.code else []))
            if plan.opens_browser:
                self.say(text(language, "cli_opens", program=plan.program))
            else:
                why = local_setup.OPEN_PAGE(self.address)
                self.say(text(language, "opened", program=plan.program) if why is None else
                         text(language, "not_opened", why=local_setup.short(why)))
        self.release()

    def release(self) -> None:
        held, self.held = self.held, []
        for line in held:
            self.say(RELAY + printable(line))


# What the tests replace: a SCREEN's run in this terminal, and how a process is ended with the ones it started.
ATTACHED: Callable[[Plan], tuple[int | None, str]] = attached
END_TREE: Callable[[Any], None] = local_setup.end_tree
