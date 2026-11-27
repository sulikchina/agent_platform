"""The waiting line and a message's time (outside the roadmap: a proposal; docs/local-tasks.md, section 11).

The owner's request of 2026-11-24. From the moment a message is sent, the selected model and the time passed stand on
one terminal line ("opus · Yanıt bekleniyor · 00:04"), drawn again in place by a thread of its own, until the answer
is complete on the screen. A connection that streams the answer's text shows it as it comes: the line is cleared
before each piece (`pause`) and drawn again only at a line's start after a quiet moment (`resume`), so a piece of the
answer or a permission question is never drawn over. After the answer, an error or Ctrl+C it is cleared for good
(`stop`). Nothing is drawn where the chat does not write to a terminal (a pipe, a file, the tests' scripted input).

The time is the monotonic clock's, from the send to the answer complete on the screen: the chat writes it once into
the message's turn record. "End-to-end output tokens/s" is the output the provider reported for every model request
the message made, over that whole time; with no reported output, or no valid time, there is none. A time is never
taken from two records' timestamps. Standard library only.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import Any, TextIO

CLOCK: Any = time.monotonic        # the monotonic clock (the tests replace it)
INTERVAL = 0.5                     # seconds between two draws of the line
QUIET = 1.5                        # seconds with nothing written before the line is drawn again after a pause

TEXT: dict[str, dict[str, str]] = {
    "waiting": {"en": "Waiting for the answer", "tr": "Yanıt bekleniyor", "ru": "Ожидание ответа"},
    "took": {"en": "took {seconds} s", "tr": "süre {seconds} sn", "ru": "время {seconds} с"},
    "rate": {"en": "end-to-end output tokens/s = {output} / {seconds} s = {rate}",
             "tr": "uçtan uca çıktı tokenı/sn = {output} / {seconds} sn = {rate}",
             "ru": "сквозные выходные токены/с = {output} / {seconds} с = {rate}"},
    "no_output": {"en": "output tokens not reported: no tokens/s", "tr": "çıktı tokenı bildirilmedi: token/sn yok",
                  "ru": "выходные токены не сообщены: токены/с нет"},
    "requests": {"en": "model requests: {n}", "tr": "model isteği: {n}", "ru": "запросов к модели: {n}"},
    "waited": {"en": "of it, {seconds} s waiting for your answers to permission questions",
               "tr": "bunun {seconds} sn'si izin sorularına yanıtınızı bekledi",
               "ru": "из них {seconds} с ожидания ваших ответов на запросы разрешений"},
}


def clock_text(seconds: float) -> str:
    """The time passed as the waiting line shows it: 00:04, 01:05, 1:02:03."""
    whole = int(max(0.0, seconds))
    hours, rest = divmod(whole, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


def number(value: int | float, language: str) -> str:
    """A count as the language writes it (12,345 / 12.345 / 12 345), a time or a rate with one decimal (21.3 / 21,3)."""
    text = f"{value:,}" if isinstance(value, int) else f"{value:,.1f}"
    if language == "tr":
        return text.translate(str.maketrans({",": ".", ".": ","}))
    if language == "ru":
        return text.translate(str.maketrans({",": " ", ".": ","}))
    return text


def is_count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def is_time(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0


def per_second(output: Any, seconds: Any) -> float | None:
    """Output tokens per second over the whole time, or None without a reported count or a valid time."""
    return output / seconds if is_count(output) and is_time(seconds) else None


def rate_text(output: Any, seconds: Any, language: str) -> str | None:
    """"end-to-end output tokens/s = 468 / 21.3 s = 22.0", or None when there is no rate."""
    rate = per_second(output, seconds)
    if rate is None:
        return None
    return TEXT["rate"][language].format(output=number(output, language), seconds=number(float(seconds), language),
                                         rate=number(rate, language))


def took_text(language: str, seconds: Any, output: Any, requests: Any = None, waited: Any = None) -> str:
    """A measured message's time, its end-to-end output tokens/s (or why there is none), how many model requests it
    made when reported, and how much of the time waited for the user's answers to permission questions."""
    parts = [TEXT["took"][language].format(seconds=number(float(seconds), language))]
    if is_time(waited):
        parts[0] += f" ({TEXT['waited'][language].format(seconds=number(float(waited), language))})"
    parts.append(rate_text(output, seconds, language) or TEXT["no_output"][language])
    if is_count(requests):
        parts.append(TEXT["requests"][language].format(n=number(requests, language)))
    return " · ".join(parts)


def thread_ticker(waiting: Waiting) -> Callable[[], None]:
    """A thread that draws the line again every INTERVAL seconds; the function it gives back ends it."""
    done = threading.Event()

    def loop() -> None:
        while not done.wait(INTERVAL):
            waiting.tick()

    thread = threading.Thread(target=loop, name="waiting-line", daemon=True)
    thread.start()

    def end() -> None:
        done.set()
        if thread is not threading.current_thread():
            thread.join(timeout=2)

    return end


TICKER: Any = thread_ticker        # how the line is drawn again (the tests tick by hand)


class Waiting:
    """One message's waiting line and time: `start` at the send, `pause` before anything else is written, `resume`
    after it, `stop` once the answer is on the screen (or after an error or Ctrl+C), which gives the seconds passed."""

    def __init__(self, out: TextIO, label: str, language: str, live: bool, width: int = 100) -> None:
        self.out, self.label, self.language, self.live, self.width = out, label, language, live, width
        self.lock = threading.Lock()
        self.started: float | None = None
        self.ended: float | None = None
        self.shown = 0                       # the characters the line holds on the screen now (0: none)
        self.held = False                    # something else is being written: nothing is drawn
        self.at_start = True                 # the cursor at a line's start, where the line may stand
        self.quiet_since: float | None = None
        self.end_ticker: Callable[[], None] | None = None

    def start(self) -> Waiting:
        self.started = CLOCK()
        if self.live:
            with self.lock:
                self._draw(self.started)
            self.end_ticker = TICKER(self)
        return self

    @property
    def elapsed(self) -> float:
        if self.started is None:
            return 0.0
        return (self.ended if self.ended is not None else CLOCK()) - self.started

    def tick(self) -> None:
        """Drawn again with the time now, unless something else is written, the cursor is not at a line's start, or
        something was written less than QUIET seconds ago."""
        if not self.live:
            return
        with self.lock:
            if self.ended is not None or self.held or not self.at_start or self.started is None:
                return
            now = CLOCK()
            if self.quiet_since is not None and now - self.quiet_since < QUIET:
                return
            self._draw(now)

    def pause(self) -> None:
        """Before anything else is written: the line cleared, and not drawn again until `resume`."""
        with self.lock:
            self.held = True
            self._clear()

    def resume(self, at_line_start: bool) -> None:
        """After something was written: drawn again once quiet, where the cursor is at a line's start."""
        with self.lock:
            self.held = False
            self.at_start = at_line_start
            self.quiet_since = CLOCK()

    def stop(self) -> float:
        """The line cleared for good; the seconds from the send to now (the first stop's, however often called)."""
        with self.lock:
            if self.ended is None and self.started is not None:
                self.ended = CLOCK()
            self._clear()
        if self.end_ticker is not None:
            end, self.end_ticker = self.end_ticker, None
            end()
        return self.elapsed

    def _line(self, now: float) -> str:
        """The model, the words and the time, on one line that never wraps: in a narrow terminal the words go
        first, then the model's name is cut ("…"); the time always stays (the owner's word of 2026-11-24)."""
        clock = clock_text(now - (self.started or now))
        room = max(20, self.width - 1)
        line = f"{self.label} · {TEXT['waiting'][self.language]} · {clock}"
        if len(line) <= room:
            return line
        if len(f"{self.label} · {clock}") <= room:
            return f"{self.label} · {clock}"
        return f"{self.label[:max(1, room - len(clock) - 4)]}… · {clock}"

    def _draw(self, now: float) -> None:
        line = self._line(now)
        pad = max(0, self.shown - len(line))
        self.out.write("\r" + line + " " * pad)
        self.out.flush()
        self.shown = len(line) + pad

    def _clear(self) -> None:
        if self.shown:
            self.out.write("\r" + " " * self.shown + "\r")
            self.out.flush()
            self.shown = 0
