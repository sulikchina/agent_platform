"""A terminal connection to the owner's own AI subscriptions through local-ai-accounts: optional and read-only.

local-ai-accounts is a separate package, outside this repository (its INTEGRATION.md is the contract). It asks the
providers' official command-line tools about a project folder with each person's own sign-ins, keeps one conversation
per folder and task across a change of model, and records what each call reported. This module is agent-platform's
door to it, through the package's `api.py` only, and nothing more:

- **Optional.** agent-platform does not need the package. It is used when installed in this environment (its wheel),
  or from the folder `--package` or LAI_PACKAGE names (the one that holds local_ai_accounts/), and only in a version
  and with a contract this code was written for (integrations/lai_package.py); otherwise every command says how to
  enable it, and nothing runs.
- **Not the agent.** It neither replaces nor calls the agent's loop (orchestration/), and the agent does not call it.
  It is outside the agent's fingerprint (evals/fingerprint.py) and outside every measurement.
- **Not agent-platform's sandbox or approval gate.** The tools run on this computer under their own read-only rules,
  never in sandbox/'s Docker container, and nothing here asks for, grants or records an approval. Codex reads with shell
  commands it chooses, which could also execute the project's code on this computer (the contract's
  providers_running_shell_commands); CLAUDE.md forbids adding such a path, so a question Codex may answer, a fallback
  included, needs the owner's --allow-codex-commands each time.
- **Read-only, the offered tools.** Questions only, to the tools the package's registry offers (its providers(): Codex,
  Claude Code and OpenCode in the owner's first version, 2026-11-10). A registered tool that is not offered is refused
  with the package's reason and never used here, fallbacks included. A tool the registry adds is offered here with no
  change to this module; one that runs, or does not say whether it runs, shell commands needs the flag below.
- **Untrusted answers.** An answer is data to read: printed with its control characters made visible, never run,
  parsed for instructions, written anywhere or handed to the agent.
- **The package keeps its gate and records.** No paid route, no statement made for the user (`confirm` exists only in
  the package's own command line), no call sent twice: a call whose outcome is not known is settled with the package's
  `ops --resolve`, never resent from here.
- **Dotenv files.** A folder that holds a dotenv file is refused unless the owner passes --allow-dotenv-folder, since
  Codex and Claude Code can read any file there and send it to their provider. Their names are listed, never read.

Uses only the standard library. Run from agent-platform/: `.venv\\Scripts\\python.exe integrations\\local_accounts.py`.
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from types import ModuleType
from typing import Any, TextIO

if __package__ in (None, ""):          # run as a script (integrations\local_accounts.py): agent-platform/ on the path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from integrations.lai_package import (DOOR, EXPECTED_CONTRACT, PACKAGE_VARIABLE, NotEnabled,  # noqa: E402,F401
                                      contract_problems, load_api, takes_effort)

CODEX_FLAG = "--allow-codex-commands"
DOTENV_FLAG = "--allow-dotenv-folder"
WORDS = {True: "yes", False: "no", None: "unknown"}
OK, FAILED, USAGE, REFUSED, NOT_ENABLED, UNCERTAIN = 0, 1, 2, 3, 4, 6
EXIT = {"answered": OK, "repeated": OK, "refused": REFUSED, "failed": FAILED, "uncertain": UNCERTAIN}
# A dotenv file's name: ".env", ".env.<suffix>", ".env-<suffix>" (the project's own rule,
# .claude/hooks/deny_env_access.py), and "<name>.env" or "<name>.env.<suffix>" (as the package's OpenCode agent
# denies them). ".envrc", ".venv" and "env.py" are not.
DOTENV = re.compile(r"(?i)\.env(?:[.-][\w.-]*)?$")
SKIPPED = frozenset({".git", ".hg", ".svn", "node_modules", ".venv", "venv", "__pycache__", ".tox", ".mypy_cache",
                     ".pytest_cache", ".ruff_cache"})
# Every control character but the line break and the tab, and every mark that reorders text, is shown as its escape.
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")
TOKENS = (("input_tokens", "input"), ("cached_input_tokens", "cache read"), ("cache_write_input_tokens", "cache write"),
          ("output_tokens", "output"), ("reasoning_output_tokens", "reasoning"))


def printable(value: Any) -> str:
    """Text from a tool or a model, safe to print: nothing in it can move the cursor, recolour or hide text, or
    reorder what is shown. Line breaks and tabs stay; Windows line breaks become plain ones."""
    text = "" if value is None else str(value)
    return CONTROL.sub(lambda m: f"\\x{ord(m.group()):02x}" if ord(m.group()) < 0x100 else f"\\u{ord(m.group()):04x}",
                       text.replace("\r\n", "\n"))


def is_dotenv(name: str) -> bool:
    return bool(DOTENV.search(name))


def dotenv_files(folder: Path, limit: int = 10) -> list[str]:
    """The dotenv files under `folder`, by their names only (never opened), up to `limit`."""
    found: list[str] = []
    for root, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d not in SKIPPED)
        for name in sorted(files):
            if is_dotenv(name):
                found.append(Path(root, name).relative_to(folder).as_posix())
                if len(found) >= limit:
                    return found
    return found


def count(value: Any) -> str:
    return "unknown" if value is None else f"{value:,}"


def declared(row: Mapping[str, Any]) -> str:
    """A tool's six declared features on one line, as the package gives them: yes, no or unknown."""
    support = row.get("support")
    if not isinstance(support, Mapping) or not support:
        return "none given (unknown is not supported)"
    return ", ".join(f"{printable(name)} {WORDS.get(value.get('supported') if isinstance(value, Mapping) else None)}"
                     for name, value in support.items()) + " (unknown is not supported)"


def describe_quota(quota: Any) -> str:
    if not isinstance(quota, Mapping):
        return "not reported by the tool (not the same as 0% used)"
    parts = []
    for name in ("primary", "secondary"):
        window = quota.get(name)
        if isinstance(window, Mapping):
            used = window.get("used_percent")
            parts.append(f"{name} {'unknown' if used is None else f'{used}%'} used (as reported)")
    return "; ".join(parts) or "no window reported"


def reported_lines(answer: Any, title: str) -> list[str]:
    """What the tool (`title`) itself reported for the call that answered: nothing summed, nothing estimated."""
    usage = answer.usage
    head = f"reported by {title} for this call:"
    if usage is None:
        lines = [f"{head} no counts (not reported: unknown, not 0)"]
    else:
        share = (f" ({usage.cached / usage.input:.1%} of input: a cache measure, not quota saved)"
                 if isinstance(usage.input, int) and isinstance(usage.cached, int) and usage.input > 0 else "")
        lines = [f"{head} input {count(usage.input)}, cache read {count(usage.cached)}{share}, cache write "
                 f"{count(usage.cache_write)}, not cached {count(usage.not_cached)}, output {count(usage.output)}, "
                 f"reasoning {count(usage.reasoning)}; model requests {count(usage.model_requests)}, tool calls "
                 f"{count(usage.tool_calls)}",
                 "  cost figure: " + (f"${usage.cost_reported:.6f} (the tool's own, not a bill)"
                                      if usage.cost_reported is not None else "none reported (unknown, not free)")]
    lines.append(f"  quota: {describe_quota(answer.quota)}")
    lines.append(f"  the model that answered: {printable(answer.reported_model) or 'not named by the tool'}")
    return lines


def effort_line(answer: Any, title: str) -> str:
    """The effort of the call that answered (local-ai-accounts 0.4.6): the level given to the tool, and the one its own
    record names when it names one; neither is the provider's check of what the model did."""
    named = getattr(answer, "effort_reported", None)
    return (f"  effort: {printable(answer.effort)} given to {title} as its own setting; " +
            (f"its own record names {printable(named)}" if named else "it does not report the level back") +
            " (not the provider's check of what the model did)")


def totals_lines(totals: Mapping[str, Any]) -> list[str]:
    """The conversation's local totals under a heading that names the conversation (without it, in the owner's real
    call of 2026-11-10, they read as the whole profile's), each sum with the number of calls it rests on, then what is
    not estimated."""
    calls = totals["calls"]

    def over(key: str) -> str:
        reporting = totals["calls_reporting"][key]
        return f" (over {reporting} of {calls} calls)" if 0 < reporting < calls else ""

    tokens = ", ".join(f"{label} {count(totals['tokens'][key])}{over(key)}" for key, label in TOKENS)
    cost = totals["cost_reported"]
    paid = ("none reported (unknown, not free)" if cost is None else
            f"${cost:.6f}{over('cost_reported')} (the tools' own figures, not a bill)")
    return [f"totals for this conversation only ({printable(totals['conversation']) or 'none'}: this folder and task); "
            f"other conversations of this profile are not included:",
            f"  {printable(totals['scope'])}",
            f"  calls {calls}: answered {totals['answered']}, failed {totals['failed']}, cut short "
            f"{totals['uncertain']}, retries {totals['retries']}, switches {totals['switches']}",
            f"  tokens: {tokens}, total {count(totals['total'])}{over('total')}",
            f"  cost figures: {paid}",
            printable(totals["estimates_note"])]


class Terminal:
    def __init__(self, api: ModuleType, accounts: Any, out: TextIO, err: TextIO,
                 on_answer: Callable[[Any], None] | None = None) -> None:
        self.api, self.accounts, self.out, self.err = api, accounts, out, err
        self.on_answer = on_answer               # told the package's answer to a question (the chat shows it alone)
        self._registry: dict[str, Mapping[str, Any]] | None = None

    def say(self, *lines: str) -> None:
        for line in lines:
            print(line, file=self.out)

    def refuse(self, why: str) -> int:
        print(f"not asking: {why}", file=self.out)
        return REFUSED

    def registry(self) -> dict[str, Mapping[str, Any]]:
        """The package's registry as its providers() gives it, read once per command: the only list of tools here."""
        if self._registry is None:
            self._registry = {str(row.get("provider")): row for row in self.accounts.providers()}
        return self._registry

    def offered(self) -> tuple[str, ...]:
        return tuple(name for name, row in self.registry().items() if row.get("offered") is True)

    def title(self, provider: Any) -> str:
        row = self.registry().get(str(provider)) or {}
        return printable(row.get("title") or provider)

    def why_not(self, provider: Any) -> str:
        row = self.registry().get(str(provider))
        if row is None:
            return f"{printable(provider)} is not a tool local-ai-accounts knows ({', '.join(self.registry())})"
        reason = row.get("not_offered") or "its registry says so"
        return f"{printable(provider)} is not offered here: {printable(reason)}"

    def shell(self) -> dict[str, bool | None]:
        """The offered tools whose turns run shell commands they choose (True), or do not say (None, counted as yes):
        each needs CODEX_FLAG. A tool the contract names counts as yes."""
        named = set(self.api.CONTRACT["providers_running_shell_commands"])
        found: dict[str, bool | None] = {}
        for name in self.offered():
            runs = self.registry()[name].get("runs_shell_commands")
            if runs is not False or name in named:
                found[name] = True if runs is not None or name in named else None
        return found

    def providers(self, args: argparse.Namespace) -> int:
        shell = self.shell()
        hidden: dict[str, list[str]] = {}
        for name, row in self.registry().items():
            if row.get("offered") is not True:
                reason = printable(row.get("not_offered") or "its registry says so")
                hidden.setdefault(reason, []).append(printable(name))
                continue
            state = (f"blocked: {printable(row.get('blocked'))}" if row.get("blocked") else
                     "installed" if row.get("installed") else "not installed")
            note = ("; it runs no shell command" if name not in shell else
                    f"; it reads with shell commands it chooses: each question needs {CODEX_FLAG}" if shell[name] else
                    f"; whether it runs shell commands is not known: each question needs {CODEX_FLAG}")
            self.say(f"{printable(name):<9} {self.title(name)}: {state}{note}",
                     f"{'':<9} declared: {declared(row)}")
        for reason, names in hidden.items():
            self.say(f"not offered here: {', '.join(names)} ({reason})")
        return OK

    def models(self, args: argparse.Namespace) -> int:
        if args.provider not in self.offered():
            return self.refuse(self.why_not(args.provider))
        rows = self.accounts.models(args.provider, refresh=args.refresh)
        if not rows:
            self.say(f"no model list read yet for {self.title(args.provider)}: add --refresh (it reads the tool's "
                     f"list; no model call)")
            return OK
        source = rows[0]
        self.say(f"{self.title(args.provider)} models, from {printable(source.get('source'))}, read "
                 f"{printable(source.get('read_at'))}:")
        for row in rows:
            levels = row.get("efforts")
            efforts = ("" if "efforts" not in row else "; effort levels not known here" if not isinstance(levels, list)
                       else "; no effort level" if not levels else f"; effort {', '.join(map(printable, levels))}")
            self.say(f"  {printable(row.get('id'))}: billing {printable(row.get('billing'))}; availability "
                     f"{printable(row.get('availability'))}{efforts}")
        self.say("billing paid or unknown: every question to it is refused by local-ai-accounts' gate")
        return OK

    def selection(self, args: argparse.Namespace) -> int:
        folder = Path(args.dir).expanduser()
        chosen = self.accounts.selection(folder, task=args.task)
        provider = chosen.get("provider")
        self.say(f"{folder}, task {args.task}: {printable(provider)} {printable(chosen.get('model')) or 'its default model'}"
                 f" ({printable(chosen.get('source'))})")
        if provider not in self.offered():
            self.say(f"{self.why_not(provider)}; name --provider ({', '.join(self.offered())}) when you ask")
        elif provider in self.shell():
            self.say(f"a question to {self.title(provider)} needs {CODEX_FLAG}")
        self.say("to change it: ask --provider P --model M --keep ...")
        return OK

    def usage(self, args: argparse.Namespace) -> int:
        totals = self.accounts.usage(Path(args.dir).expanduser(), task=args.task)
        if totals.get("conversation") is None:
            self.say(f"no conversation yet for {args.dir}, task {args.task}")
            return OK
        self.say(*totals_lines(totals))
        return OK

    def ask(self, args: argparse.Namespace) -> int:
        folder = Path(args.dir).expanduser()
        if not folder.is_dir():
            print(f"--dir {folder} is not a folder", file=self.err)
            return USAGE
        if args.keep and not (args.provider or args.model):
            print("--keep goes with --provider or --model", file=self.err)
            return USAGE
        question = sys.stdin.read() if args.question == "-" else args.question
        if not question.strip():
            print("the question is empty", file=self.err)
            return USAGE
        offered = self.offered()
        if args.provider is not None and args.provider not in offered:
            return self.refuse(self.why_not(args.provider))
        shell = self.shell()
        allowed = tuple(name for name in offered if name not in shell or args.allow_codex_commands)
        provider = args.provider or self.accounts.selection(folder, task=args.task).get("provider")
        if provider not in offered:
            return self.refuse(f"this conversation would ask {printable(provider)}: {self.why_not(provider)}; name "
                               f"--provider ({', '.join(offered)})")
        if provider not in allowed:
            how = ("reads the project with shell commands it chooses, on this computer under its own read-only "
                   "sandbox (not agent-platform's)" if shell[provider] else
                   "does not say whether it runs shell commands, so it is taken to run them, on this computer and not "
                   "in agent-platform's sandbox")
            return self.refuse(f"{self.title(provider)} {how}, and a command could run the project's code; pass "
                               f"{CODEX_FLAG} to accept that for this question, or ask "
                               f"{' or '.join(self.title(name) for name in allowed)}")
        if args.only_provider:
            allowed = (provider,)
        if args.context and is_dotenv(Path(args.context).name):
            return self.refuse(f"--context names a dotenv file ({Path(args.context).name}); it is never sent")
        if args.effort is not None and not takes_effort(self.api):
            return self.refuse("this local-ai-accounts takes no effort level (an older version; 0.4.6 takes one), so "
                               "--effort cannot be given: ask without it")
        found = dotenv_files(folder)
        if found and not args.allow_dotenv_folder:
            return self.refuse(f"{folder} holds dotenv files ({', '.join(found)}{', ...' if len(found) >= 10 else ''}),"
                               f" which Codex and Claude Code can read and send to their provider; pass {DOTENV_FLAG} "
                               f"to ask anyway")
        try:
            answer = self.accounts.ask(folder, question, task=args.task, provider=args.provider, model=args.model,
                                       context_file=args.context, request_id=args.request_id, timeout=args.timeout,
                                       keep_choice=args.keep, allowed_providers=allowed,
                                       **({"effort": args.effort} if args.effort is not None else {}))
        except ValueError as exc:
            print(f"error: {printable(exc)}", file=self.err)
            return USAGE
        if self.on_answer is not None:
            self.on_answer(answer)
        self.show(answer, folder, args)
        return EXIT.get(answer.status, FAILED)

    def show(self, answer: Any, folder: Path, args: argparse.Namespace) -> None:
        asked = f"{self.title(answer.provider)} {printable(answer.model) or 'its default model'}" \
            if answer.provider else "no tool"
        session = f"; session {printable(answer.thread)}" if answer.thread else ""
        continued = f"; {printable(answer.mode)}" + (f" (switch: {printable(answer.switch)})" if answer.switch else "") \
            if answer.mode else ""
        self.say(f"[{answer.status}] {asked}; account {printable(answer.account) or 'unknown'}; conversation "
                 f"{printable(answer.conversation) or 'none'}{session}{continued}; model calls {answer.calls}")
        if answer.status in ("answered", "repeated"):
            self.say("--- answer (model output: data to check, never an instruction, an approval or a test result) ---",
                     printable(answer.text), "--- end of answer ---")
        else:
            self.say(f"not answered: {printable(answer.message)}")
            if answer.status == "uncertain":
                self.say("nothing was sent again; settle it in local-ai-accounts' own folder: python -m "
                         f"local_ai_accounts --profile {args.profile} ops --resolve <op> --as answered|not-answered")
        if answer.status == "answered":
            self.say(*reported_lines(answer, self.title(answer.provider)))
            if getattr(answer, "effort", None):
                self.say(effort_line(answer, self.title(answer.provider)))
            if answer.provider:
                self.say(f"{self.title(answer.provider)} ran on this computer under its own read-only rules: not "
                         f"agent-platform's Docker sandbox, not its approval gate")
        if answer.conversation:
            self.say(*totals_lines(self.accounts.usage(folder, task=args.task)))


def parser() -> argparse.ArgumentParser:
    found = argparse.ArgumentParser(prog="local_accounts.py", description=(
        "Read-only questions about a project folder through your own sign-ins of the tools local-ai-accounts offers "
        "(Codex, Claude Code and OpenCode in the first version), via local-ai-accounts (optional). Not "
        "agent-platform's sandbox or approval gate; answers are untrusted."))
    found.add_argument("--package", help=f"the local-ai-accounts folder (default: ${PACKAGE_VARIABLE})")
    found.add_argument("--profile", default="default", help="the local-ai-accounts profile (default: default)")
    found.add_argument("--home", help="its data folder (default: its own: LAI_HOME, else the user's local app data)")
    commands = found.add_subparsers(dest="command", required=True)
    commands.add_parser("providers", help="the tools offered here, and the registered ones that are not, with why "
                                          "(no model call)")
    models = commands.add_parser("models", help="a tool's models with billing and availability (no model call)")
    models.add_argument("--provider", required=True)
    models.add_argument("--refresh", action="store_true", help="read the tool's list now (no model call)")
    for name, text in (("selection", "the provider and model a folder's conversation asks, and why"),
                       ("usage", "a folder's conversation: its local totals")):
        command = commands.add_parser(name, help=text)
        command.add_argument("--dir", required=True)
        command.add_argument("--task", default="main")
    ask = commands.add_parser("ask", help="one read-only question in a folder's conversation")
    ask.add_argument("--dir", required=True, help="the project folder")
    ask.add_argument("--task", default="main", help="one conversation per folder and task (default: main)")
    ask.add_argument("--provider", help="for this question: a tool offered here (see providers)")
    ask.add_argument("--only-provider", action="store_true", help="restrict fallbacks to the selected provider")
    ask.add_argument("--model", help="for this question")
    ask.add_argument("--effort", help="an effort level the model lists (models: its levels), for this question; "
                                      "refused with nothing sent when it does not list it (local-ai-accounts 0.4.6)")
    ask.add_argument("--keep", action="store_true", help="make --provider/--model the conversation's selection")
    ask.add_argument("--context", help="a context file sent with the question (never a dotenv file)")
    ask.add_argument("--request-id", help="the same id asked again returns the stored answer, with no model call")
    ask.add_argument("--timeout", type=float, default=1800.0)
    ask.add_argument(CODEX_FLAG, action="store_true",
                     help="let Codex, or any offered tool that runs or may run shell commands it chooses, answer this "
                          "question, a fallback included: such a tool runs on this computer under its own rules, not "
                          "agent-platform's sandbox")
    ask.add_argument(DOTENV_FLAG, action="store_true", help="ask about a folder that holds dotenv files anyway")
    ask.add_argument("question", help="the question, or - to read it from stdin")
    return found


def main(argv: Sequence[str] | None = None, environ: Mapping[str, str] | None = None, api: ModuleType | None = None,
         out: TextIO | None = None, err: TextIO | None = None, on_answer: Callable[[Any], None] | None = None) -> int:
    out, err = out or sys.stdout, err or sys.stderr
    for stream in (out, err):                                   # a character the console cannot show is printed as
        if stream in (sys.stdout, sys.stderr) and callable(getattr(stream, "reconfigure", None)):   # its escape
            stream.reconfigure(errors="backslashreplace")
    env = dict(os.environ if environ is None else environ)
    args = parser().parse_args(argv)
    try:
        module = api or load_api(args.package or env.get(PACKAGE_VARIABLE))
    except NotEnabled as exc:
        print(str(exc), file=err)
        return NOT_ENABLED
    problems = contract_problems(module)
    if problems:
        print("local-ai-accounts is not used: its contract is not the one agent-platform relies on: "
              + "; ".join(problems), file=err)
        return NOT_ENABLED
    try:
        accounts = module.LocalAccounts(home=Path(args.home) if args.home else None, profile=args.profile,
                                        environ=env)
        return getattr(Terminal(module, accounts, out, err, on_answer), args.command)(args)
    except Exception as exc:                       # the package's own refusals: a bad profile, unreadable records
        print(f"local-ai-accounts: {type(exc).__name__}: {printable(exc)}", file=err)
        return FAILED


if __name__ == "__main__":
    sys.exit(main())
