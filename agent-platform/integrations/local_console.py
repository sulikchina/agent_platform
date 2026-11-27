"""The chat's keys in a Windows console (outside the roadmap: a proposal; docs/local-tasks.md, section 11).

The owner's word of 2026-11-19: on an empty chat line, "/" alone lists the commands at once, before Enter. A console
reads a whole line before the program sees any of it, so the first key of each line is read on its own
(msvcrt.getwch); every key read that way, and any already typed after it, is then given back to the console in its
order (WriteConsoleInputW) and the line is read as usual. The console's own line input therefore keeps all it does:
the editing keys, its history (the arrow keys, F7), pasting, every alphabet. "/" typed alone shows the list first;
a line pasted whole (its keys already waiting) never does.

The owner's second word of 2026-11-19: a menu chosen with the keys (`pick`): ↑ and ↓ move (Home, End, Page Up and Page
Down too), Enter chooses, Esc goes back and changes nothing; the current choice is marked ✓, and an item that cannot be
chosen says why. It is drawn again in place (the console's VT sequences) and cleared when it closes. Since the owner's
word of 2026-11-25, ↑ and ↓ go round: ↑ on the first item to the last, ↓ on the last to the first.

The owner's word of 2026-11-24: "/" on an empty line opens a passing command menu under the cursor at once (`slash`):
A to Z, at most 8 commands at a time, each with one line of description; filtered as the name is typed ("/mo" shows
/models); ↑↓ move, Tab completes, Enter runs the command through the chat as if typed whole; Backspace over the "/" or
Esc closes it, and the prompt stands as it was, the cursor after it. It is drawn below the line and cleared in place
(relative cursor moves only), so opening and closing it leaves nothing in the terminal's history; it starts nothing
and asks no model. A space after the name gives the line to the console's own line input, for what the command takes.
A console without VT sequences keeps the list printed at once.

Used only when the chat's input is this process's own Windows console; anywhere else (a pipe, a file, the tests'
scripted input, another system) the chat reads lines as before: "/" with Enter lists the commands, and a menu is a
numbered list answered with a line. Standard library only (ctypes, msvcrt).
"""

from __future__ import annotations

import os
import shutil
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, TextIO

Key = Any                        # a character (str), or (prefix, code) for a key with no character, as getwch gives

# The keys with no character that getwch gives as "\xe0" or "\x00" and a code, by their virtual-key codes; the arrows,
# Home, End, Insert, Delete, Page Up and Down, and F1 to F10 (F7: the console's history). Any other is not given back.
EXTENDED = {"H": 0x26, "P": 0x28, "K": 0x25, "M": 0x27, "G": 0x24, "O": 0x23, "R": 0x2D, "S": 0x2E, "I": 0x21,
            "Q": 0x22, **{chr(ord(";") + n): 0x70 + n for n in range(10)}}
# Characters whose keys the console's line input reads by their virtual-key codes.
CONTROL = {"\r": 0x0D, "\x08": 0x08, "\t": 0x09, "\x1b": 0x1B}
CTRL_C = "\x03"
UP, DOWN, HOME, END, PAGE_UP, PAGE_DOWN = (("\xe0", code) for code in "HPGOIQ")
ENTER, ESCAPE = "\r", "\x1b"
MOVES = {"H": "up", "P": "down", "G": "home", "O": "end", "I": "page up", "Q": "page down"}


class WindowsConsole:
    """This process's Windows console: its input one key at a time, the keys already waiting, keys given back; and
    whether its screen takes VT sequences (`vt`, switched on here when the console allows it)."""

    def __init__(self) -> None:
        import ctypes
        import msvcrt
        from ctypes import wintypes

        class KeyEvent(ctypes.Structure):
            _fields_ = [("bKeyDown", wintypes.BOOL), ("wRepeatCount", wintypes.WORD),
                        ("wVirtualKeyCode", wintypes.WORD), ("wVirtualScanCode", wintypes.WORD),
                        ("uChar", wintypes.WCHAR), ("dwControlKeyState", wintypes.DWORD)]

        class InputRecord(ctypes.Structure):
            _fields_ = [("EventType", wintypes.WORD), ("Event", KeyEvent)]

        self._ctypes, self._msvcrt, self._key_event, self._record = ctypes, msvcrt, KeyEvent, InputRecord
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._kernel32.GetStdHandle.restype = wintypes.HANDLE
        self._kernel32.WriteConsoleInputW.argtypes = [wintypes.HANDLE, ctypes.POINTER(InputRecord), wintypes.DWORD,
                                                      ctypes.POINTER(wintypes.DWORD)]
        self._kernel32.WriteConsoleInputW.restype = wintypes.BOOL
        self._user32.MapVirtualKeyW.restype = wintypes.UINT
        self._handle = self._kernel32.GetStdHandle(-10)                         # STD_INPUT_HANDLE
        self.vt = self._switch_vt_on()

    def _switch_vt_on(self) -> bool:
        """VT sequences on this console's screen (ENABLE_VIRTUAL_TERMINAL_PROCESSING); False when output goes
        elsewhere or the console refuses them (a menu is then drawn anew instead of in place)."""
        from ctypes import wintypes
        screen = self._kernel32.GetStdHandle(-11)                               # STD_OUTPUT_HANDLE
        mode = wintypes.DWORD()
        if not self._kernel32.GetConsoleMode(screen, self._ctypes.byref(mode)):
            return False
        return bool(mode.value & 0x0004 or self._kernel32.SetConsoleMode(screen, mode.value | 0x0004))

    def key(self) -> Key:
        char = self._msvcrt.getwch()
        if char in ("\x00", "\xe0"):
            return char, self._msvcrt.getwch()
        return char

    def pending(self) -> list[Key]:
        """The keys already typed after the one read (a paste, or typing ahead), in their order."""
        found = []
        while self._msvcrt.kbhit():
            found.append(self.key())
        return found

    def give_back(self, keys: Sequence[Key]) -> None:
        """The keys, put back into the console's input in their order (each pressed and released)."""
        records = []
        for key in keys:
            if isinstance(key, tuple):
                prefix, code = key
                if code not in EXTENDED:
                    continue                                                    # a key the line input has no use for
                vk, char, state = EXTENDED[code], "\0", 0x0100 if prefix == "\xe0" else 0   # ENHANCED_KEY
            else:
                vk, char, state = CONTROL.get(key, 0), key, 0
            scan = self._user32.MapVirtualKeyW(vk, 0) if vk else 0
            for down in (True, False):
                records.append(self._record(0x0001, self._key_event(down, 1, vk, scan, char, state)))   # KEY_EVENT
        if not records:
            return
        array = (self._record * len(records))(*records)
        written = self._ctypes.c_ulong()
        if not self._kernel32.WriteConsoleInputW(self._handle, array, len(records), self._ctypes.byref(written)):
            raise OSError(self._ctypes.get_last_error(), "the console did not take the keys back")

    @staticmethod
    def size() -> tuple[int, int]:
        found = shutil.get_terminal_size((100, 30))
        return found.columns, found.lines


def console_for(stream: TextIO) -> WindowsConsole | None:
    """A WindowsConsole when `stream` is this process's input and that input is a Windows console; else None (then
    lines are read as before)."""
    if os.name != "nt" or stream is not sys.stdin:
        return None
    try:
        if not stream.isatty():
            return None
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetStdHandle.restype = wintypes.HANDLE
        mode = wintypes.DWORD()
        if not kernel32.GetConsoleMode(kernel32.GetStdHandle(-10), ctypes.byref(mode)):
            return None                                                         # a terminal that is not a console
        return WindowsConsole()
    except (OSError, ValueError, ImportError, AttributeError):
        return None


def read_line(console: Any, prompt: str, out: TextIO, readline: Callable[[], str],
              on_slash: Callable[[], None] | None, menu: Slash | None = None) -> str:
    """One line from the console, as `readline` (the console's own line input) returns it, "" at the end. Its first
    key is read alone: "/" with nothing typed after it opens `menu` (where the console takes VT sequences), which
    gives the line chosen, or closes with the prompt as it was (the first key is then read again); without a menu it
    calls `on_slash` (the list), under which the prompt is shown again. Any other first key, and any typed after it,
    go back to the console, so that the line reads as typed."""
    out.write(prompt)
    out.flush()
    while True:
        try:
            first = console.key()
        except EOFError:
            return ""
        if first == CTRL_C:
            raise KeyboardInterrupt
        rest = console.pending()
        if first == "/" and not rest and menu is not None and getattr(console, "vt", False):
            found = menu.run(console, out, prompt.rsplit("\n", 1)[-1])
            if found is None:
                continue                                    # closed: the prompt as it was; its first key again
            if isinstance(found, Handover):
                console.give_back(list(found.text))
                return readline()
            return found + "\n"
        if first == "/" and not rest and on_slash is not None:
            out.write("/\n")
            on_slash()
            out.write(prompt)
            out.flush()
        console.give_back([first, *rest])
        return readline()


# --- the passing command menu at "/" (the owner's word of 2026-11-24) -------------------------------------------------
@dataclass(frozen=True)
class Entry:
    """One command of the "/" menu: its English name (typed after "/"), every word that names it as `match` folds it
    (the name and its older words), and its one line of description in the user's language."""
    name: str
    words: tuple[str, ...]
    about: str


@dataclass(frozen=True)
class Handover:
    """The line so far, given to the console's own line input (a space after a name: what the command takes)."""
    text: str


BACKSPACE, TAB = "\x08", "\t"
ROWS = 8                                     # commands shown at a time
SEPARATORS = (" ", ":")                      # after a name: what the command takes follows, typed in the line input


class Slash:
    """The passing menu at "/": `entries` A to Z; `match` folds what is typed and each entry's words alike (case,
    Turkish letters); `hint` is its keys' line and `none` says that nothing starts with what was typed ({typed});
    `color` marks the chosen line in reverse video too (never needed: "›" marks it)."""

    def __init__(self, entries: Sequence[Entry], match: Callable[[str], str], hint: str, none: str,
                 color: bool = True) -> None:
        self.entries = sorted(entries, key=lambda entry: entry.name)
        self.match, self.hint, self.none, self.color = match, hint, none, color

    def found(self, typed: str) -> list[Entry]:
        """The entries whose English name starts with `typed`, A to Z; when none does, those an older word of which
        does ("/kul" finds /usage by kullanım), so that an older word never crowds the English names out."""
        part = self.match(typed)
        named = [entry for entry in self.entries if self.match(entry.name).startswith(part)]
        return named or [entry for entry in self.entries if any(word.startswith(part) for word in entry.words)]

    def exact(self, typed: str) -> Entry | None:
        part = self.match(typed)
        return next((entry for entry in self.entries if part in entry.words), None)

    def lines(self, typed: str, found: Sequence[Entry], at: int, columns: int, rows: int) -> list[str]:
        """The menu's lines: a window of at most ROWS commands around the chosen one ("›"), each one line cut to the
        screen's width, then the keys' line with where the window stands."""
        width = max(20, columns - 1)
        if not found:
            return [cut(self.none.format(typed=f"/{typed}"), width)]
        room = max(3, min(ROWS, rows - 3))
        top = min(max(0, at - room // 2), max(0, len(found) - room))
        shown = found[top:top + room]
        name = max(len(entry.name) for entry in self.entries) + 1
        lines = []
        for number, entry in enumerate(shown, top):
            line = cut(f"{'›' if number == at else ' '} {'/' + entry.name:<{name}}  {entry.about}", width)
            if number == at and self.color:
                line = f"\x1b[7m{line}\x1b[27m"
            lines.append(line)
        place = f"{top + 1}-{top + len(shown)}/{len(found)}" if len(found) > len(shown) else f"{len(found)}"
        return [*lines, cut(f"  {place} · {self.hint}", width)]

    def run(self, console: Any, out: TextIO, prompt: str) -> str | Handover | None:
        """The menu, from the "/" just typed after `prompt` (the input line's own text): the line to run on Enter,
        a Handover when a separator follows the name, or None when it closes (Backspace over the "/", Esc, the end
        of the input), the line then as `prompt` alone, the cursor after it and nothing below it."""
        typed, at, moved = "", 0, False
        size = getattr(console, "size", None)

        def draw() -> None:
            columns, rows = size() if callable(size) else (100, 30)
            lines = self.lines(typed, found, at, columns, rows)
            out.write("\x1b[?25l\r\x1b[2K" + prompt + "/" + typed)
            for line in lines:                             # each line below; at the screen's foot it scrolls once
                out.write("\n\r\x1b[2K" + line)
            out.write(f"\x1b[J\x1b[{len(lines)}A\x1b[{len(prompt) + len(typed) + 2}G\x1b[?25h")
            out.flush()

        def close(line: str) -> None:
            out.write("\r\x1b[2K" + line + "\x1b[J")      # the input line as `line`; everything below it cleared
            out.flush()

        found = self.found(typed)
        draw()
        while True:
            try:
                key = console.key()
            except EOFError:
                close(prompt)
                return None
            if key == CTRL_C:
                close(prompt + "/" + typed)
                out.write("\n")
                raise KeyboardInterrupt
            action = move(key)
            if key == ESCAPE or (key == BACKSPACE and not typed):
                close(prompt)                              # the menu gone, the prompt as it was
                return None
            if key == BACKSPACE:
                typed, moved = typed[:-1], False
                found, at = self.found(typed), 0
            elif key == TAB and found:
                typed, moved = found[at].name, False
                found = self.found(typed)
                at = next((n for n, entry in enumerate(found) if entry.name == typed), 0)
            elif action == "enter":
                chosen = self.choice(typed, found, at, moved)
                if chosen is not None:
                    close(prompt + chosen)
                    out.write("\n")
                    out.flush()
                    return chosen
                typed = found[at].name                     # several start so: completed first, run on the next Enter
                found = self.found(typed)
                at = next((n for n, entry in enumerate(found) if entry.name == typed), 0)
            elif action in ("up", "down", "home", "end", "page up", "page down") and found:
                step = {"up": -1, "down": 1, "page up": -ROWS, "page down": ROWS}.get(action)
                at = (0 if action == "home" else len(found) - 1 if action == "end" else
                      min(max(0, at + step), len(found) - 1))
                moved = True
            elif isinstance(key, str) and key in SEPARATORS:
                close(prompt)                              # the line input writes it again, as it goes on
                return Handover("/" + typed + key)
            elif isinstance(key, str) and key.isprintable() and len(key) == 1:
                typed, moved = typed + key, False
                found, at = self.found(typed), 0
            else:
                continue                                   # a key the menu has no use for
            draw()

    def choice(self, typed: str, found: Sequence[Entry], at: int, moved: bool) -> str | None:
        """What Enter runs: "/" alone (the whole list, as before); a name or older word typed whole, as typed; the
        line chosen with ↑↓, or the only one that starts so, by its name; what was typed when nothing starts so (the
        chat says it is unknown, and sends nothing). None: several start so and none was chosen, so it is completed
        first, and nothing runs that was not seen whole."""
        if not typed and not moved:
            return "/"
        if self.exact(typed) is not None or not found:
            return "/" + typed
        if moved or len(found) == 1:
            return "/" + found[at].name
        return None


def cut(line: str, width: int) -> str:
    """One screen line: cut with "…" so that it never wraps."""
    return line if len(line) <= width else line[:width - 1] + "…"


@dataclass(frozen=True)
class Item:
    """One line of a menu: its text; whether it can be chosen, and why not (`note`, shown after it, also for one
    that can); whether it is the current choice (✓); `opens`: a passive line (shown as one that cannot be chosen)
    whose Enter still opens it, for its help (the owner's word of 2026-11-26: /models' providers not installed)."""
    text: str
    enabled: bool = True
    note: str = ""
    chosen: bool = False
    opens: bool = False


def move(key: Key) -> str | None:
    """What a key does in a menu: "up", "down", "home", "end", "page up", "page down", "enter", "escape", "interrupt",
    or None for any other."""
    if isinstance(key, tuple):
        return MOVES.get(key[1])
    return {"\r": "enter", "\n": "enter", ESCAPE: "escape", CTRL_C: "interrupt"}.get(key)


def frame(title: str, items: Sequence[Item], at: int, hint: str, columns: int, rows: int) -> list[str]:
    """The menu's lines: its title, the items that fit (a window around the one at `at`, with how many are above and
    below), and the hint; each cut to the screen's width, so that every item is one line."""
    room = max(3, rows - 4)
    top = min(max(0, at - room // 2), max(0, len(items) - room))
    shown = items[top:top + room]
    lines = [title]
    if top:
        lines.append(f"     ↑ {top}")
    for number, item in enumerate(shown, top):
        mark = "›" if number == at else " "
        tick = "✓" if item.chosen else " "
        note = f"  — {item.note}" if item.note else ""
        text = f"  {mark} {tick} {item.text}{note}" if item.enabled else f"  {mark} {tick} ({item.text}){note}"
        lines.append(text)
    below = len(items) - top - len(shown)
    if below > 0:
        lines.append(f"     ↓ {below}")
    lines.append(hint)
    width = max(20, columns - 1)
    return [line if len(line) <= width else line[:width - 1] + "…" for line in lines]


def pick(console: Any, out: TextIO, title: str, items: Sequence[Item], hint: str, start: int = 0) -> int | None:
    """A menu chosen with the keys: the item's index on Enter (one that can be chosen), None on Esc or at the end of
    the input. ↑ and ↓ move the highlight only, and go round: ↑ on the first item to the last, ↓ on the last to the
    first (the owner's word of 2026-11-25; the window of a long menu follows); Home, End, Page Up and Page Down stop
    at the ends. An item that cannot be chosen is highlighted like any other, its reason shown. Drawn in place where
    the console takes VT sequences, else drawn anew after each key; cleared when it closes. Every menu of the chat's
    goes through here: /models' tools, accounts, models, roles and efforts, and an ACP session's."""
    if not items:
        return None
    at = min(max(0, start), len(items) - 1)
    in_place = getattr(console, "vt", False)
    size = getattr(console, "size", None)
    drawn = 0

    def draw() -> None:
        nonlocal drawn
        columns, rows = size() if callable(size) else (100, 30)
        lines = frame(title, items, at, hint, columns, rows)
        if drawn and in_place:
            out.write(f"\x1b[{drawn}F\x1b[J")
        out.write("\n".join(lines) + "\n")
        out.flush()
        drawn = len(lines)

    if in_place:
        out.write("\x1b[?25l")                                                  # no blinking cursor over the menu
    try:
        draw()
        while True:
            try:
                key = console.key()
            except EOFError:
                return None
            action = move(key)
            if action == "interrupt":
                raise KeyboardInterrupt
            if action == "escape":
                return None
            if action == "enter":
                if items[at].enabled or items[at].opens:      # a passive line that opens: its help
                    return at
                continue
            if action in ("up", "down"):
                at = (at + (1 if action == "down" else -1)) % len(items)         # round the ends
                draw()
            elif action in ("home", "end", "page up", "page down"):
                step = {"page up": -10, "page down": 10}.get(action)
                at = (0 if action == "home" else len(items) - 1 if action == "end" else
                      min(max(0, at + step), len(items) - 1))
                draw()
    finally:
        if in_place:
            if drawn:
                out.write(f"\x1b[{drawn}F\x1b[J")
            out.write("\x1b[?25h")
            out.flush()
