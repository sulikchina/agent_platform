"""The task flow's chat (outside the roadmap: a proposal; docs/local-tasks.md, section 11): one terminal session that
stays open, where you talk in plain messages instead of typing a command for each.

    .venv\\Scripts\\python.exe integrations\\local_chat.py --dir C:\\work\\myproject

- **A message is a question by default.** It goes through the read-only door (integrations/local_accounts.py, with
  its protections: the offered tools only, Codex only with its own flag, a folder holding dotenv files refused) to
  the project's writer (its coder choice), in the project's "chat" conversation; nothing is written. Only the answer
  is shown: the door's account, session, counts and notes stay out of the way (`usage` shows the counts). When the
  answer ends with a proposal (a line `TASK: ...`), the chat asks before starting it.
- **A task starts only from "task: ..." ("görev: ...") or a proposal you accept**, one at a time. Its progress shows
  in short lines as it happens (preparing, writing, the tests, the review, the outcome); what needs you is shown in
  full: an approval it waits for, an error, a quota or fee stop, a call whose outcome is not known. Status, continue,
  approve, reject, usage, result, the roles and the project's settings are plain words, English or Turkish, with or
  without Turkish letters and capitals (help lists them); there are no flags to type.
- **The task flow's own commands do the work** (local_tasks.main): the same engine, gates, approvals, sandbox, Lite
  tests and records.
- **Everything is kept** in agent-platform's local data folder (chats/<project>.json and .jsonl, outside every
  repository): the project's current task and the transcript. Opening the chat again shows where things stand; it
  never moves a task on by itself, and a call whose outcome is not known is never sent again (the engine's rule).
"""

from __future__ import annotations

import argparse
import contextlib
import importlib
import io
import json
import os
import re
import sys
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any, TextIO

if __package__ in (None, ""):          # run as a script (integrations\local_chat.py): agent-platform/ on the path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from integrations import local_accounts, local_tasks  # noqa: E402
from integrations.lai_package import PACKAGE_VARIABLE, TASKS, NotEnabled, contract_problems, load_api  # noqa: E402
from integrations.local_accounts import printable  # noqa: E402
from integrations.local_projects import ProjectError, Projects, data_home, now, read_json, write_json  # noqa: E402

CHAT = "chat"                        # the package's conversation of the chat's questions, per project folder
FINAL = ("completed", "not_completed")
TASK_ID = r"t\d{8}-\d{4}-[0-9a-f]{4}"
TASK_STARTED = re.compile(rf"^task ({TASK_ID}): a clone of commit", re.M)
# What the task flow's own commands print (local_tasks.Flow.show_task, unsettled_lines), read back for the short view.
SHOWN = re.compile(rf"^task ({TASK_ID}): (\w+)(?: \((\w+): (.*)\))?$", re.M)
PAUSE = re.compile(r"^  waits for your decision, pause ([0-9a-f]+): (.*)$", re.M)
CUT = re.compile(r"^  (the \w+'s (?:earlier )?call to .*? was cut short: .*)\n    (.+)$", re.M)
CLI_ONLY = re.compile(r"^(?:    approve: |    reject:  |  next: )")        # a terminal's commands: the chat has words
STEP = re.compile(rf"^{TASK_ID}-(code|fix\d+)-\w-.*-(\d+)-[0-9a-f]{{6}}r?$")   # local_run.ProviderModel.request_id
PROPOSAL = re.compile(r"^\s*TASK:\s*(.+?)\s*$", re.M)
ASK_NOTE = ("\n\n(Asked in agent-platform's chat. Answer it; you may read the project but change nothing. If the user "
            "asks for a change to the project's files, end with one line `TASK: <the change, in one sentence>`: only "
            "a proposal, which the user may start as a coding task.)")
WHO = {"you": "you", "answer": "writer", "flow": "chat"}      # the transcript's names, as the chat shows them
OLD_LIMIT = 4000                     # what a transcript kept of a message before 0.2.0rc3
LISTED = 40                          # `geçmiş` lists the newest messages; a number opens any
ROLE_NAMES = {"coder": "writer", "reviewer": "reviewer"}
REFRESH = ("yenile", "refresh")
YES, NO = ("yes", "y", "evet", "e"), ("no", "n", "hayir", "h")
# A sign-in the package uses (local_ai_accounts' USABLE_MODES, 0.4.2): the rest are not signed in, refused or unknown.
USABLE = ("chatgpt", "subscription", "grok", "login", "free")
MODES = ('  A question gets an answer and changes nothing. "task: <what to change>" makes the change in a copy of your '
         'last commit, then tests and reviews it. "/" lists everything you can do.')
CHAT_GROUP, SETTINGS_GROUP = "Chat and tasks", "Accounts and project settings"
GROUPS = (CHAT_GROUP, SETTINGS_GROUP)
TASKS_SCRIPT = Path(local_tasks.__file__).resolve()
AP_SCRIPT = Path(__file__).resolve().with_name("ap.py")


@dataclass(frozen=True)
class Command:
    """One thing the chat does, or shows how to do in a terminal. The `/` menu, help and what a typed line does all
    read COMMANDS, so they cannot disagree. A command with `run` is the chat's (its method); one without is the
    terminal's, and `terminal` holds its command lines: (program, *arguments), program "tasks" (local_tasks.py),
    "package" (local-ai-accounts' own command line) or "ap"; {dir}, {profile} and {task} are filled in, <...> is the
    user's to choose."""
    key: str
    group: str
    shown: str                                   # how it is typed, as the menu shows it
    text: str                                    # what it does
    names: tuple[str, ...] = ()                  # its words, as fold() leaves them; each works after "/" too
    run: str | None = None
    takes: str = ""                              # "" | "text" (`word: text`) | "note" (`word[: note]`) |
    model: bool = False                          # "number" (`word [n]`) | "refresh" (`word [yenile]`)
    terminal: tuple[tuple[str, ...], ...] = ()


def _package(*args: str) -> tuple[str, ...]:
    return ("package", "--profile", "{profile}", *args)


def _tasks(*args: str) -> tuple[str, ...]:
    return ("tasks", *args)


# What the chat and the platform can do, by what is typed (the words fold()ed). Each terminal command line is one the
# command line's own parser accepts (tests/test_local_chat_menu.py); nothing here is a promise of a command not built.
COMMANDS = (
    Command("question", CHAT_GROUP, "<any other message>", "a question: the writer reads the project and answers; "
            "nothing changes", run="ask", model=True),
    Command("task", CHAT_GROUP, "task: <what to change>", "start a change, made in a copy of your last commit, then "
            "tested and reviewed; one at a time (görev: ...)", ("task", "gorev"), "start", "text", True),
    Command("status", CHAT_GROUP, "status", "where the current task stands (durum)", ("status", "durum"), "status"),
    Command("continue", CHAT_GROUP, "continue", "go on from where the task stopped; a call whose outcome is not known "
            "is never sent again (devam)", ("continue", "devam"), "go_on", model=True),
    Command("approve", CHAT_GROUP, "approve[: note]", "allow the step the task waits at (onayla)",
            ("approve", "onayla"), "approve", "note", True),
    Command("reject", CHAT_GROUP, "reject[: why]", "refuse the step the task waits at; the writer is told why "
            "(reddet)", ("reject", "reddet"), "reject", "note", True),
    Command("usage", CHAT_GROUP, "usage", "what the questions and the task used, from the records (kullanım)",
            ("usage", "kullanim"), "usage"),
    Command("history", CHAT_GROUP, "history [number]", "the messages by number, or one whole (geçmiş, geçmiş 3)",
            ("history", "gecmis"), "history", "number"),
    Command("result", CHAT_GROUP, "result", "the task's change, and the git commands that take it in (sonuç)",
            ("result", "sonuc"), "result"),
    Command("tasks", CHAT_GROUP, "tasks", "the project's tasks (görevler)", ("tasks", "gorevler"), "task_list"),
    Command("yes", CHAT_GROUP, "yes | no", "after a proposal: start it as a task, or not (evet | hayır)",
            (*YES, *NO), "answer"),
    Command("menu", CHAT_GROUP, "/ | help", "this list (yardım)", ("help", "yardim", "?"), "menu"),
    Command("quit", CHAT_GROUP, "quit", "leave; everything is kept (çık)", ("quit", "exit", "cik", "cikis"), "leave"),
    Command("accounts", SETTINGS_GROUP, "/hesaplar [yenile]", "the tools' sign-ins by profile, as last known; yenile "
            "checks the tools this project uses now, with their own status commands: no model call (accounts)",
            ("hesaplar", "accounts"), "accounts_view", "refresh"),
    Command("settings", SETTINGS_GROUP, "settings", "the project's writer, reviewer, tests, environment and limits "
            "(ayarlar)", ("settings", "ayarlar"), "settings"),
    Command("writer", SETTINGS_GROUP, "writer: provider:model[@profile]", "who writes from now on; the earlier choice "
            "is kept in the project's history (yazıcı:)", ("writer", "yazici", "coder"), "set_writer", "text"),
    Command("reviewer", SETTINGS_GROUP, "reviewer: provider:model[@profile]", "who reviews from now on "
            "(inceleyici:)", ("reviewer", "inceleyici"), "set_reviewer", "text"),
    Command("connect", SETTINGS_GROUP, "sign in to a tool", "the tool's own sign-in, in your browser (bağlan)",
            ("connect", "baglan"), terminal=(_package("--provider", "<tool>", "connect"),)),
    Command("disconnect", SETTINGS_GROUP, "sign out of a tool", "the tool's own sign-out, checked after",
            ("disconnect",), terminal=(_package("--provider", "<tool>", "disconnect"),)),
    Command("statement", SETTINGS_GROUP, "your paid-usage statement", "the first shows the sentence; only after you "
            "checked that setting of the account, the second states it (beyan)", ("statement", "beyan"),
            terminal=(_package("--provider", "<tool>", "confirm"),
                      _package("--provider", "<tool>", "confirm", "--i-checked"))),
    Command("models", SETTINGS_GROUP, "a tool's models", "each with its billing, read from the tool now; a priced one "
            "is never asked (modeller)", ("models", "modeller"),
            terminal=(_package("--provider", "<tool>", "models", "--refresh"),)),
    Command("alternatives", SETTINGS_GROUP, "alternative models", "used only after a used-up quota or a missing model, "
            "each checked by the gate (alternatifler)", ("alternatives", "alternatifler"),
            terminal=(_tasks("project", "set-role", "--dir", "{dir}", "--role", "coder", "--use", "<provider:model>",
                             "--alt", "<provider:model>", "--why", "<why>"),)),
    Command("select", SETTINGS_GROUP, "this task's writer or reviewer", "for the current task only, from its next "
            "call (seç)", ("select", "sec"),
            terminal=(_tasks("task", "select", "--dir", "{dir}", "--task", "{task}", "--role", "coder", "--use",
                             "<provider:model>", "--why", "<why>"),)),
    Command("tests", SETTINGS_GROUP, "the project's own test command (Lite)", "instead of pytest; the second goes "
            "back to pytest (testler)", ("tests", "testler"),
            terminal=(_tasks("project", "set-tests", "--dir", "{dir}", "--command", "<command>", "--test-cwd",
                             "<folder>"), _tasks("project", "set-tests", "--dir", "{dir}", "--pytest"))),
    Command("environment", SETTINGS_GROUP, "the test environment (Lite)", "an image already on this computer that you "
            "approve, never pulled or built; the second goes back to the default (ortam)", ("environment", "ortam"),
            terminal=(_tasks("project", "set-environment", "--dir", "{dir}", "--image", "<image>", "--why", "<why>"),
                      _tasks("project", "set-environment", "--dir", "{dir}", "--default"))),
    Command("try-tests", SETTINGS_GROUP, "try the tests once", "as a task would run them, with no model (dene)",
            ("try-tests", "dene"), terminal=(_tasks("project", "try-tests", "--dir", "{dir}"),)),
    Command("limits", SETTINGS_GROUP, "limits", "fix rounds, model calls, minutes and turns (limitler)",
            ("limits", "limitler"),
            terminal=(_tasks("project", "set-limits", "--dir", "{dir}", "--max-requests", "<n>", "--why", "<why>"),)),
    Command("settle", SETTINGS_GROUP, "settle a call cut short", "after looking at the tool's own record; the chat "
            "shows the exact command when it happens (çöz)", ("settle", "coz"),
            terminal=(_package("ops", "--resolve", "<op>", "--as", "<answered|not-answered>"),)),
    Command("check", SETTINGS_GROUP, "the install's check", "the pinned packages, local-ai-accounts and the task "
            "flow's modules (kontrol)", ("check", "kontrol"), terminal=(_tasks("check"),)),
    Command("ap", SETTINGS_GROUP, "the short command ap", "once: `ap chat` in every new terminal; the second takes it "
            "back (kurulum)", ("setup", "kurulum"), terminal=(("ap", "setup"), ("ap", "setup", "--remove"))),
)
BY_NAME = {name: command for command in COMMANDS for name in command.names}
SHOWN_WIDTH = max(len(command.shown) for command in COMMANDS)
FREE_TEXT = ("<command>", "<why>")          # shown in quotes: what replaces them holds spaces


def account_state(code: int | None, data: Any) -> str:
    """What the package's own status query (`status --json`) says of one tool in one profile, in a few words:
    connected (with the masked e-mail address, or "no sign-in, free models only"), not verified (signed in, but the
    gate does not yet count paid usage as ruled out), not signed in, blocked, or unknown."""
    if not isinstance(data, Mapping):
        return "unknown: the status query gave no answer"
    if data.get("error"):
        return f"unknown: the status query failed ({printable(data['error'])})"
    if data.get("supported") is False or data.get("blocked"):
        return f"blocked: {printable(data.get('reason') or 'by local-ai-accounts')}"
    account = data.get("account") if isinstance(data.get("account"), Mapping) else {}
    mode, email, plan = account.get("mode"), account.get("email"), account.get("plan")
    paid = (data.get("paid_usage") or {}).get("state") if isinstance(data.get("paid_usage"), Mapping) else None
    if mode in USABLE:
        who = ("no sign-in, free models only" if mode == "free" else
               printable(email) if email and email != "unknown" else "an account with no e-mail address shown")
        if paid is not None and str(paid).startswith("none"):
            return f"connected: {who}" + (f", plan {printable(plan)}" if plan and mode != "free" else "")
        return (f"not verified: {who}; paid usage beyond the plan: {printable(paid or 'not checked')} (until your "
                f"statement holds, calls are refused: /beyan)")
    if mode == "none":
        return "not signed in (/bağlan)"
    if mode in ("apikey", "other"):
        return f"blocked: a sign-in the package does not use ({printable(account.get('note') or mode)})"
    return f"unknown: {printable(account.get('note') or 'the tool did not say')}"


def package_status(chat: Chat, profile: str, provider: str) -> tuple[int | None, Any]:
    """The package's own safe status query, `status --json` (the tool's own status command: no model call, no
    usage record), as its command line prints it; it reads no credential file's contents."""
    package = chat.api.__name__.rpartition(".")[0]
    try:
        cli = importlib.import_module(f"{package}.cli") if package else None
    except ImportError:
        cli = None
    if cli is None or not callable(getattr(cli, "main", None)):
        return None, {"error": "local-ai-accounts' own command line is not here"}
    argv = [*(["--home", chat.args.home] if chat.args.home else []), "--profile", profile, "--provider", provider,
            "status", "--json"]
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli.main(argv, environ=chat.env)
    except (Exception, SystemExit) as exc:  # noqa: BLE001 - a check: what failed is shown, never raised
        return None, {"error": f"{type(exc).__name__}: {exc}"}
    try:
        return code, json.loads(out.getvalue())
    except ValueError:
        return code, {"error": (err.getvalue() or out.getvalue()).strip()[:200] or "no answer"}


STATUS_QUERY: Any = package_status       # the tests replace the package's status query with a stand-in


def fold(text: str) -> str:
    """Text as the words are matched: lower case, Turkish letters and accents as plain ones (görev -> gorev,
    KULLANIM -> kullanim, GEÇMİŞ -> gecmis)."""
    plain = unicodedata.normalize("NFKD", text.replace("ı", "i").replace("İ", "I"))
    return "".join(char for char in plain if not unicodedata.combining(char)).lower()


def choice_text(role: Mapping[str, Any]) -> str:
    return f"{role.get('provider')}:{role.get('model')}" if role.get("model") else str(role.get("provider"))


class Chat:
    def __init__(self, directory: Path, api: ModuleType, args: argparse.Namespace, env: Mapping[str, str],
                 home: Path, stdin: TextIO, out: TextIO) -> None:
        self.dir, self.api, self.args, self.env, self.home = directory, api, args, dict(env), home
        self.stdin, self.out = stdin, out
        self.key = api.project_key(directory)
        self.state_file = home / "chats" / f"{self.key}.json"
        self.transcript = home / "chats" / f"{self.key}.jsonl"
        found = read_json(self.state_file)
        self.state: dict[str, Any] = found if isinstance(found, dict) else {
            "schema": 1, "project": self.key, "path": str(directory), "task": None}
        self.proposal: str | None = None

    # --- the screen and the record -----------------------------------------------------------------------------------
    def say(self, *lines: str) -> None:
        for line in lines:
            print(line, file=self.out)
        self.out.flush()

    def read(self, prompt: str) -> str | None:
        self.out.write(prompt)
        self.out.flush()
        line = self.stdin.readline()
        # A byte order mark is no part of what was typed: Windows PowerShell puts one before text it pipes in.
        return None if line == "" else line.rstrip("\r\n").lstrip("﻿")

    def note(self, who: str, text: str) -> None:
        """One message into the transcript, whole ("full": since 0.2.0rc3; before, only the first 4,000 characters
        were kept)."""
        self.transcript.parent.mkdir(parents=True, exist_ok=True)
        with self.transcript.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps({"time": now(), "who": who, "text": text, "full": True}, ensure_ascii=False) + "\n")

    def save(self) -> None:
        self.state["updated"] = now()
        write_json(self.state_file, self.state)

    def entries(self) -> list[dict[str, Any]]:
        """The transcript's messages, oldest first, numbered from 1 by their place; a line that cannot be read stays
        in its place, with no text."""
        if not self.transcript.is_file():
            return []
        found = []
        for line in self.transcript.read_text(encoding="utf-8").splitlines():
            try:
                entry = json.loads(line)
            except ValueError:
                entry = None
            found.append(entry if isinstance(entry, dict) else {"who": "?", "text": None})
        return found

    @staticmethod
    def kept_note(entry: Mapping[str, Any]) -> str | None:
        """What a record lacks, said plainly; nothing is ever asked again to fill it in."""
        text = entry.get("text")
        if not isinstance(text, str) or not text:
            return "(no text was kept for this message)"
        if not entry.get("full") and len(text) >= OLD_LIMIT:
            return (f"(an older record: only its first {OLD_LIMIT:,} characters were kept; the rest was not saved, and "
                    f"it is not asked again)")
        return None

    def full(self, number: int, entry: Mapping[str, Any]) -> list[str]:
        """A message whole: its lines as they were, code blocks and blank lines kept."""
        head = f"#{number}  {str(entry.get('time'))[:16].replace('T', ' ')}  {WHO.get(str(entry.get('who')), '?')}:"
        text = entry.get("text")
        lines = [head, *printable(text).split("\n")] if isinstance(text, str) and text else [head]
        note = self.kept_note(entry)
        return [*lines, note] if note else lines

    def history(self, which: str | None = None) -> None:
        """`geçmiş` lists the messages by number; `geçmiş <number>` shows one whole. Read from the transcript only."""
        entries = self.entries()
        if not entries:
            self.say("nothing in this chat yet")
            return
        if which:
            if not which.isdigit() or not 1 <= int(which) <= len(entries):
                self.say(f"no message {which}: the messages are 1 to {len(entries)}")
                return
            self.say(*self.full(int(which), entries[int(which) - 1]))
            return
        first = max(1, len(entries) - LISTED + 1)
        if first > 1:
            self.say(f"  ({first - 1} older message(s): geçmiş <number> opens any of them)")
        for number in range(first, len(entries) + 1):
            entry = entries[number - 1]
            text = entry.get("text") if isinstance(entry.get("text"), str) else ""
            lines = printable(text).split("\n")
            more = f" … ({len(lines) - 1} more lines)" if len(lines) > 1 else ""
            short = "" if self.kept_note(entry) is None else " (incomplete)"
            self.say(f"{number:>4}  {str(entry.get('time'))[11:16]}  {WHO.get(str(entry.get('who')), '?')}: "
                     f"{lines[0][:90]}{more}{short}")
        self.say('  "geçmiş <number>" (history <number>) shows one message whole')

    def last_exchange(self) -> None:
        """On opening again: the last answer whole, after the question it answered."""
        entries = self.entries()
        answers = [n for n, entry in enumerate(entries) if entry.get("who") == "answer"]
        if not answers:
            return
        at = answers[-1]
        asked = next((n for n in range(at - 1, -1, -1) if entries[n].get("who") == "you"), None)
        self.say(f"  last time ({str(entries[at].get('time'))[:16].replace('T', ' ')}):")
        if asked is not None:
            self.say(f"  you: {printable(entries[asked].get('text') or '')}")
        self.say("  writer:", *self.full(at + 1, entries[at])[1:], "")
        self.say(f"  {len(entries)} messages are kept: geçmiş (history) lists them")

    def problems(self, text: str) -> None:
        """What a command said went wrong (a refusal, an error): always shown, in full."""
        for line in text.splitlines():
            if line.strip():
                self.say(f"! {line}")

    # --- the task flow's own commands, and the door: quietly; the chat shows what matters ----------------------------
    def tasks(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        common = ["--data", str(self.home), *(["--package", self.args.package] if self.args.package else []),
                  *(["--home", self.args.home] if self.args.home else [])]
        code = local_tasks.main([*common, *argv], environ=self.env, api=self.api, out=out, err=err)
        return code, out.getvalue(), err.getvalue()

    def door(self, *argv: str, profile: str) -> tuple[int, str, Any]:
        """The door's command: its exit code, what it printed, and the package's answer when it asked one."""
        buffer, answers = io.StringIO(), []
        common = [*(["--package", self.args.package] if self.args.package else []),
                  *(["--home", self.args.home] if self.args.home else []), "--profile", profile]
        code = local_accounts.main([*common, *argv], environ=self.env, api=self.api, out=buffer, err=buffer,
                                   on_answer=answers.append)
        return code, buffer.getvalue(), answers[-1] if answers else None

    def accounts(self, profile: str) -> Any:
        return self.api.LocalAccounts(home=Path(self.args.home) if self.args.home else None, profile=profile,
                                      environ=self.env)

    def project(self) -> dict[str, Any] | None:
        return Projects(self.home).load(self.key)

    def writer(self) -> dict[str, Any]:
        return ((self.project() or {}).get("roles") or {}).get("coder") or {}

    def task_status(self) -> str | None:
        task = self.state.get("task")
        if not task:
            return None
        record = read_json(Projects(self.home).runs(self.key) / task / "task.json")
        return record.get("status") if isinstance(record, dict) else None

    # --- a task's progress, as it happens, and its outcome ------------------------------------------------------------
    def progress(self, record: Mapping[str, Any], entry: Mapping[str, Any]) -> None:
        """A short line for what the running task does now; its stops are the outcome's (after the command)."""
        kind = entry.get("event")
        line: str | None = None
        if kind == "created":
            if record.get("task"):             # this chat's task from its first moment, even if the run is cut
                self.state["task"] = record["task"]
                self.save()
            line = f"task {record.get('task')}: preparing a copy of your last commit"
        elif kind == "model step" and entry.get("step") == "started":
            line = self.step_line(entry)
        elif kind == "tests started":
            line = "running the tests…"
        elif kind == "tests":
            code = entry.get("exit_code")
            line = "tests passed" if entry.get("passed") else (
                "tests did not pass" + (f" (exit code {code})" if code is not None else ""))
        elif kind == "review":
            line = "review: approved" if entry.get("verdict") == "approve" else (
                f"review: {str(entry.get('verdict')).replace('_', ' ')}")
        elif kind == "fix round":
            line = f"fix round {entry.get('round')}: " + "; ".join(str(b) for b in entry.get("because") or [])
        elif kind == "leftover containers" and entry.get("removed"):
            line = "removed leftover test containers: " + ", ".join(str(n) for n in entry["removed"])
        if line:
            self.say(f"  · {printable(line)}")

    @staticmethod
    def step_line(entry: Mapping[str, Any]) -> str:
        who = choice_text(entry)
        role = entry.get("role")
        if role == "reviewer":
            return f"reviewing ({who})…"
        if role == "helper":
            return "asking for a readable reply again…"
        found = STEP.match(str(entry.get("request_id") or ""))
        fixing = bool(found) and found[1].startswith("fix")
        turn = int(found[2]) if found else 1
        if turn <= 1:
            return f"fixing ({who})…" if fixing else f"writing the change ({who})…"
        return f"{'fixing' if fixing else 'writing'}, step {turn}…"

    def outcome(self, out: str, err: str, cut: bool = True) -> str | None:
        """Where the task stands after a command, in a line or two, and in full what needs the user: the approval it
        waits for, the reason it paused, a call cut short with the command that settles it (unless `cut` is False:
        shown already), a refusal or an error. The status, or None when the command showed no task."""
        self.problems(err)
        found = SHOWN.findall(out)
        if not found:
            return None
        task, status, _, message = found[-1]
        message = message or status
        if status == "completed":
            self.say('→ completed. "result" shows the change and how to take it in; "usage" what it used.')
        elif status == "waiting":
            pause = PAUSE.search(out)
            self.say(f"→ waits for your approval: {pause[2] if pause else message}",
                     '  say "approve", or "reject: <why>"')
        elif status == "paused":
            self.say(f"→ paused: {message}", '  when that is solved, say "continue"')
        elif status == "not_completed":
            self.say(f'→ not completed: {message}. "result" shows the work; nothing is taken in by itself.')
        else:
            self.say(f'→ stopped while {status}: say "continue" to go on (a call whose outcome is not known is never '
                     f'sent again)')
        for explanation, settle in CUT.findall(out) if cut else []:
            self.say(f"! {explanation}", f"    {settle}")
        self.note("flow", f"task {task}: {status}" + (f" ({message})" if message != status else ""))
        return status

    # --- a session -----------------------------------------------------------------------------------------------------
    def run(self) -> int:
        project = self.project()
        if project is None and not self.setup():
            self.say("not set up: nothing was changed; open the chat again when you want to")
            return local_tasks.REFUSED
        self.welcome(self.project() or {})
        before = local_tasks.PROGRESS
        local_tasks.PROGRESS = self.progress
        try:
            while True:
                try:
                    line = self.read("you> ")
                except KeyboardInterrupt:
                    self.say("")
                    break
                if line is None:
                    break
                text = line.strip()
                if not text:
                    continue
                self.note("you", text)
                try:
                    if not self.handle(text):
                        break
                except KeyboardInterrupt:
                    self.say("stopped: nothing is sent again by itself; `continue` goes on from the last kept step")
        finally:
            local_tasks.PROGRESS = before
            self.save()
        self.say("bye: the chat, its task and its conversation are kept; open it again to go on")
        return local_tasks.OK

    def setup(self) -> bool:
        self.say(f"{self.dir} is not a project of the task flow yet. Name who writes the code and who reviews it: a "
                 f"tool the package offers with its model (claude:sonnet, opencode:opencode/<a free model>), and the "
                 f"local-ai-accounts profile each one uses (signed in, with its statement made).")
        for _ in range(3):
            answers = []
            for prompt in ("writer (provider:model): ", "writer's profile [default]: ",
                           "reviewer (provider:model): ", "reviewer's profile [default]: "):
                answer = self.read(prompt)
                if answer is None:
                    return False
                answers.append(answer.strip())
            coder, coder_profile, reviewer, reviewer_profile = answers
            code, _, err = self.tasks("project", "init", "--dir", str(self.dir), "--coder", coder,
                                      "--coder-profile", coder_profile or "default", "--reviewer", reviewer,
                                      "--reviewer-profile", reviewer_profile or "default")
            if code == local_tasks.OK:
                self.note("flow", f"project set up: writer {coder}, reviewer {reviewer}")
                return True
            self.problems(err)
            self.say("not set up (the reason is above); try again")
        return False

    def welcome(self, project: Mapping[str, Any]) -> None:
        roles = project.get("roles") or {}
        self.say(f"agent-platform chat · {self.dir.name} ({self.dir})")
        for name in ("coder", "reviewer"):
            role = roles.get(name) or {}
            profile = str(role.get("profile") or "default")
            self.say(f"  {ROLE_NAMES[name]} {printable(choice_text(role))} · profile {printable(profile)} · "
                     f"{self.known_account(profile, str(role.get('provider')))}")
        self.say(MODES)
        self.last_exchange()
        status = self.task_status()
        if status is not None:
            self.say(f"  current task {self.state['task']}: {status}")
            if status not in FINAL:
                _, out, err = self.tasks("task", "status", "--dir", str(self.dir), "--task", self.state["task"])
                self.outcome(out, err)

    def handle(self, text: str) -> bool:
        """What a typed line does, by COMMANDS: a `/` form, a word (with what it takes), or else a question. A
        proposal waiting for yes or no is answered first; any other line drops it."""
        folded = fold(text)
        if self.proposal is not None:
            statement, self.proposal = self.proposal, None
            if folded.lstrip("/") in YES:
                self.start(statement)
                return True
            if folded.lstrip("/") in NO:
                self.say("dropped: no task was started")
                self.note("flow", "the proposal was dropped")
                return True
        if text.startswith("/"):
            return self.slash(text[1:])
        found = self.word(text, folded)
        if found is None:
            self.ask(text)
            return True
        command, argument = found
        return getattr(self, str(command.run))(argument) is not False

    @staticmethod
    def word(text: str, folded: str) -> tuple[Command, str] | None:
        """The chat's command a line is, typed as a word, with what it takes; None: a question. A terminal's command
        is reached only with "/", so that no question is taken for one."""
        head, colon, rest = folded.partition(":")
        parts = folded.split()
        for command in COMMANDS:
            if command.run is None or not command.names:
                continue
            if command.takes == "" and folded in command.names:
                return command, ""
            if command.takes == "text" and colon and head.strip() in command.names:
                return command, text.partition(":")[2].strip()
            if command.takes == "note" and head.strip() in command.names:
                return command, text.partition(":")[2].strip()
            if command.takes in ("number", "refresh") and parts and parts[0] in command.names and len(parts) <= 2:
                if len(parts) == 1 or (command.takes == "number" and parts[1].isdigit()) or (
                        command.takes == "refresh" and parts[1] in REFRESH):
                    return command, parts[1] if len(parts) == 2 else ""
        return None

    def slash(self, body: str) -> bool:
        """`/` alone: the menu. `/word [what it takes]`: that command (a terminal's shows how to run it). Anything
        else is said to be unknown, never sent to the model."""
        name, _, rest = body.strip().partition(" ")
        if not name:
            self.menu()
            return True
        command = BY_NAME.get(fold(name).rstrip(":"))
        argument = rest.strip().lstrip(":").strip()
        if command is not None and command.run is None:
            self.entry(command)
            return True
        if command is not None and command.key != "question" and self.takes(command, argument):
            return getattr(self, str(command.run))(fold(argument) if command.takes in ("number", "refresh") else
                                                   argument) is not False
        known = ", ".join(f"/{name}" for name in ("durum", "devam", "kullanım", "geçmiş", "hesaplar", "yardım"))
        self.say(f'unknown command: /{printable(body.strip())}; it was not sent to the model. "/" lists everything '
                 f"(for example {known})")
        return True

    @staticmethod
    def takes(command: Command, argument: str) -> bool:
        if command.takes == "":
            return not argument
        if command.takes == "number":
            return not argument or argument.isdigit()
        if command.takes == "refresh":
            return not argument or fold(argument) in REFRESH
        return True                                            # text (may be empty: the command says what it needs)

    # --- the menu, the accounts ---------------------------------------------------------------------------------------
    def menu(self, _: str = "") -> None:
        """Every command of COMMANDS, in its group: how to type it, what it does, whether it asks a model, and for a
        terminal's, its command line here (this Python, this release, this project)."""
        for group in GROUPS:
            self.say(f"{group}:")
            for command in COMMANDS:
                if command.group == group:
                    self.entry(command)
        self.say('Each word works after "/" too (/durum, /kullanım, /geçmiş 3, /görev <what to change>, /hesaplar '
                 'yenile); an unknown /word is never sent to the model.')

    def entry(self, command: Command) -> None:
        self.say(f"  {command.shown:<{SHOWN_WIDTH}} {command.text}" + (" · asks the model" if command.model else ""))
        for template in command.terminal:
            self.say(f"      in the terminal: {self.command_line(template)}")

    def command_line(self, template: Sequence[str]) -> str:
        program, *args = template
        task = self.state.get("task") or "<task>"
        values = {"dir": str(self.dir), "profile": str(self.writer().get("profile") or "default"), "task": task}
        head = {"tasks": [f'& "{sys.executable}"', f'"{TASKS_SCRIPT}"'],
                "package": [f'& "{sys.executable}"', "-m", "local_ai_accounts"],
                "ap": [f'& "{sys.executable}"', f'"{AP_SCRIPT}"']}[program]
        shown = [arg.format(**values) for arg in args]
        return " ".join([*head, *(f'"{arg}"' if not arg or " " in arg or arg in FREE_TEXT else arg for arg in shown)])

    def known_account(self, profile: str, provider: str) -> str:
        """A role's account as last known, without starting anything: the last check here, else the user's
        statement in the package's records, else the calls of this project's conversations."""
        check = (self.state.get("accounts") or {}).get(f"{profile}|{provider}")
        if isinstance(check, Mapping):
            return (f"{printable(check.get('account') or check.get('state'))} (checked "
                    f"{str(check.get('time'))[:16].replace('T', ' ')} UTC)")
        try:
            accounts = self.accounts(profile)
            stated = [r for r in accounts.paid_setting_records() if r.get("provider") == provider and r.get("account")]
            calls = [c for c in accounts.conversations(self.dir) if c.get("providers") == [provider] and c.get("accounts")]
        except Exception:  # noqa: BLE001 - a view: an unreadable record leaves the account unknown
            return "account not known (its records could not be read)"
        if stated:
            last = max(stated, key=lambda r: str(r.get("time")))
            return f"{printable(last['account'])} (last known: your statement of {str(last.get('time'))[:10]})"
        if calls:
            return f"{printable(calls[-1]['accounts'][-1])} (last known: from earlier calls)"
        return "account not known yet (/hesaplar yenile checks)"

    def used(self) -> dict[str, dict[str, list[str]]]:
        """The tools this project uses, by profile: the writer's and the reviewer's, their alternatives too."""
        found: dict[str, dict[str, list[str]]] = {}
        for name in ("coder", "reviewer"):
            role = ((self.project() or {}).get("roles") or {}).get(name) or {}
            profile = str(role.get("profile") or "default")
            pairs = [(role.get("provider"), ROLE_NAMES[name]),
                     *((alt.get("provider"), f"{ROLE_NAMES[name]}'s alternative")
                       for alt in role.get("alternatives") or [] if isinstance(alt, Mapping))]
            for provider, label in pairs:
                if provider:
                    found.setdefault(profile, {}).setdefault(str(provider), []).append(label)
        return found

    def accounts_view(self, argument: str = "") -> None:
        """`/hesaplar`: each tool the package offers, in each profile this project uses, as last known (nothing is
        started); `/hesaplar yenile`: the tools this project uses checked now with the package's own status query
        (the tool's own status command: no model call, no usage record). A tool the package does not offer is never
        started; no credential file's contents are read here."""
        refresh = fold(argument) in REFRESH
        self.say("accounts, by profile and tool " + (
            "(checked now where this project uses them: the tools' own status commands, no model call):" if refresh else
            '(as last known: nothing was started; "/hesaplar yenile" checks the tools this project uses now, with '
            'their own status commands, no model call):'))
        hidden: list[str] = []
        task_tools = set(self.api.CONTRACT.get("model_only_turns", {}).get("providers") or ())
        for profile, providers in self.used().items():
            self.say(f"  profile {printable(profile)}")
            for row in self.accounts(profile).providers():
                name = str(row.get("provider"))
                if row.get("offered") is not True:
                    if name not in hidden:
                        hidden.append(name)
                    continue
                roles = providers.get(name)
                label = f"{printable(name)}" + (f" ({', '.join(roles)})" if roles else "")
                if row.get("blocked"):
                    state = f"blocked: {printable(row['blocked'])}"
                elif row.get("installed") is False:
                    state = "not installed on this computer"
                elif refresh and roles:
                    code, data = STATUS_QUERY(self, profile, name)
                    found = account_state(code, data)
                    self.remember(profile, name, found, data)
                    state = f"{found} · checked now"
                else:
                    state = self.last_known(profile, name)
                if name not in task_tools:
                    state += " · never a writer or reviewer in the task flow"
                self.say(f"    {label}: {state}")
        if hidden:
            self.say(f"  not offered here (never started): {', '.join(printable(name) for name in hidden)}")

    def last_known(self, profile: str, provider: str) -> str:
        check = (self.state.get("accounts") or {}).get(f"{profile}|{provider}")
        if isinstance(check, Mapping):
            return (f"{printable(check.get('state'))} · last known (checked "
                    f"{str(check.get('time'))[:16].replace('T', ' ')} UTC)")
        stated = [r for r in self.accounts(profile).paid_setting_records() if r.get("provider") == provider]
        if stated:
            last = max(stated, key=lambda r: str(r.get("time")))
            current = "" if last.get("current") else ", its text has changed since: not counted"
            return (f"your statement for {printable(last.get('account') or 'an account')} "
                    f"({str(last.get('time'))[:10]}{current}) · last known")
        return "not checked yet · last known: nothing on record"

    def remember(self, profile: str, provider: str, state: str, data: Any) -> None:
        account = (data or {}).get("account") if isinstance(data, Mapping) else None
        email = account.get("email") if isinstance(account, Mapping) else None
        self.state.setdefault("accounts", {})[f"{profile}|{provider}"] = {
            "time": now(), "state": state, "account": email if email and email != "unknown" else None}
        self.save()

    # --- the commands' own words, each a method COMMANDS names --------------------------------------------------------
    def go_on(self, _: str = "") -> None:
        self.on_task("continue")

    def approve(self, note: str = "") -> None:
        self.decide("approve", note)

    def reject(self, why: str = "") -> None:
        self.decide("reject", why)

    def result(self, _: str = "") -> None:
        self.show("task", "result")

    def task_list(self, _: str = "") -> None:
        self.show("task", "list")

    def settings(self, _: str = "") -> None:
        self.show("project", "show")

    def set_writer(self, text: str = "") -> None:
        self.set_role("coder", text)

    def set_reviewer(self, text: str = "") -> None:
        self.set_role("reviewer", text)

    def answer(self, _: str = "") -> None:
        self.say("nothing to answer yes or no to: no proposal waits (an answer that ends with `TASK: ...` makes one)")

    @staticmethod
    def leave(_: str = "") -> bool:
        return False

    # --- what a message does ----------------------------------------------------------------------------------------
    def ask(self, question: str) -> None:
        coder = self.writer()
        profile = str(coder.get("profile") or "default")
        code, output, answer = self.door("ask", "--dir", str(self.dir), "--task", CHAT, "--provider",
                                         str(coder.get("provider")),
                                         *(["--model", coder["model"]] if coder.get("model") else []),
                                         question + ASK_NOTE, profile=profile)
        if answer is None:                         # refused before asking (the door's rules) or an error
            self.problems(output)
            self.note("answer", f"(not asked: exit code {code})")
            return
        if answer.status in ("answered", "repeated"):
            text = str(answer.text or "")
            self.say(printable(text), "")
            self.note("answer", text)
            found = PROPOSAL.findall(text)
            if found:
                self.proposal = found[-1]
                self.say(f"→ start this as a task? \"{printable(self.proposal)}\" (yes / no)")
            return
        self.say(f"! not answered ({answer.status}): {printable(answer.message)}")
        self.note("answer", f"(not answered: {answer.status}: {answer.message})")
        settle = [op for op in self.accounts(profile).unsettled(self.dir, CHAT)]
        if answer.status == "uncertain" or settle:
            self.say("  whether it was answered is not known, and nothing is sent again; settle it after looking at "
                     "the tool's own record:", *(f"    {printable(op.get('settle'))}" for op in settle))

    def start(self, statement: str) -> None:
        if not statement:
            self.say("say what to change after \"task:\"")
            return
        status = self.task_status()
        if status is not None and status not in FINAL:
            self.say(f"task {self.state['task']} is {status}: one task at a time; say continue to go on with it")
            return
        self.note("flow", f"task asked: {statement}")
        _, out, err = self.tasks("task", "run", "--dir", str(self.dir), statement)
        found = TASK_STARTED.search(out)
        if found:
            self.state["task"] = found[1]
            self.save()
        self.outcome(out, err)

    def on_task(self, command: str) -> None:
        task = self.state.get("task")
        if not task:
            self.say("no task yet: say \"task: <what to change>\"")
            return
        _, out, err = self.tasks("task", command, "--dir", str(self.dir), "--task", task)
        self.outcome(out, err)

    def status(self, _: str = "") -> None:
        """The task's own status, less the terminal's commands (the chat has words for them), then its outcome."""
        task = self.state.get("task")
        if not task:
            self.say("no task yet: say \"task: <what to change>\"")
            return
        _, out, err = self.tasks("task", "status", "--dir", str(self.dir), "--task", task)
        self.say(*[line for line in out.splitlines() if not CLI_ONLY.match(line)])
        self.outcome(out, err, cut=False)                      # the calls cut short are in the lines above

    def show(self, *command: str) -> None:
        """A command whose output is the point (the result, the settings, the task list): shown as it is."""
        argv = [*command, "--dir", str(self.dir)]
        if command == ("task", "result"):
            if not self.state.get("task"):
                self.say("no task yet: say \"task: <what to change>\"")
                return
            argv += ["--task", self.state["task"]]
        _, out, err = self.tasks(*argv)
        self.say(*out.rstrip("\n").splitlines())
        self.problems(err)

    def decide(self, answer: str, why: str) -> None:
        task = self.state.get("task")
        _, output, _ = self.tasks("task", "status", "--dir", str(self.dir), "--task", task) if task else (0, "", "")
        pause = PAUSE.search(output)
        if not pause:
            self.say("nothing waits for an approval now")
            return
        _, out, err = self.tasks("task", answer, "--dir", str(self.dir), "--task", task, "--pause", pause[1],
                                 *(["--note", why] if why else []))
        self.note("flow", f"{answer} pause {pause[1]}" + (f": {why}" if why else ""))
        self.outcome(out, err)

    def usage(self, _: str = "") -> None:
        """What the chat's questions and its current task used, from the package's records alone: the door's `usage`
        and the task flow's `task usage` read them, so no model is called and no count moves. Unknown stays unknown;
        a cache figure is never quota saved (both commands' own rules)."""
        profile = str(self.writer().get("profile") or "default")
        _, output, _ = self.door("usage", "--dir", str(self.dir), "--task", CHAT, profile=profile)
        self.say(f"questions in this chat (the writer's profile {profile}):")
        if "no conversation yet" in output:
            self.say("  none asked yet")
        else:
            self.say(*(f"  {line}" for line in output.rstrip("\n").splitlines()))
        task = self.state.get("task")
        if not task:
            self.say("no task yet")
            return
        _, out, err = self.tasks("task", "usage", "--dir", str(self.dir), "--task", task)
        self.say(f"the current task, {task}:", *(f"  {line}" for line in out.rstrip("\n").splitlines()))
        self.problems(err)

    def set_role(self, role: str, text: str) -> None:
        spec, _, profile = text.partition("@")
        if not spec.strip():
            self.say(f"say \"{ROLE_NAMES[role]}: provider:model\" (and @profile to change the profile)")
            return
        code, _, err = self.tasks("project", "set-role", "--dir", str(self.dir), "--role", role, "--use", spec.strip(),
                                  *(["--profile", profile.strip()] if profile.strip() else []), "--why",
                                  "set in the chat")
        if code == local_tasks.OK:
            chosen = (self.project() or {}).get("roles", {}).get(role) or {}
            self.say(f"→ the {ROLE_NAMES[role]} is now {choice_text(chosen)}, profile {chosen.get('profile')} (the "
                     f"earlier choice is kept in the project's history)")
        self.problems(err)


def parser() -> argparse.ArgumentParser:
    found = argparse.ArgumentParser(prog="local_chat", description=__doc__.split("\n\n")[0])
    found.add_argument("--dir", required=True, help="the project folder (a git repository with a commit)")
    found.add_argument("--package", help=f"the local-ai-accounts folder (default: the installed package, else "
                                         f"${PACKAGE_VARIABLE})")
    found.add_argument("--home", help="local-ai-accounts' data folder (default: its own)")
    found.add_argument("--data", help="agent-platform's local data folder (default: AP_LOCAL_HOME, else local app data)")
    return found


def main(argv: Sequence[str] | None = None, environ: Mapping[str, str] | None = None, api: ModuleType | None = None,
         stdin: TextIO | None = None, out: TextIO | None = None, err: TextIO | None = None) -> int:
    out, err, stdin = out or sys.stdout, err or sys.stderr, stdin or sys.stdin
    for stream in (out, err):
        if stream in (sys.stdout, sys.stderr) and callable(getattr(stream, "reconfigure", None)):
            stream.reconfigure(errors="backslashreplace")
    env = dict(os.environ if environ is None else environ)
    args = parser().parse_args(argv)
    directory = Path(args.dir).expanduser().resolve()
    if not directory.is_dir():
        print(f"not a folder: {directory}", file=err)
        return local_tasks.USAGE
    missing = local_tasks.runtime_problems()
    if missing:
        print(local_tasks.not_ready(missing), file=err)
        return local_tasks.NOT_ENABLED
    try:
        module = api or load_api(args.package or env.get(PACKAGE_VARIABLE))
    except NotEnabled as exc:
        print(str(exc), file=err)
        return local_tasks.NOT_ENABLED
    problems = contract_problems(module, TASKS)
    if problems:
        print("local-ai-accounts is not used: its contract is not the one the chat relies on: " + "; ".join(problems),
              file=err)
        return local_tasks.NOT_ENABLED
    try:
        home = Path(args.data) if args.data else data_home(env)
    except ProjectError as exc:
        print(f"refused: {exc}", file=err)
        return local_tasks.REFUSED
    return Chat(directory, module, args, env, home, stdin, out).run()


if __name__ == "__main__":
    sys.exit(main())
