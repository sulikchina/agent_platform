"""The chat's Antigravity session (outside the roadmap: a proposal; docs/local-tasks.md, section 11; the owner's request
of 2026-11-20): `/models` → "Antigravity chat" starts the installed official Antigravity CLI as `agy acp`, the Agent
Client Protocol's server (JSON-RPC 2.0 over its stdin and stdout, one message per line), and the user talks to it
directly in the chat's terminal.

- **What agy reports is what is used and shown.** `initialize` gives its name, version, protocol and sign-in methods;
  `session/new` the session's options, from which the model list is read (its `configOptions` entry of category
  "model", else the older `models` field): no model name is written here. The answer streams as agy sends it
  (`session/update`); a tool it uses is one short line; each permission it asks (`session/request_permission`) is shown
  with agy's own options, and the user chooses: Esc or Enter alone refuses once, or cancels the turn when agy offers no
  refusal. The account, the plan, the model that answered and the token counts are shown when agy reports them, else
  "unknown".
- **The model, the same way for every agent (the owner's request of 2026-11-26; local_acp_models).** The session's own
  list first (a list it sends just after it opened is waited for, LIST_WAIT), else the agent's official CLI list
  (Agent.list_models, run with the file found), else what the session answers with is said. A model the session lists
  is set through ACP; one only the CLI lists is given with the CLI's start flag (Agent.model_flag) when the installed
  version's help names it, by starting it again, and taken only when the session reports it back. `/models` typed in
  the session opens the same menu and sends nothing; a change that needs a new session is said first and waits for
  the user's word. Listed, passed to the tool and accepted by a real request are shown apart; a refused request
  (Qoder's 403 and pricingUrl) once, with no guess about a plan or a quota.
- **The effort (thinking level), after the model (the owner's request of 2026-11-21).** The session's ACP option of
  category thought_level when the CLI reports one (session/set_config_option; taken as set only when it then reports
  it as current), else, for a CLI with a start flag (grok's `--reasoning-effort`), the levels the chosen model reports
  (`_meta.reasoningEfforts`), given by starting it again with the flag before anything is sent. Default leaves the
  CLI's own setting; a max it does not offer is shown and never lowered; none reported: said, its own setting used.
  Under each answer: the effort when it was sent, as the CLI reports it, or "given at start" (not reported back).
- **Only what the user types is sent, once.** Nothing is added to it, and a line starting with "/" is never sent (/end
  goes back to the chat). A connection that ends before the answer is complete is said, and the message is not sent
  again; an error answer is said, and nothing is sent again; no other model is ever chosen by itself.
- **agy signs in by itself.** Nothing here reads a token, a key, the keyring or agy's settings. When agy says it needs
  a sign-in (`session/new` refused), its connection menu (local_setup; the owner's requests of 2026-11-26 and 11-27)
  says so and offers Sign in, the shared sign-in (local_sign_in, as /connect does): its own sign-in step (`agy acp
  --login`, when its help names that flag), run with the file found only when the user chooses it; then it is checked
  again and its session opened, its models first. The same menu answers a program not found (Setup help: its official
  page and Windows command, then Re-check), one found that did not start (its path and why) and a session that could
  not be opened for another reason (sign-in state unknown); Documentation is an item of its own.
- **Not the task flow.** Only the chat's `/models` starts this session (local_chat imports this module; nothing else
  does): the task loop, the writer, the reviewer, their alternatives and the door neither start it nor are started by
  it, and the chat's model and roles stay as they were.
- **The program and its environment.** agy is the first agy program in PATH's absolute folders outside the project
  and the current folder (a planted one is never run). It starts in the project's folder with the chat's environment
  without the variables that move it to a paid Gemini API or Google Cloud route (GEMINI_, GOOGLE_, AGY_, VERTEX, as
  local-ai-accounts keeps them from it) and without any whose name says it holds a secret; with no console of its own,
  so that Ctrl+C reaches the chat only, which asks agy to cancel the turn (`session/cancel`). The client offers agy no
  file or terminal access (a request for either is refused): agy uses its own tools under its own permissions.

Standard library only.
"""

from __future__ import annotations

import itertools
import json
import os
import queue
import re
import subprocess
import threading
import time
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from integrations import local_acp_models, local_console, local_setup, local_sign_in, local_wait
from integrations.local_accounts import dotenv_files, printable
from integrations.local_acp_models import Choice
from integrations.local_console import Item
from integrations.local_projects import now

PROTOCOL = 1                         # the ACP version this client speaks
AUTH_REQUIRED = -32000               # ACP's error code for a sign-in the agent needs
METHOD_NOT_FOUND = -32601            # JSON-RPC's
START_WAIT, SESSION_WAIT, SET_WAIT, CANCEL_WAIT, HELP_WAIT, CLOSE_WAIT = 60.0, 120.0, 60.0, 30.0, 20.0, 5.0
LIST_WAIT = 5.0                      # a session's model list it sends just after it opened (Qoder's, once read)
CLI_LIST_WAIT = 60.0                 # the CLI's own list (`qoder --list-models`)
POLL = 0.2
# What choose_model ends with: a model in effect (or none to choose), Esc (nothing changed), the session closed (said);
# AGAIN: what went wrong is said, and the list is shown again.
SET, BACK, CLOSED, AGAIN = "set", "back", "closed", "again"
MODEL_WORDS = ("models", "model", "modeller", "модели", "модель")       # /models typed in the session
SECRET_NAME = re.compile(r"(?i)(API_?KEY|TOKEN|BEARER|SECRET|PASSWORD|PASSWD|CREDENTIAL|AUTH_CONTENT)")
END_WORDS = ("end", "back", "quit", "exit", "bitir", "geri", "cik", "cikis", "конец", "назад")
ACCOUNT, PLAN, MODEL = ("account", "email", "user"), ("tier", "plan"), ("model", "modelId")
# A turn's token counts by the names they come under: ACP's usage, the same in snake case, Gemini's usageMetadata.
TOKENS = (("input", ("inputTokens", "input_tokens", "promptTokenCount")),
          ("output", ("outputTokens", "output_tokens", "candidatesTokenCount")),
          ("thought", ("thoughtTokens", "thought_tokens", "thinking_tokens", "thoughtsTokenCount")),
          ("cached", ("cachedReadTokens", "cache_read_tokens", "cachedContentTokenCount")),
          ("cache_write", ("cachedWriteTokens", "cache_write_tokens")),
          ("total", ("totalTokens", "total_tokens", "totalTokenCount")))
# How the chat noted a model chosen in the menu (Session.choose_model): an answer kept before 2026-11-21 holds no
# model of its own, and takes the one chosen before it in its session.
CHOSEN = re.compile(r"^(\w+) model chosen: (.*) \(([^()]*)\)$")
STOPS = ("max_tokens", "max_turn_requests", "refusal", "cancelled")
NO_WINDOW: dict[str, Any] = ({"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)} if os.name == "nt" else
                             {"start_new_session": True})
YES = ("yes", "y", "evet", "e", "да", "д")
# An effort level a CLI takes on its command line (grok's `--reasoning-effort <EFFORT>`): only a value its model
# reports, and only one of this shape.
FLAG_VALUE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$")


@dataclass(frozen=True)
class Agent:
    """An official CLI whose ACP server the chat talks to. `key` names it in the chat's records and on the role line;
    `paid_routes` are the variables that move it to a paid route (local-ai-accounts' BLOCKED_PREFIXES for it, or the
    ones its docs name), never passed to it; `login` is its own sign-in step, the arguments after the program (none:
    the program itself, run in a terminal), used only when its help names `login_check` if one is given, and
    `login_how` (a TEXT key) says how it signs in; `credit_text`: before the first message, the owner's own word for
    the session that no extra credit can be spent (None: not asked); `cost_text` and `note_text`: its cost line and its
    /models note; `effort_flag`: the CLI's own start flag for a turn's effort, put before its last argument (grok's
    `--reasoning-effort`, in `grok agent --help` of 1.0.92), used with the levels the chosen model reports; None: none
    (an ACP option of category thought_level, when a session reports one, is used either way). Its setup (the owner's
    request of 2026-11-26, local_setup): `also`, the other names it is found as after `program`, in that order; `page`
    and `windows`, its official install page and Windows (PowerShell) command, as its documents give them;
    `sign_in_page`, the official page that documents its sign-in (the setup help's documentation item; else `page`).
    Its models when its session lists none (the owner's request of 2026-11-26, local_acp_models): `list_models`, the
    arguments of its official CLI list (no model call; none: it has none); `model_flag`, its start flag for a model,
    used only when the installed version's help names it and taken only when the session reports the model back.
    How its sign-in goes (the owner's request of 2026-11-27, local_sign_in): `login_output`, ADDRESS when its installed
    version was read to print the address of the attempt as plain lines, else SCREEN (its own screen, in this
    terminal); `opens_browser`, whether it opens that address itself; `browser_env`, variables that stop it from doing
    so, as read in its installed code, so that the chat opens the address and knows whether the browser opened.
    What it says instead of an answer (the owner's request of 2026-11-27, local_acp_models): `plan_notices`, replies
    a real session gave as a whole in place of an answer, each a plan block when it is the reply's only text;
    `model_screen`, its own interactive screen's command for its models, plan and credits and the one that leaves it
    (Qoder's `/model` and `/exit`, read in the installed Qoder CLI 1.1.99), said to the user when its ACP session and
    its CLI list give no model (none: it has none known here)."""
    key: str
    program: str
    args: tuple[str, ...]
    title: str
    prompt: str
    paid_routes: tuple[str, ...]
    login: tuple[str, ...]
    login_check: str | None
    credit_text: str | None
    cost_text: str
    note_text: str
    effort_flag: str | None = None
    also: tuple[str, ...] = ()
    page: str = ""
    windows: str = ""
    login_how: str = "how_browser"
    sign_in_page: str = ""
    list_models: tuple[str, ...] = ()
    model_flag: str | None = None
    login_output: str = local_sign_in.SCREEN
    opens_browser: bool | None = None
    browser_env: tuple[tuple[str, str], ...] = ()
    plan_notices: tuple[str, ...] = ()
    model_screen: tuple[str, ...] = ()

    @property
    def programs(self) -> tuple[str, ...]:
        """The names it is looked for as, in order: a name found anywhere in PATH wins over the next name."""
        return (self.program, *self.also)


# The installed versions' own ACP servers: agy 1.5.11's `agy acp` (2026-11-20); grok 1.0.77's `grok agent stdio`
# (2026-11-21), with `--no-leader` so that it starts its own agent, not a shared leader process that outlives the chat.
# Then, from the providers' docs and Zed's ACP registry (2026-11-21; not installed here yet, so not run): Kimi Code
# `kimi acp`; Qwen Code `qwen --acp`; Cursor `agent acp`, found only as `cursor-agent` (grok's folder holds an
# `agent.exe` of its own); MiniMax Code `mcode acp`. None of them reports a plan or a credit, so each but Antigravity
# asks for the owner's word first. GLM: no official agent. Qoder (the owner's request of 2026-11-26; docs.qoder.com
# and docs.qoder.cn read that day): Qoder Global is `qoder --acp`, signed in with `qoder login`, and `qodercli` (the
# name local-ai-accounts' own Qoder adapter also knows) is still found; Qoder CN is `qodercn --acp`, signed in with
# `qodercn login`, and its older `qoderclicn` (Qoder CN 1.1.98 installs it beside `qodercn`'s dispatcher) is still
# found. The two share no program, key or record. Each one's page and Windows command: its documents, 2026-11-26.
# Their models (the owner's request of 2026-11-26): each CLI reference documents `--list-models` ("List available
# models and exit") and `-m, --model`; their ACP pages document `qoder login` / `qodercn login`, the sign-in this chat
# runs (docs.qoder.com and docs.qoder.cn, read that day). Qoder CLI 1.1.99 and Qoder CN 1.1.98, as read in their
# installed bundles that day (not run): the session's `model` option may come empty and be filled later
# (config_option_update), `--list-models` prints "MODEL" then a name a line, and the help names `-m, --model <model>`
# ("Default and New Models use model name; Custom uses modelID") but takes any unknown option silently, so a model
# given at start counts only once the session reports it back. Their sign-in (the owner's request of 2026-11-27; the
# same code in both installed versions, read and not run): `login` prints "Please open the following URL in your
# browser to sign in:", the address of the attempt on a line of its own, "Waiting for browser authorization...", then
# opens the browser itself unless BROWSER is "www-browser" (or CI or SSH_CONNECTION is set), and ends with "Login
# successful! Welcome, <name>." or "Login failed: ..."; already signed in, it says "Already logged in as <name>." and
# that `qoder logout` comes first. The chat gives it that BROWSER, so that the chat opens the address itself and knows
# whether the browser opened. Every other agent's sign-in stays its own screen (its output not read in an installed
# version: agy's `acp --login` included). The owner's real Cursor session of 2026-11-27 (kimi-k3, then grok-4.7
# selected) answered "hi" with nothing but "Upgrade your plan to continue" (stop reason end_turn, no token counts):
# Cursor's plan notice. Qoder CLI 1.1.99, read in its installed bundle that day (not run): its own `/model` command
# ("Set or manage model configuration") and `/quit` (also `/exit`, "Exit the application"); `--list-models` "List
# available models for the current user"; no start flag opens the model screen by itself.
AGENTS = {
    "antigravity": Agent("antigravity", "agy", ("acp",), "Antigravity", "antigravity> ",
                         ("GEMINI_", "GOOGLE_", "AGY_", "VERTEX"), ("acp", "--login"), "--login", None,
                         "cost_antigravity", "item_note_antigravity",
                         page="https://antigravity.google/docs/getting-started",
                         windows="irm https://antigravity.google/cli/install.ps1 | iex", login_how="how_google"),
    "grok": Agent("grok", "grok", ("agent", "--no-leader", "stdio"), "Grok Build", "grok> ", ("XAI_", "GROK_"), (),
                  None, "credits_grok", "cost_grok", "item_note_cli", "--reasoning-effort",
                  page="https://docs.x.ai/build/overview", windows="irm https://x.ai/cli/install.ps1 | iex",
                  login_how="how_first_run"),
    "kimi": Agent("kimi", "kimi", ("acp",), "Kimi Code", "kimi> ", ("KIMI_", "MOONSHOT_"), (), None, "credits_kimi",
                  "cost_kimi", "item_note_cli",
                  page="https://www.kimi.com/code/docs/en/kimi-code-cli/guides/getting-started",
                  windows="irm https://code.kimi.com/kimi-code/install.ps1 | iex", login_how="how_slash_login"),
    "qoder": Agent("qoder", "qoder", ("--acp",), "Qoder Global", "qoder> ", ("QODER_",), ("login",), None,
                   "credits_generic", "cost_generic", "item_note_cli", also=("qodercli",),
                   page="https://docs.qoder.com/cli/installation", windows="irm https://qoder.com/install.ps1 | iex",
                   sign_in_page="https://docs.qoder.com/cli/acp", list_models=("--list-models",),
                   model_flag="--model", login_output=local_sign_in.ADDRESS, opens_browser=True,
                   browser_env=(("BROWSER", "www-browser"),), model_screen=("/model", "/exit")),
    "qodercn": Agent("qodercn", "qodercn", ("--acp",), "Qoder CN", "qodercn> ", ("QODER_", "QODERCN_"), ("login",),
                     None, "credits_generic", "cost_generic", "item_note_cli", also=("qoderclicn",),
                     page="https://docs.qoder.cn/cli/installation",
                     windows="irm https://static.qoder.com.cn/qoder-cli-cn/install.ps1 | iex",
                     sign_in_page="https://docs.qoder.cn/cli/acp", list_models=("--list-models",),
                     model_flag="--model", login_output=local_sign_in.ADDRESS, opens_browser=True,
                     browser_env=(("BROWSER", "www-browser"),), model_screen=("/model", "/exit")),
    "qwen": Agent("qwen", "qwen", ("--acp",), "Qwen Code", "qwen> ", ("OPENAI_", "DASHSCOPE_", "QWEN_"), (), None,
                  "credits_generic", "cost_generic", "item_note_cli",
                  page="https://qwenlm.github.io/qwen-code-docs/en/users/quickstart/",
                  windows="irm https://qwen-code-assets.oss-cn-hangzhou.aliyuncs.com/installation/"
                          "install-qwen-standalone.ps1 | iex", login_how="how_slash_auth"),
    "cursor": Agent("cursor", "cursor-agent", ("acp",), "Cursor", "cursor> ", ("CURSOR_",), ("login",), None,
                    "credits_cursor", "cost_cursor", "item_note_cli", page="https://cursor.com/docs/cli/installation",
                    windows="irm 'https://cursor.com/install?win32=true' | iex",
                    plan_notices=("Upgrade your plan to continue",)),
    "minimax": Agent("minimax", "mcode", ("acp",), "MiniMax Code", "minimax> ", ("MINIMAX_", "ANTHROPIC_"),
                     ("login",), None, "credits_generic", "cost_generic", "item_note_cli",
                     page="https://code.minimax.io/docs/cli/quick-start",
                     windows="irm https://filecdn.minimax.chat/public/install.ps1 | iex"),
}

# What the sessions say in the user's language. {program} (agy, grok), {agent_name} (Antigravity, Grok Build) and
# {item} (the /models item) are each agent's own, filled in by Session.text and say(); the Turkish lines take no suffix
# after them, so that every name reads right.
TEXT: dict[str, dict[str, str]] = {
    "item_antigravity": {"en": "Antigravity chat", "tr": "Antigravity sohbeti", "ru": "Чат Antigravity"},
    "item_note_antigravity": {"en": "the official agy, directly: not the task flow",
                              "tr": "resmî agy, doğrudan: görev akışı değil",
                              "ru": "официальный agy напрямую: не поток задач"},
    "item_note_cli": {"en": "the official {program} CLI, directly: not the task flow",
                      "tr": "resmî {program} CLI, doğrudan: görev akışı değil",
                      "ru": "официальный {program} CLI напрямую: не поток задач"},
    # How each signs in (its Agent's login_how), after its sign-in command in the setup help (local_setup).
    "how_browser": {"en": "opens your browser", "tr": "tarayıcınızı açar", "ru": "открывает браузер"},
    "how_google": {"en": "signs in with Google in your browser", "tr": "tarayıcınızda Google ile oturum açar",
                   "ru": "вход через Google в браузере"},
    "how_first_run": {"en": "its first start opens your browser", "tr": "ilk açılışı tarayıcınızı açar",
                      "ru": "первый запуск открывает браузер"},
    "how_slash_login": {"en": "type /login in it (a device code)", "tr": "içinde /login yazın (cihaz kodu)",
                        "ru": "наберите в нём /login (код устройства)"},
    "how_slash_auth": {"en": "type /auth in it", "tr": "içinde /auth yazın", "ru": "наберите в нём /auth"},
    "dotenv": {"en": "! this project holds dotenv files ({names}): {program} can read them if it chooses (the chat's "
                     "questions refuse such a folder); none is opened here",
               "tr": "! bu projede dotenv dosyaları var ({names}): {program} isterse onları okuyabilir (sohbetin "
                     "soruları böyle bir klasörü reddeder); burada hiçbiri açılmaz",
               "ru": "! в проекте есть файлы dotenv ({names}): {program} может их прочитать (вопросы чата такую "
                     "папку отклоняют); здесь ни один не открывается"},
    "starting": {"en": "starting {command}, the official {agent_name} CLI (ACP over stdio); nothing is sent until "
                       "you type…",
                 "tr": "{command} başlatılıyor, resmî {agent_name} CLI (stdio üzerinden ACP); siz yazana dek hiçbir "
                       "şey gönderilmez…",
                 "ru": "запуск {command}, официального {agent_name} CLI (ACP через stdio); ничего не отправляется, "
                       "пока вы не напишете…"},
    "start_failed": {"en": "! {program} could not be started: {why}; nothing was sent",
                     "tr": "! {program} başlatılamadı: {why}; hiçbir şey gönderilmedi",
                     "ru": "! не удалось запустить {program}: {why}; ничего не отправлено"},
    "protocol": {"en": "! {program} speaks ACP version {version}, this chat version 1: closed, nothing was sent",
                 "tr": "! {program} ACP sürüm {version} konuşuyor, bu sohbet sürüm 1: kapatıldı, hiçbir şey "
                       "gönderilmedi",
                 "ru": "! {program} говорит на ACP версии {version}, этот чат — на версии 1: закрыто, ничего не "
                       "отправлено"},
    "session_failed": {"en": "! {program} did not open a session: {why}; nothing was sent",
                       "tr": "! {program} oturum açmadı: {why}; hiçbir şey gönderilmedi",
                       "ru": "! {program} не открыл сессию: {why}; ничего не отправлено"},
    "timeout": {"en": "no answer to {method} within {seconds} s",
                "tr": "{method} isteğine {seconds} sn içinde yanıt yok", "ru": "нет ответа на {method} за {seconds} с"},
    "exit_code": {"en": "its process ended, exit code {code}", "tr": "süreci bitti, çıkış kodu {code}",
                  "ru": "его процесс завершился, код {code}"},
    "output_closed": {"en": "its output closed", "tr": "çıktısı kapandı", "ru": "его вывод закрылся"},
    "sign_in": {"en": "{program} needs a sign-in ({why}). Its own sign-in step, in a terminal: {command} — then choose "
                      "\"{item}\" again. Nothing was signed in or sent here.",
                "tr": "{program} oturum açılmasını istiyor ({why}). Kendi giriş adımı, bir terminalde: {command} — "
                      "sonra \"{item}\" öğesini yeniden seçin. Burada oturum açılmadı, hiçbir şey gönderilmedi.",
                "ru": "{program} требует входа ({why}). Его собственный шаг входа, в терминале: {command} — затем "
                      "снова выберите «{item}». Здесь вход не выполнялся и ничего не отправлялось."},
    "sign_in_methods": {"en": "  {program}'s sign-in methods, as it reports them: {names}",
                        "tr": "  {program} programının bildirdiği giriş yöntemleri: {names}",
                        "ru": "  способы входа, как их сообщает {program}: {names}"},
    "header": {"en": "{agent} · account: {account} · plan: {plan}", "tr": "{agent} · hesap: {account} · plan: {plan}",
               "ru": "{agent} · аккаунт: {account} · план: {plan}"},
    "cost_antigravity": {"en": "  cost: not reported by agy (your plan's quota; billed if agy's own settings use an "
                               "API key or AI credits)",
                         "tr": "  maliyet: agy bildirmiyor (planınızın kotası; agy programının kendi ayarları API "
                               "anahtarı ya da AI kredisi kullanıyorsa ücretli)",
                         "ru": "  стоимость: agy не сообщает (квота вашего плана; платно, если настройки agy "
                               "используют API-ключ или AI-кредиты)"},
    "cost_grok": {"en": "  cost: not reported by grok (your plan's weekly usage; past it, xAI spends bought Extra "
                        "Usage credits or Auto Top Up)",
                  "tr": "  maliyet: grok bildirmiyor (planınızın haftalık kullanımı; o bitince xAI satın alınmış "
                        "Extra Usage kredilerini ya da Auto Top Up'ı harcar)",
                  "ru": "  стоимость: grok не сообщает (недельный лимит вашего плана; сверх него xAI тратит "
                        "купленные кредиты Extra Usage или Auto Top Up)"},
    "credits_grok": {"en": "Before anything is sent: grok reports nothing of your plan or credits, and xAI spends "
                           "bought "
                      "Extra Usage credits or Auto Top Up once a plan's weekly usage is used up. Check grok.com → "
                      "Settings → Usage: no credit balance and Auto Top Up off. Is that so? (yes / no)",
                "tr": "Bir şey gönderilmeden önce: grok planınızı ve kredilerinizi bildirmiyor; xAI, planın haftalık "
                      "kullanımı bitince satın alınmış Extra Usage kredilerini ya da Auto Top Up'ı harcar. grok.com "
                      "→ Settings → Usage sayfasına bakın: kredi bakiyesi yok ve Auto Top Up kapalı. Öyle mi? "
                      "(evet / hayır)",
                "ru": "Прежде чем что-то отправить: grok не сообщает ни план, ни кредиты, а xAI тратит купленные "
                      "кредиты Extra Usage или Auto Top Up, когда недельный лимит плана исчерпан. Проверьте grok.com "
                      "→ Settings → Usage: баланса кредитов нет и Auto Top Up выключен. Это так? (да / нет)"},
    "credits_kimi": {"en": "Before anything is sent: kimi reports nothing of your plan or credits, and Kimi spends an "
                           "Extra Usage balance once the plan's quota is used up, when Extra Usage is on. Check the "
                           "Kimi "
                           "Code Console: Extra Usage off and no balance. Is that so? (yes / no)",
                     "tr": "Bir şey gönderilmeden önce: kimi planınızı ve kredilerinizi bildirmiyor; Kimi, Extra Usage "
                           "açıksa planın kotası bitince Extra Usage bakiyesinden harcar. Kimi Code Console'a bakın: "
                           "Extra Usage kapalı ve bakiye yok. Öyle mi? (evet / hayır)",
                     "ru": "Прежде чем что-то отправить: kimi не сообщает ни план, ни кредиты, а Kimi тратит баланс "
                           "Extra Usage, когда квота плана исчерпана и Extra Usage включён. Проверьте Kimi Code "
                           "Console: "
                           "Extra Usage выключен и баланса нет. Это так? (да / нет)"},
    "credits_cursor": {"en": "Before anything is sent: cursor-agent reports nothing of your plan or credits, and "
                             "Cursor "
                             "bills additional usage beyond the plan at API prices (its spend limit is not enforced at "
                             "once). Check cursor.com's dashboard: additional (on-demand) usage off. Is that so? (yes "
                             "/ no)",
                       "tr": "Bir şey gönderilmeden önce: cursor-agent planınızı ve kredilerinizi bildirmiyor; Cursor "
                             "plan dışı ek kullanımı API fiyatlarıyla ücretlendirir (harcama sınırı anında "
                             "uygulanmaz). cursor.com panosuna bakın: ek (on-demand) kullanım kapalı. Öyle mi? (evet / "
                             "hayır)",
                       "ru": "Прежде чем что-то отправить: cursor-agent не сообщает ни план, ни кредиты, а Cursor "
                             "берёт плату за дополнительное использование сверх плана по ценам API (лимит трат "
                             "применяется не сразу). Проверьте панель cursor.com: дополнительное (on-demand) "
                             "использование выключено. Это так? (да / нет)"},
    "credits_generic": {"en": "Before anything is sent: {program} reports nothing of your plan or credits, and what "
                              "{agent_name} charges beyond the plan was not read in its documents here. Check your "
                              "{agent_name} account's billing settings: nothing beyond the plan can be charged (no "
                              "extra credits, no pay-as-you-go). Is that so? (yes / no)",
                        "tr": "Bir şey gönderilmeden önce: {program} planınızı ve kredilerinizi bildirmiyor; plan dışı "
                              "ücret kuralı burada {agent_name} belgelerinden okunmadı. {agent_name} hesabınızın ödeme "
                              "ayarlarına bakın: plan dışında hiçbir şey ücretlendirilemez (ek kredi yok, kullandıkça "
                              "öde yok). Öyle mi? (evet / hayır)",
                        "ru": "Прежде чем что-то отправить: {program} не сообщает ни план, ни кредиты, а правила "
                              "оплаты сверх плана здесь по документам {agent_name} не проверены. Проверьте настройки "
                              "оплаты аккаунта {agent_name}: сверх плана ничего не может списываться (без доп. "
                              "кредитов и оплаты по факту). Это так? (да / нет)"},
    "cost_kimi": {"en": "  cost: not reported by kimi (your plan's quota; past it, Kimi spends an Extra Usage balance "
                        "only when Extra Usage is on)",
                  "tr": "  maliyet: kimi bildirmiyor (planınızın kotası; o bitince Kimi yalnız Extra Usage açıksa "
                        "Extra Usage bakiyesinden harcar)",
                  "ru": "  стоимость: kimi не сообщает (квота вашего плана; сверх неё Kimi тратит баланс Extra Usage, "
                        "только если Extra Usage включён)"},
    "cost_cursor": {"en": "  cost: not reported by cursor-agent (your plan's usage; past it, Cursor bills additional "
                          "usage at API prices when it is on)",
                    "tr": "  maliyet: cursor-agent bildirmiyor (planınızın kullanımı; o bitince Cursor, ek kullanım "
                          "açıksa API fiyatlarıyla ücretlendirir)",
                    "ru": "  стоимость: cursor-agent не сообщает (использование вашего плана; сверх него Cursor берёт "
                          "плату по ценам API, если дополнительное использование включено)"},
    "cost_generic": {"en": "  cost: not reported by {program} (what is charged beyond the plan: not read here)",
                     "tr": "  maliyet: {program} bildirmiyor (plan dışı ücret kuralı burada okunmadı)",
                     "ru": "  стоимость: {program} не сообщает (правила оплаты сверх плана здесь не проверены)"},
    "credits_prompt": {"en": "confirm> ", "tr": "onay> ", "ru": "подтвердить> "},
    "credits_not_sent": {"en": "nothing was sent: whether extra credits could be spent is not settled (the session is "
                               "closed)",
                         "tr": "hiçbir şey gönderilmedi: ek kredi harcanıp harcanamayacağı belli değil (oturum "
                               "kapandı)",
                         "ru": "ничего не отправлено: не ясно, могут ли тратиться дополнительные кредиты (сессия "
                               "закрыта)"},
    "mode": {"en": "  mode: {mode} (as {program} reports it)", "tr": "  mod: {mode} ({program} programının bildirdiği)",
             "ru": "  режим: {mode} (как сообщает {program})"},
    "unknown": {"en": "unknown", "tr": "bilinmiyor", "ru": "неизвестно"},
    "models_title": {"en": "{agent_name} · {agent}: which model?", "tr": "{agent_name} · {agent}: hangi model?",
                     "ru": "{agent_name} · {agent}: какая модель?"},
    "no_model_choice": {"en": "{program} reports no model choice for this session: it answers with its own (model: "
                              "unknown)",
                        "tr": "{program} bu oturum için model seçeneği bildirmiyor: kendi modeliyle yanıtlar (model: "
                              "bilinmiyor)",
                        "ru": "{program} не сообщает выбора модели для этой сессии: отвечает своей (модель: "
                              "неизвестно)"},
    "model_set": {"en": "{agent_name} model → {name}", "tr": "{agent_name} modeli → {name}",
                  "ru": "Модель {agent_name} → {name}"},
    "model_refused": {"en": "! {program} did not take {name}: {why}; no other model is chosen for you",
                      "tr": "! {program} {name} modelini almadı: {why}; sizin yerinize başka model seçilmez",
                      "ru": "! {program} не принял {name}: {why}; другая модель за вас не выбирается"},
    "kept": {"en": "{program} kept {current}", "tr": "{program} {current} modelinde kaldı",
             "ru": "{program} оставил {current}"},
    # The effort (thinking level) after the model (the owner's request of 2026-11-21): an ACP option of category
    # thought_level when the session reports one, else the CLI's own start flag with the levels its model reports.
    "effort_title": {"en": "{agent_name} · {model}: which effort (thinking level)?",
                     "tr": "{agent_name} · {model}: hangi effort (düşünme düzeyi)?",
                     "ru": "{agent_name} · {model}: какой effort (уровень размышления)?"},
    "effort_default": {"en": "Default", "tr": "Varsayılan", "ru": "По умолчанию"},
    "effort_default_now": {"en": "{program}'s own setting, now {current} as it reports it; nothing is sent",
                           "tr": "{program} programının kendi ayarı, bildirdiğine göre şu an {current}; hiçbir şey "
                                 "gönderilmez",
                           "ru": "собственная настройка {program}, сейчас {current} по его данным; ничего не "
                                 "отправляется"},
    "effort_default_start": {"en": "{program}'s own setting; nothing is given at its start{default}",
                             "tr": "{program} programının kendi ayarı; başlarken hiçbir şey verilmez{default}",
                             "ru": "собственная настройка {program}; при запуске ничего не передаётся{default}"},
    "effort_its_default": {"en": " (it names {level} as the model's default)",
                           "tr": " (modelin varsayılanı olarak {level} bildiriyor)",
                           "ru": " (называет {level} по умолчанию для модели)"},
    "effort_max_missing": {"en": "not offered by {program} for this model (its highest: {top}); never lowered to "
                                 "another level",
                           "tr": "{program} bu model için sunmuyor (en yükseği: {top}); asla başka bir düzeye "
                                 "düşürülmez",
                           "ru": "{program} не предлагает для этой модели (высший уровень: {top}); никогда не "
                                 "понижается до другого"},
    "effort_kept_gone": {"en": "  ! your earlier effort {level} for {model} is not offered now: choose again",
                         "tr": "  ! {model} için önceki effort seçiminiz {level} şimdi sunulmuyor: yeniden seçin",
                         "ru": "  ! ваш прежний effort {level} для {model} сейчас не предлагается: выберите снова"},
    "effort_none": {"en": "  effort: {program} reports no thinking level for this session or model: its own setting "
                          "is used",
                    "tr": "  effort: {program} bu oturum ya da model için düşünme düzeyi bildirmiyor: kendi ayarı "
                          "kullanılır",
                    "ru": "  effort: {program} не сообщает уровня размышления для этой сессии или модели: "
                          "используется его собственная настройка"},
    "effort_set": {"en": "{agent_name} effort → {name} ({program} reports it as this session's setting)",
                   "tr": "{agent_name} effort → {name} ({program} bunu bu oturumun ayarı olarak bildiriyor)",
                   "ru": "Effort {agent_name} → {name} ({program} сообщает это как настройку сессии)"},
    "effort_refused": {"en": "! {program} did not take effort {name}: {why}; no other level is chosen for you",
                       "tr": "! {program} {name} effort düzeyini almadı: {why}; sizin yerinize başka düzey seçilmez",
                       "ru": "! {program} не принял effort {name}: {why}; другой уровень за вас не выбирается"},
    "effort_restarting": {"en": "starting {program} again with {flag} {value} (the CLI's own start flag)…",
                          "tr": "{program} {flag} {value} ile yeniden başlatılıyor (CLI'ın kendi başlangıç bayrağı)…",
                          "ru": "повторный запуск {program} с {flag} {value} (собственный флаг запуска CLI)…"},
    "effort_restarting_default": {"en": "starting {program} again without {flag} (its own setting)…",
                                  "tr": "{program} {flag} olmadan yeniden başlatılıyor (kendi ayarı)…",
                                  "ru": "повторный запуск {program} без {flag} (его собственная настройка)…"},
    "effort_started": {"en": "{agent_name} effort → {name}: given at start ({flag} {value}); {program} does not "
                             "report it back",
                       "tr": "{agent_name} effort → {name}: başlarken verildi ({flag} {value}); {program} bunu geri "
                             "bildirmiyor",
                       "ru": "Effort {agent_name} → {name}: передан при запуске ({flag} {value}); {program} не "
                             "сообщает его обратно"},
    "effort_model_lost": {"en": "! {program}, started again, did not take the model {name}: {why}; nothing was sent "
                                "(the session is closed)",
                          "tr": "! yeniden başlatılan {program} {name} modelini almadı: {why}; hiçbir şey "
                                "gönderilmedi (oturum kapandı)",
                          "ru": "! {program} после перезапуска не принял модель {name}: {why}; ничего не отправлено "
                                "(сессия закрыта)"},
    "effort_answer_config": {"en": "  effort: {name} — {program}'s session setting when sent, as it reports it",
                             "tr": "  effort: {name} — gönderilirken {program} oturumunun ayarı, bildirdiğine göre",
                             "ru": "  effort: {name} — настройка сессии {program} при отправке, по его данным"},
    "effort_answer_start": {"en": "  effort: {name} — given at start ({flag} {value}); {program} does not report it "
                                  "back",
                            "tr": "  effort: {name} — başlarken verildi ({flag} {value}); {program} bunu geri "
                                  "bildirmiyor",
                            "ru": "  effort: {name} — передан при запуске ({flag} {value}); {program} не сообщает "
                                  "его обратно"},
    "effort_answer_changed": {"en": "  ! effort: {name} was chosen, but {program} reports {current} when sent",
                              "tr": "  ! effort: {name} seçilmişti, ama gönderilirken {program} {current} bildiriyor",
                              "ru": "  ! effort: выбран {name}, но при отправке {program} сообщает {current}"},
    "effort_kept": {"en": "{program} still reports {current}", "tr": "{program} hâlâ {current} bildiriyor",
                    "ru": "{program} по-прежнему сообщает {current}"},
    "not_listed": {"en": "it is not in the list it reports now", "tr": "şu an bildirdiği listede yok",
                   "ru": "его нет в списке, который он сообщает сейчас"},
    "nothing_changed": {"en": "nothing changed", "tr": "hiçbir şey değişmedi", "ru": "ничего не изменилось"},
    # Said when a folder's chat already holds messages to this agent (the owner's word of 2026-11-24): its session is
    # not continued (session/load is not used), so only the chat's own record keeps them.
    "new_session": {"en": "a new {agent_name} session: its earlier {count} message(s) in this folder are kept here "
                          "only (the local history); {program} does not see them, and nothing is sent again",
                    "tr": "yeni bir {agent_name} oturumu: bu klasördeki önceki {count} mesajı yalnız burada kayıtlı "
                          "(yerel geçmiş); {program} bunları görmez ve hiçbiri yeniden gönderilmez",
                    "ru": "новая сессия {agent_name}: прежние сообщения в этой папке ({count}) сохранены только здесь "
                          "(локальная история); {program} их не видит, и ничего не отправляется повторно"},
    "ready": {"en": "{agent_name} session: only what you type is sent, once; {program}'s permission requests are yours "
                    "to decide. /models chooses the model (nothing is sent), /end goes back to the chat.",
              "tr": "{agent_name} oturumu: yalnız yazdığınız gönderilir, bir kez; {program} programının izin "
                    "isteklerine siz karar verirsiniz. /models modeli seçer (hiçbir şey gönderilmez), /end sohbete "
                    "döner.",
              "ru": "Сессия {agent_name}: отправляется только то, что вы пишете, один раз; запросы разрешений "
                    "{program} решаете вы. /models выбирает модель (ничего не отправляется), /end — назад в чат."},
    "slash": {"en": "/{name} is not a command here, and it was not sent. /models chooses the model, /end goes back to "
                    "the chat; any other line is sent to {agent_name}.",
              "tr": "/{name} burada bir komut değil ve gönderilmedi. /models modeli seçer, /end sohbete döner; başka "
                    "her satır {agent_name} oturumuna gönderilir.",
              "ru": "/{name} здесь не команда, и она не отправлена. /models выбирает модель, /end — назад в чат; любая "
                    "другая строка уходит в {agent_name}."},
    "tool_failed": {"en": "  · {title}: failed", "tr": "  · {title}: başarısız", "ru": "  · {title}: ошибка"},
    "model_alone": {"en": "  model: {selected} — The answering model was not reported separately.",
                    "tr": "  model: {selected} — Yanıtlayan model ayrıca bildirilmedi.",
                    "ru": "  модель: {selected} — Отвечавшая модель отдельно не сообщена."},
    "model_both": {"en": "  model: {selected} · reported by ACP: {reported}{same}",
                   "tr": "  model: {selected} · ACP'nin bildirdiği: {reported}{same}",
                   "ru": "  модель: {selected} · по данным ACP: {reported}{same}"},
    "same": {"en": " (the same)", "tr": " (aynı)", "ru": " (та же)"},
    "model_differ": {"en": "  ! two models: selected when sent: {selected} · answered, as ACP reports it: {reported}",
                     "tr": "  ! iki ayrı model: gönderilirken seçili olan {selected} · ACP'ye göre yanıtlayan "
                           "{reported}",
                     "ru": "  ! две разные модели: при отправке выбрана {selected} · по данным ACP ответила "
                           "{reported}"},
    "answers_n": {"en": "answers: {n}", "tr": "yanıt: {n}", "ru": "ответов: {n}"},
    "tokens_line": {"en": "  tokens: {tokens}", "tr": "  token: {tokens}", "ru": "  токены: {tokens}"},
    "not_reported": {"en": "not reported", "tr": "bildirilmedi", "ru": "не сообщено"},
    "partial": {"en": "{value} (reported by {k} of {n} answers)", "tr": "{value} (bildiren: {k}/{n} yanıt)",
                "ru": "{value} (сообщили {k} из {n} ответов)"},
    "cost_reported": {"en": " · cost: {cost}, as {program} reports it",
                      "tr": " · maliyet: {cost}, {program} programının bildirdiği",
                      "ru": " · стоимость: {cost}, как сообщает {program}"},
    "tok_input": {"en": "input", "tr": "girdi", "ru": "вход"},
    "tok_output": {"en": "output", "tr": "çıktı", "ru": "выход"},
    "tok_thought": {"en": "thinking", "tr": "düşünme", "ru": "рассуждение"},
    "tok_cached": {"en": "cache read", "tr": "önbellek", "ru": "кэш"},
    "tok_cache_write": {"en": "cache write", "tr": "önbelleğe yazma", "ru": "запись в кэш"},
    "tok_total": {"en": "total", "tr": "toplam", "ru": "всего"},
    "stop_max_tokens": {"en": "  (the answer stopped at its length limit)", "tr": "  (yanıt uzunluk sınırında durdu)",
                        "ru": "  (ответ остановился на пределе длины)"},
    "stop_max_turn_requests": {"en": "  ({program} stopped: too many steps in one turn)",
                               "tr": "  ({program} durdu: bir turda çok fazla adım)",
                               "ru": "  ({program} остановился: слишком много шагов за ход)"},
    "stop_refusal": {"en": "  ({program} refused to answer)", "tr": "  ({program} yanıtlamayı reddetti)",
                     "ru": "  ({program} отказался отвечать)"},
    "stop_cancelled": {"en": "  (cancelled)", "tr": "  (iptal edildi)", "ru": "  (отменено)"},
    "failed": {"en": "! {program} did not answer: {why}; nothing is sent again",
               "tr": "! {program} yanıt vermedi: {why}; hiçbir şey yeniden gönderilmez",
               "ru": "! {program} не ответил: {why}; ничего не отправляется повторно"},
    "cut": {"en": "! the connection to {program} ended before its answer was complete: the message is not sent again; "
                  "the session is closed",
            "tr": "! {program} bağlantısı yanıt tamamlanmadan kesildi: mesaj yeniden gönderilmez; oturum kapandı",
            "ru": "! связь с {program} прервалась до конца ответа: сообщение не отправляется повторно; сессия "
                  "закрыта"},
    "ended_alone": {"en": "! {program} ended by itself ({why}): the session is closed",
                    "tr": "! {program} kendiliğinden kapandı ({why}): oturum kapandı",
                    "ru": "! {program} завершился сам ({why}): сессия закрыта"},
    "stopping": {"en": "stopping: {program} is asked to cancel this turn (session/cancel); nothing is sent again",
                 "tr": "durduruluyor: {program} programından bu turu iptal etmesi istendi (session/cancel); hiçbir "
                       "şey yeniden gönderilmez",
                 "ru": "остановка: {program} попросили отменить этот ход (session/cancel); ничего не отправляется "
                       "повторно"},
    "cancel_timeout": {"en": "! {program} did not end the turn within {seconds} s of the cancel: the session is "
                             "closed; nothing is sent again",
                       "tr": "! {program} iptalden sonra {seconds} sn içinde turu bitirmedi: oturum kapandı; hiçbir "
                             "şey yeniden gönderilmez",
                       "ru": "! {program} не завершил ход за {seconds} с после отмены: сессия закрыта; ничего не "
                             "отправляется повторно"},
    "permission": {"en": "! {agent_name} asks your permission: {title}",
                   "tr": "! {agent_name} izninizi istiyor: {title}",
                   "ru": "! {agent_name} просит разрешения: {title}"},
    "permission_title": {"en": "{agent_name} asks: {title}", "tr": "{agent_name} soruyor: {title}",
                         "ru": "{agent_name} спрашивает: {title}"},
    "kind_allow_once": {"en": "allow this once", "tr": "bu kez izin ver", "ru": "разрешить один раз"},
    "kind_allow_always": {"en": "allow from now on ({program} keeps it)",
                          "tr": "bundan sonra hep izin ver ({program} saklar)",
                          "ru": "разрешать и дальше ({program} запомнит)"},
    "kind_reject_once": {"en": "refuse this once", "tr": "bu kez reddet", "ru": "отклонить один раз"},
    "kind_reject_always": {"en": "refuse from now on ({program} keeps it)",
                           "tr": "bundan sonra hep reddet ({program} saklar)",
                           "ru": "отклонять и дальше ({program} запомнит)"},
    "esc_reject": {"en": "refuse this once", "tr": "bu kez reddet", "ru": "отклонить один раз"},
    "esc_cancel": {"en": "cancel the turn", "tr": "turu iptal et", "ru": "отменить ход"},
    "permission_keys": {"en": "↑↓ move · Enter choose · Esc: {esc}", "tr": "↑↓ gez · Enter seç · Esc: {esc}",
                        "ru": "↑↓ перемещение · Enter выбор · Esc: {esc}"},
    "permission_line": {"en": "the number chooses; Enter alone: {esc}", "tr": "numara seçer; yalnız Enter: {esc}",
                        "ru": "номер выбирает; пустой Enter: {esc}"},
    "cancelled_turn": {"en": "  → the turn is cancelled (session/cancel): {program} offered no refusal",
                       "tr": "  → tur iptal edildi (session/cancel): {program} reddetme seçeneği sunmadı",
                       "ru": "  → ход отменён (session/cancel): {program} не предложил отказа"},
    "number": {"en": "number> ", "tr": "numara> ", "ru": "номер> "},
    "no_number": {"en": "no {value} in the list: choose again", "tr": "listede {value} yok: yeniden seçin",
                  "ru": "в списке нет {value}: выберите снова"},
    "ended": {"en": "the {agent_name} session is closed; back in the chat (its model and roles are as they were)",
              "tr": "{agent_name} oturumu kapandı; sohbete dönüldü (sohbetin modeli ve rolleri olduğu gibi)",
              "ru": "сессия {agent_name} закрыта; снова в чате (его модель и роли прежние)"},
}
TEXT.update(local_acp_models.TEXT)                     # the model's lines, shared by every agent (no key in both)


# --- the program ------------------------------------------------------------------------------------------------------
def find_agy(env: Mapping[str, str], project: Path) -> str | None:
    return find_program("agy", env, project)


def find_program(program: str | Sequence[str], env: Mapping[str, str], project: Path) -> str | None:
    """An official CLI: the first `program` (program.exe, else npm's program.cmd, on Windows) in PATH's absolute
    folders, leaving out the project's folder and all under it and the current folder (where Windows would look
    first), so that a program planted there is never run; with several names, the first name found anywhere wins
    (Qoder CN's `qodercn` before its older `qoderclicn`); None when there is none."""
    path = next((value for key, value in env.items() if key.upper() == "PATH"), "") if os.name == "nt" else \
        env.get("PATH", "")
    keep_out = Path(project).resolve()
    try:
        here: Path | None = Path.cwd().resolve()
    except OSError:
        here = None
    folders = []
    for entry in (path or "").split(os.pathsep):
        entry = entry.strip().strip('"')
        if not entry or not Path(entry).is_absolute():
            continue
        try:
            folder = Path(entry).resolve()
        except OSError:
            continue
        if folder == here or folder == keep_out or keep_out in folder.parents:
            continue
        folders.append(folder)
    for each in ([program] if isinstance(program, str) else program):
        names = (f"{each}.exe", f"{each}.cmd") if os.name == "nt" else (each,)        # .cmd: npm's launcher
        for folder in folders:
            for name in names:
                if (folder / name).is_file():
                    return str(folder / name)
    return None


def agent_command(agent: Agent, env: Mapping[str, str], project: Path) -> list[str] | None:
    """How an agent's ACP server is started (`<agy> acp`, `<grok> agent --no-leader stdio`), with the file found for
    it (the one started: its detection and its start are this one command); None when there is no program where it is
    looked for."""
    found = find_program(agent.programs, env, project)
    return [found, *agent.args] if found else None


def agent_environment(env: Mapping[str, str], agent: Agent | None = None) -> dict[str, str]:
    """The chat's environment for an agent (Antigravity's by default), without the variables that move it to a paid
    route and without any whose name says it holds a secret."""
    blocked = (agent or AGENTS["antigravity"]).paid_routes
    return {name: value for name, value in env.items()
            if not name.upper().startswith(blocked) and not SECRET_NAME.search(name)}


def command_text(argv: Sequence[str]) -> str:
    """A command line as PowerShell takes it: the program quoted after "&", an argument with a space in quotes."""
    program, *args = argv
    return " ".join([f'& "{program}"', *(f'"{arg}"' if not arg or " " in arg else arg for arg in args)])


def fold(text: str) -> str:
    """As local_chat.fold: lower case, Turkish letters and accents as plain ones."""
    plain = unicodedata.normalize("NFKD", text.replace("ı", "i").replace("İ", "I"))
    return "".join(char for char in plain if not unicodedata.combining(char)).lower()


def short(value: Any, limit: int = 160) -> str:
    """Text agy gave, on one line, safe to print and not too long."""
    text = " ".join(printable(value).split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


# --- the connection ---------------------------------------------------------------------------------------------------
class Disconnected(Exception):
    """agy's output closed (its process ended) before what was waited for arrived."""


class AcpError(Exception):
    """An error answer (JSON-RPC's `error`): its code and its message, as agy gave them."""

    def __init__(self, error: Any) -> None:
        found = error if isinstance(error, Mapping) else {}
        self.code = found.get("code")
        self.message = printable(found.get("message") or "")        # whole, for a refusal's parts (local_acp_models)
        self.data = found.get("data")
        self.text = short(found.get("message") or error, 300)
        super().__init__(self.text)


class Connection:
    """One `agy acp` process: JSON-RPC messages written to its input, one per line; its own messages read on a thread
    of their own into `inbox`, which holds None once its output closed. Its error output is not kept."""

    def __init__(self, command: Sequence[str], cwd: Path, env: Mapping[str, str]) -> None:
        self.process = subprocess.Popen(list(command), cwd=str(cwd), env=dict(env), stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **NO_WINDOW)
        self.inbox: queue.Queue[dict[str, Any] | None] = queue.Queue()
        self.ended = False
        self.ids = itertools.count(1)
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()

    def _read(self) -> None:
        stream = self.process.stdout
        try:
            for raw in stream:
                try:
                    message = json.loads(raw.decode("utf-8"))
                except ValueError:
                    continue                                   # not a message (a line of a log): left out
                if isinstance(message, dict):
                    self.inbox.put(message)
        except (OSError, ValueError):
            pass
        finally:
            self.inbox.put(None)
            stream.close()

    def send(self, message: Mapping[str, Any]) -> None:
        data = (json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=True) + "\n").encode("ascii")
        try:
            self.process.stdin.write(data)
            self.process.stdin.flush()
        except (OSError, ValueError) as exc:
            raise Disconnected(str(exc)) from exc

    def call(self, method: str, params: Mapping[str, Any]) -> int:
        number = next(self.ids)
        self.send({"id": number, "method": method, "params": dict(params)})
        return number

    def notify(self, method: str, params: Mapping[str, Any]) -> None:
        self.send({"method": method, "params": dict(params)})

    def respond(self, number: Any, result: Any = None, error: Mapping[str, Any] | None = None) -> None:
        self.send({"id": number, **({"error": dict(error)} if error is not None else {"result": result})})

    def wait(self, number: int, on_message: Callable[[dict[str, Any]], None], timeout: float | None = None) -> Any:
        """The answer to request `number`: its result, or AcpError for its error; each message agy sends meanwhile
        goes to `on_message`. Disconnected when agy's output closes first; TimeoutError after `timeout` seconds."""
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            if self.ended:
                raise Disconnected("agy's output closed")
            try:
                message = self.inbox.get(timeout=POLL)
            except queue.Empty:
                if deadline is not None and time.monotonic() > deadline:
                    raise TimeoutError from None
                continue
            if message is None:
                self.ended = True
            elif "method" in message:
                on_message(message)
            elif message.get("id") == number:
                if "error" in message:
                    raise AcpError(message.get("error"))
                return message.get("result")
            # else: an answer to a request given up on (one that timed out): left out

    def request(self, method: str, params: Mapping[str, Any], on_message: Callable[[dict[str, Any]], None],
                timeout: float | None = None) -> Any:
        return self.wait(self.call(method, params), on_message, timeout)

    def pump(self, on_message: Callable[[dict[str, Any]], None], seconds: float, done: Callable[[], bool]) -> None:
        """What agy sends, to `on_message`, for up to `seconds` or until `done()` holds (a model list the session sends
        just after it opened)."""
        deadline = time.monotonic() + seconds
        while not done() and not self.ended:
            left = deadline - time.monotonic()
            if left <= 0:
                return
            try:
                message = self.inbox.get(timeout=min(POLL, left))
            except queue.Empty:
                continue
            if message is None:
                self.ended = True
            elif "method" in message:
                on_message(message)

    def drain(self, on_message: Callable[[dict[str, Any]], None]) -> None:
        """What agy sent while nothing was waited for (between two turns)."""
        while not self.ended:
            try:
                message = self.inbox.get_nowait()
            except queue.Empty:
                return
            if message is None:
                self.ended = True
            elif "method" in message:
                on_message(message)

    def close(self) -> None:
        """agy ended: its input closed (an ACP server then exits), else stopped."""
        try:
            self.process.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            self.process.wait(timeout=CLOSE_WAIT)
        except subprocess.TimeoutExpired:
            END_TREE(self.process)
            try:
                self.process.wait(timeout=CLOSE_WAIT)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        self.reader.join(timeout=CLOSE_WAIT)


# What the chat replaces in its tests: where each agent's program is found (by its key), and how it is started.
COMMANDS: dict[str, Any] = {key: (lambda env, project, agent=agent: agent_command(agent, env, project))
                            for key, agent in AGENTS.items()}
START: Any = Connection


# --- what agy reports -------------------------------------------------------------------------------------------------
def places(found: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """Where agy may report a value of its own: the answer itself, its `_meta`, and each vendor's entry in it."""
    meta = found.get("_meta") if isinstance(found.get("_meta"), Mapping) else {}
    return [found, meta, *(value for value in meta.values() if isinstance(value, Mapping))]


def reported(found: Any, names: Sequence[str]) -> str | None:
    """A value agy reports under one of `names`: a text, or a mapping's name, title or id (a capability's true or false
    is no value); None when it reports none."""
    if not isinstance(found, Mapping):
        return None
    for place in places(found):
        for name in names:
            value = place.get(name)
            if isinstance(value, Mapping):
                value = value.get("name") or value.get("title") or value.get("id")
            if isinstance(value, str) and value.strip():
                return value.strip()
    return None


def usage_of(found: Any) -> Mapping[str, Any] | None:
    """The token counts agy reports for a turn: the answer's `usage` (ACP's), else one in its `_meta` (also as
    Gemini's `usageMetadata`); None when it reports none."""
    if not isinstance(found, Mapping):
        return None
    for place in places(found):
        for name in ("usage", "usageMetadata"):
            if isinstance(place.get(name), Mapping):
                return place[name]
    return None


def is_count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def counts(usage: Mapping[str, Any]) -> dict[str, int | None]:
    """A turn's counts as kept: each field the provider gave, None for one it did not (never 0 in its place)."""
    return {key: next((usage[name] for name in names if is_count(usage.get(name))), None) for key, names in TOKENS}


def number(value: int | float, language: str) -> str:
    """A number as the language writes it: 12,345 (en), 12.345 (tr), 12 345 (ru, with a no-break space)."""
    text = f"{value:,}"
    if language == "tr":
        return text.translate(str.maketrans({",": ".", ".": ","}))
    if language == "ru":
        return text.translate(str.maketrans({",": " ", ".": ","}))
    return text


def token_text(language: str, kept: Sequence[Mapping[str, Any] | None]) -> str:
    """The token counts of these answers (each answer's counts as kept, None for one that reported none), in the
    language: each field summed over the answers that reported it, "not reported" when none did, and how many did
    when only some did; the total is the provider's own, never the parts' sum; cache write only when reported."""
    if not any(isinstance(found, Mapping) for found in kept):
        return TEXT["not_reported"][language]
    parts = []
    for key, _ in TOKENS:
        given = [found[key] for found in kept if isinstance(found, Mapping) and is_count(found.get(key))]
        if key == "cache_write" and not given:
            continue
        if not given:
            value = TEXT["not_reported"][language]
        elif len(given) == len(kept):
            value = number(sum(given), language)
        else:
            value = TEXT["partial"][language].format(value=number(sum(given), language), k=len(given), n=len(kept))
        parts.append(f"{TEXT['tok_' + key][language]} {value}")
    return " · ".join(parts)


def same_model(reported: str, selected: tuple[str, str]) -> bool:
    """Whether the model ACP names is the one selected (its id or its name; letter case and a "models/" path aside)."""
    def plain(text: str) -> str:
        return text.strip().casefold().rsplit("/", 1)[-1]
    return plain(reported) in {plain(selected[0]), plain(selected[1])}


def model_line(language: str, selected: tuple[str, str] | None, reported: Sequence[str],
               answers: int | None = None) -> str:
    """The model under an answer (or, with `answers`, for that many answers in /usage): the one selected when the
    message was sent, and the one ACP reports when it does, both named when they differ; with none reported, the
    selected one is kept and said to be all that is known."""
    name = printable(selected[1]) if selected is not None else TEXT["unknown"][language]
    shown = (f"{name} ({TEXT['answers_n'][language].format(n=number(answers, language))})" if answers is not None
             else name)
    if not reported:
        return TEXT["model_alone"][language].format(selected=shown)
    names = ", ".join(printable(model) for model in reported)
    if selected is not None and not all(same_model(model, selected) for model in reported):
        return TEXT["model_differ"][language].format(selected=shown, reported=names)
    return TEXT["model_both"][language].format(selected=shown, reported=names,
                                               same=TEXT["same"][language] if selected is not None else "")


def effort_rows(found: Any) -> list[tuple[str, str, str]]:
    """A model's reported effort levels (grok's `_meta.reasoningEfforts`) as (value, name, description), in its order:
    each a name, or a mapping with its value (value, id, effort or reasoningEffort), name and description. A value not
    of FLAG_VALUE's shape never reaches a command line: it is left out."""
    rows: list[tuple[str, str, str]] = []
    for item in found if isinstance(found, list) else []:
        if isinstance(item, str):
            value, name, description = item, item, ""
        elif isinstance(item, Mapping):
            value = next((item[key] for key in ("value", "id", "effort", "reasoningEffort")
                          if isinstance(item.get(key), str)), None)
            name = item.get("name") if isinstance(item.get("name"), str) else value
            description = item.get("description") if isinstance(item.get("description"), str) else ""
        else:
            continue
        if isinstance(value, str) and FLAG_VALUE.match(value) and value not in [row[0] for row in rows]:
            rows.append((value, str(name or value), description))
    return rows


def masked(account: str) -> str:
    """An address shown as the chat shows accounts: its first letter and its domain."""
    name, at, domain = account.partition("@")
    return f"{name[:1]}***@{domain}" if at and name and domain else account


# --- the session ------------------------------------------------------------------------------------------------------
class Session:
    """One Antigravity session in the chat's terminal: agy started, its session opened and its model chosen, then the
    user's messages and agy's answers, until /end. `chat` is local_chat.Chat (its screen, input, menus and record)."""

    def __init__(self, chat: Any, kind: Agent, command: Sequence[str]) -> None:
        self.chat, self.kind, self.command = chat, kind, list(command)
        self.reported_models: Mapping[str, Any] | None = None    # the installed version's own `_meta.modelState`
        self.connection: Connection | None = None
        self.session_id = ""
        self.agent = ""
        self.config: list[Any] = []                # the session's configOptions, as agy last reported them
        self.models: Mapping[str, Any] | None = None
        self.parts: list[str] = []                 # the answer of the turn, as it came
        self.line_open = False                     # the answer's last line not ended yet
        self.cost: Any = None
        self.hello: Mapping[str, Any] = {}         # the CLI's answer to initialize
        # The effort chosen for this session (the owner's request of 2026-11-21): (value, name, "config") for the
        # session's ACP option of category thought_level, (value, name, "start") for the CLI's start flag; None: the
        # CLI's own setting. `start_effort`: the flag's value the CLI runs with now (None: started without it).
        self.effort: tuple[str, str, str] | None = None
        self.start_effort: str | None = None
        self.effort_sent: str | None = None        # the effort in effect when the last message was sent, by name
        # The message's waiting line and time (local_wait; the owner's request of 2026-11-24): drawn from the send,
        # cleared before anything is written, held while a permission question waits for the user (`asking`), whose
        # time answering it is counted apart (`permission_wait`).
        self.waiting: local_wait.Waiting | None = None
        self.asking = False
        self.permission_wait = 0.0
        # Why it could not be opened (the owner's request of 2026-11-26), for the setup help (local_setup):
        # (NOT_STARTED, why) when the CLI did not start or answer, (NEEDS_SIGN_IN, why) when it needs a sign-in,
        # (UNKNOWN, why) when its session could not be opened for another reason; None once open, or when what went
        # wrong is said here.
        self.problem: tuple[str, str] | None = None
        # The model (the owner's request of 2026-11-26, local_acp_models): the one in effect and its three states; the
        # model the CLI was started with (its model_flag's value; None: none given); the name of a model the session
        # answers with that the user did not choose (a flag it did not take: nothing is sent with it); the messages
        # sent in this process (a change that starts it again asks first when there are any); the "[Error] ..." text of
        # the turn, held back so that a refusal shows once; the CLI's own help, read once; whether a list the session
        # sends late was waited for; what its CLI list gave when it gave no model (said again in what could be read).
        self.choice: Choice | None = None
        self.start_model: str | None = None
        self.unchosen: str | None = None
        self.sent = 0
        self.held: list[str] = []
        self.help_said: str | None = None
        self.waited = False
        self.cli_read: str | None = None

    def text(self, key: str, **values: Any) -> str:
        """A line in the chat's language (`/language`), as it is set when the line is said, with this agent's
        names."""
        return say(self.kind, self.chat.language, key, **values)

    def say(self, *lines: str) -> None:
        self.quiet()
        self.chat.say(*lines)
        self.after()

    def quiet(self) -> None:
        """Before anything is written while a message waits: its waiting line cleared, and held."""
        if self.waiting is not None:
            self.waiting.pause()

    def after(self) -> None:
        """After something was written: the waiting line may stand again once quiet, at a line's start; never while a
        permission question waits for the user."""
        if self.waiting is not None and not self.asking:
            self.waiting.resume(at_line_start=not self.line_open)

    def why(self) -> str:
        code = self.connection.process.poll() if self.connection is not None else None
        return self.text("exit_code", code=code) if code is not None else self.text("output_closed")

    # --- opening --------------------------------------------------------------------------------------------------
    def run(self) -> None:
        chat = self.chat
        found = dotenv_files(chat.dir)
        if found:
            self.say(self.text("dotenv", names=", ".join(printable(name) for name in found)))
        self.say(self.text("starting", command=" ".join([Path(self.command[0]).stem, *self.kind.args])))
        opened = self.connect(self.command, first=True)
        if opened is None:
            return
        hello = self.hello
        unknown = self.text("unknown")
        account = reported(opened, ACCOUNT) or reported(hello, ACCOUNT)
        plan = reported(opened, PLAN) or reported(hello, PLAN)
        self.say(self.text("header", agent=self.agent, account=masked(short(account)) if account else unknown,
                           plan=short(plan) if plan else unknown), self.text(self.kind.cost_text))
        mode = self.mode_name(opened)
        if mode:
            self.say(self.text("mode", mode=mode))
        earlier = sum(1 for entry in chat.entries() if entry.get("who") == "you" and entry.get("to") == self.kind.key)
        if earlier:                     # session/load is not used: the agent starts anew, and the chat says so
            self.say(self.text("new_session", count=earlier))
        chat.note("flow", f"{self.kind.key} session opened: {self.agent}")
        try:
            while True:
                chosen = self.choose_model()
                if chosen == BACK:
                    self.say(self.text("nothing_changed"))
                    return
                if chosen == CLOSED:
                    return                           # said already; nothing was sent
                done = self.choose_effort()
                if done is None:
                    continue                         # Esc at the effort: the models again
                if not done:
                    return                           # said already; nothing was sent
                break
            if self.kind.credit_text is not None and not self.credit_word():
                self.say(self.text("credits_not_sent"))
                return
            self.say(self.text("ready"))
            self.talk()
        except Disconnected:
            self.end_line()
            self.say(self.text("ended_alone", why=self.why()))
            chat.note("flow", f"{self.kind.key}: {self.kind.program} ended by itself; nothing is sent again")

    def connect(self, command: Sequence[str], first: bool = False) -> Mapping[str, Any] | None:
        """The CLI started with `command`, then its initialize and session/new: the session's answer, or None once
        what went wrong is kept for the setup help (`first`: the session's opening, local_setup) or said (a restart,
        with the CLI's effort flag, by restart()). Nothing is sent either way."""
        chat = self.chat
        try:
            self.connection = START(command, chat.dir, agent_environment(chat.env, self.kind))
        except OSError as exc:
            self.failed(local_setup.NOT_STARTED, short(exc), first, "start_failed")
            return None
        hello = self.opening("initialize", {"protocolVersion": PROTOCOL, "clientCapabilities": {
            "fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False}}, START_WAIT, "start_failed",
            first=first)
        if hello is None:
            return None
        if hello.get("protocolVersion") != PROTOCOL:
            why = self.text("protocol", version=short(hello.get("protocolVersion")))
            if first:
                self.problem = (local_setup.NOT_STARTED, why.removeprefix("! "))
            else:
                self.say(why)
            return None
        self.hello = hello
        info = hello.get("agentInfo") if isinstance(hello.get("agentInfo"), Mapping) else {}
        meta = hello.get("_meta") if isinstance(hello.get("_meta"), Mapping) else {}
        version = info.get("version") or meta.get("agentVersion")
        self.agent = f"{short(info.get('name') or self.kind.program)} {short(version or self.text('unknown'))}"
        state = meta.get("modelState")                # grok 1.0.77 reports its models here, before any session
        self.reported_models = (state if isinstance(state, Mapping) and isinstance(state.get("availableModels"), list)
                                else None)
        opened = self.opening("session/new", {"cwd": str(chat.dir), "mcpServers": []}, SESSION_WAIT,
                              "session_failed", hello, first=first)
        if opened is None:
            return None
        self.session_id = str(opened.get("sessionId") or "")
        if not self.session_id:
            self.failed(local_setup.UNKNOWN, "no sessionId", first, "session_failed")
            return None
        self.config = list(opened.get("configOptions") or [])
        self.models = opened.get("models") if isinstance(opened.get("models"), Mapping) else None
        return opened

    def opening(self, method: str, params: Mapping[str, Any], timeout: float, failed: str,
                hello: Mapping[str, Any] | None = None, first: bool = False) -> Mapping[str, Any] | None:
        """A request of the opening (initialize, session/new): its answer, or None once what went wrong is kept for
        the setup help (`first`) or said. Before initialize answered, the CLI did not run (NOT_STARTED); after it, a
        sign-in it asks for is NEEDS_SIGN_IN (with the sign-in methods it reports, by name), anything else UNKNOWN."""
        kind = local_setup.NOT_STARTED if hello is None else local_setup.UNKNOWN
        try:
            found = self.connection.request(method, params, self.on_message, timeout)
        except AcpError as exc:
            if hello is not None and (exc.code == AUTH_REQUIRED or "auth" in exc.text.lower()):
                self.needs_sign_in(hello, exc, first)
            else:
                self.failed(kind, exc.text, first, failed)
            return None
        except Disconnected:
            self.failed(kind, self.why(), first, failed)
            return None
        except TimeoutError:
            self.failed(kind, self.text("timeout", method=method, seconds=int(timeout)), first, failed)
            return None
        return found if isinstance(found, Mapping) else {}

    def failed(self, kind: str, why: str, first: bool, key: str) -> None:
        """What went wrong while opening: kept for the setup help on the session's opening, else said."""
        if first:
            self.problem = (kind, why)
        else:
            self.say(self.text(key, why=why))

    def needs_sign_in(self, hello: Mapping[str, Any], error: AcpError, first: bool) -> None:
        """The CLI needs a sign-in: the sign-in methods it reports, by name; its own sign-in is the setup help's, run
        only when the user chooses it (a restart says it and stops). Nothing is signed in or sent here."""
        methods = [short(method.get("name") or method.get("id")) for method in hello.get("authMethods") or []
                   if isinstance(method, Mapping)]
        if methods:
            self.say(self.text("sign_in_methods", names=", ".join(methods)))
        self.chat.note("flow", f"{self.kind.key}: {self.kind.program} needs a sign-in ({error.text}); nothing was "
                               "signed in or sent")
        if first:
            self.problem = (local_setup.NEEDS_SIGN_IN, error.text)
        else:
            self.say(self.text("sign_in", why=error.text, command=command_text(self.sign_in_command())))

    def sign_in_command(self) -> list[str]:
        """Its official sign-in with the file found for it: its own sign-in arguments (agy's `acp --login` only when
        agy's own help names --login), else the program itself, run in a terminal."""
        if self.kind.login and (not self.kind.login_check or self.help_names_login()):
            return [self.command[0], *self.kind.login]
        return [self.command[0]]

    def help_names_login(self) -> bool:
        """Whether agy's own help (`agy acp --help`, read only) names its --login flag."""
        return self.help_names(str(self.kind.login_check))

    def help_names(self, flag: str) -> bool:
        """Whether the installed CLI's own help (its ACP command with --help: read once, no model call) names `flag` as
        one of its options (`--login`; `-m, --model <model>`)."""
        if self.help_said is None:
            code, out, err = self.run_cli([*self.command, "--help"], HELP_WAIT)
            if code is None:
                return False                                    # not kept: read again the next time
            self.help_said = out + err
        return re.search(rf"(?m)^\s*(?:-[A-Za-z0-9],\s*)?{re.escape(flag)}(?![\w-])", self.help_said) is not None

    @staticmethod
    def mode_name(opened: Mapping[str, Any]) -> str | None:
        """The session's mode as agy reports it (a configOptions entry of category "mode", else `modes`)."""
        for option in opened.get("configOptions") or []:
            if isinstance(option, Mapping) and (option.get("category") == "mode" or option.get("id") == "mode"):
                current = option.get("currentValue")
                names = {str(entry.get("value")): entry.get("name") for entry in option.get("options") or []
                         if isinstance(entry, Mapping)}
                return short(names.get(str(current)) or current) if current is not None else None
        modes = opened.get("modes")
        if isinstance(modes, Mapping) and modes.get("currentModeId") is not None:
            names = {str(entry.get("id")): entry.get("name") for entry in modes.get("availableModes") or []
                     if isinstance(entry, Mapping)}
            return short(names.get(str(modes["currentModeId"])) or modes["currentModeId"])
        return None

    # --- the model ------------------------------------------------------------------------------------------------
    def model_choice(self) -> tuple[str, Mapping[str, Any]] | None:
        """Where the session's model is chosen: its configOptions entry of category "model" (or id "model"), else the
        older `models` field; None when agy reports neither."""
        for option in self.config:
            if isinstance(option, Mapping) and option.get("type", "select") == "select" and (
                    option.get("category") == "model" or option.get("id") == "model"):
                return "config", option
        if self.models is not None and isinstance(self.models.get("availableModels"), list):
            return "models", self.models
        if self.reported_models is not None:
            return "models", self.reported_models
        return None

    def selected(self) -> tuple[str, str] | None:
        """The session's model as agy reports it now (its id and name): the one a message is sent with; None when agy
        reports no model choice."""
        found = self.model_choice()
        if found is None:
            return None
        rows, current = self.choices(*found)
        if current is None:
            return None
        return next(((value, name) for value, name, _ in rows if value == current), (current, current))

    @staticmethod
    def choices(kind: str, source: Mapping[str, Any]) -> tuple[list[tuple[str, str, str]], str | None]:
        """Each model as (value, name, description), groups flattened, and the current one's value."""
        if kind == "config":
            flat: list[Mapping[str, Any]] = []
            for entry in source.get("options") or []:
                if isinstance(entry, Mapping) and isinstance(entry.get("options"), list):        # a group
                    flat += [option for option in entry["options"] if isinstance(option, Mapping)]
                elif isinstance(entry, Mapping):
                    flat.append(entry)
            rows = [(str(option["value"]), str(option.get("name") or option["value"]),
                     str(option.get("description") or "")) for option in flat if option.get("value") is not None]
            current = source.get("currentValue")
        else:
            rows = [(str(model["modelId"]), str(model.get("name") or model["modelId"]),
                     str(model.get("description") or "")) for model in source.get("availableModels") or []
                    if isinstance(model, Mapping) and model.get("modelId") is not None]
            current = source.get("currentModelId")
        return rows, None if current is None else str(current)

    def choose_model(self) -> str:
        """The model (the owner's request of 2026-11-26; local_acp_models): from the session's own list, else the CLI's
        own list, else none, where one line says what the session answers with (model_rows). ✓: the model in effect,
        as the session reports it. A model the session lists is set through ACP, in this session; one only the CLI
        lists is given at the CLI's start (flag_model). What does not take is said and the list shown again: no other
        model is chosen for the user. Then the three states. SET once a model is in effect (or there is none to
        choose), BACK on Esc or Enter alone (nothing changed), CLOSED once the session is over (said)."""
        while True:
            rows, listed = self.model_rows()
            current = self.selected()
            if not rows:
                return self.no_list(current)
            items = [Item(printable(name), note=note, enabled=enabled,
                          chosen=local_acp_models.same(value, name, current))
                     for value, name, enabled, note in rows]
            start = next((number for number, item in enumerate(items) if item.chosen), 0)
            title = (self.text("models_title", agent=self.agent) if listed == "acp" else
                     self.text("models_title_cli", agent=self.agent, command=self.list_command()))
            index = self.chat.choose_item(title, items, start)
            if index is None:
                if self.unchosen is not None:            # a flag not taken: never sent with a model not chosen
                    self.say(self.text("unchosen_closed", current=printable(self.unchosen)))
                    return CLOSED
                return BACK
            value, name = rows[index][:2]
            done = self.take_model(value, name, listed, current)
            if done != AGAIN:
                return done

    def model_rows(self) -> tuple[list[tuple[str, str, bool, str]], str | None]:
        """The models to choose from, as (value, name, enabled, note), and where they come from: the session's own list
        ("acp"; a list the session sends just after it opened is waited for, once, up to LIST_WAIT), else the agent's
        official CLI list ("cli": cli_rows), else none."""
        rows = self.acp_rows()
        if not rows and not self.waited and self.model_choice() is not None:
            self.waited = True
            self.say(self.text("list_waiting", seconds=f"{LIST_WAIT:g}"))
            self.connection.pump(self.on_message, LIST_WAIT, lambda: bool(self.acp_rows()))
            rows = self.acp_rows()
        if rows:
            return [(value, name, True, printable(description)) for value, name, description in rows], "acp"
        if self.kind.list_models:
            return self.cli_rows(), "cli"
        return [], None

    def acp_rows(self) -> list[tuple[str, str, str]]:
        found = self.model_choice()
        return self.choices(*found)[0] if found is not None else []

    def list_command(self) -> str:
        return " ".join([self.kind.program, *self.kind.list_models])

    def cli_rows(self) -> list[tuple[str, str, bool, str]]:
        """The agent's official CLI list (Agent.list_models), run with the file its detection found (no model call) and
        read by local_acp_models.read_listing; what it says instead of a list is said. A model can be chosen only when
        the agent has a start flag for it and its value is plain (SAFE)."""
        command = self.list_command()
        self.say(self.text("cli_listing", command=command))
        code, out, err = self.run_cli([self.command[0], *self.kind.list_models], CLI_LIST_WAIT)
        listing = local_acp_models.read_listing(code, out, err)
        if not listing.rows:
            said = printable(listing.said) or self.text("nothing_said")
            why = self.text("exit_said", code=code, said=said) if code is not None else said
            self.say(self.text("cli_listed_none", command=command, said=said) if code == 0 else
                     self.text("cli_list_failed", command=command, why=why))
            header = listing.said.casefold() in local_acp_models.HEADERS       # its header line alone: nothing said
            self.cli_read = (self.text("read_cli_none", said="" if not listing.said or header else f": {said}")
                             if code == 0 else self.text("read_cli_failed", why=why))
            return []
        flag = self.kind.model_flag
        return [(row.value, row.name, row.safe and flag is not None,
                 self.text("unsafe") if not row.safe else
                 self.text("custom_id", value=printable(row.value)) if row.value != row.name else "")
                for row in listing.rows]

    def run_cli(self, argv: Sequence[str], timeout: float) -> tuple[int | None, str, str]:
        """The CLI (`argv`: the file found and its arguments) in the project's folder with the agent's environment, no
        input, its output read: its exit code (None: it did not run or end), output and error output. Past `timeout`
        it is ended with every process it started (a launcher's PowerShell and the CLI behind it), never left
        running."""
        try:
            process = subprocess.Popen(list(argv), cwd=str(self.chat.dir),
                                       env=agent_environment(self.chat.env, self.kind), stdin=subprocess.DEVNULL,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, **NO_WINDOW)
        except OSError as exc:
            return None, "", short(exc)
        try:
            out, err = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            END_TREE(process)
            process.communicate()
            shown = " ".join([self.kind.program, *argv[1:]])
            return None, "", self.text("timeout", method=shown, seconds=int(timeout))
        except KeyboardInterrupt:                       # Ctrl+C while it runs: ended with its processes too
            END_TREE(process)
            raise
        return process.returncode, (out or b"").decode("utf-8", "replace"), (err or b"").decode("utf-8", "replace")

    def no_list(self, current: tuple[str, str] | None) -> str:
        """No list to choose from: with no model reported either, one line says it answers with its own (unknown);
        SET. Else the one model the session reports (Qoder's "auto") is offered alone, and used only when the user
        chooses it (no model is switched to by itself); then the three states; SET. Esc: BACK, or CLOSED (said) when
        that model is one the user did not choose (a flag not taken): nothing is sent with it."""
        if current is None and self.unchosen is None:
            self.choice = None
            self.say(self.text("no_model_choice"))
            return SET
        name = printable(current[1]) if current is not None else str(self.unchosen)
        self.say(self.text("no_model_list", current=name), *self.what_was_read(name))
        index = self.chat.choose_item(self.text("models_title_own", agent=self.agent),
                                      [Item(name, note=self.text("own_model"), chosen=True,
                                            enabled=current is not None)], 0)
        if index is None or current is None:
            if self.unchosen is not None:
                self.say(self.text("unchosen_closed", current=printable(self.unchosen)))
                return CLOSED
            return BACK
        self.choice = Choice(current[0], current[1], None, "own")
        self.unchosen = None
        self.say(self.text("model_set", name=name), *self.state_lines())
        self.chat.note("flow", f"{self.kind.key} model chosen: {current[1]} ({current[0]})")
        return SET

    def what_was_read(self, current: str) -> list[str]:
        """With no model list anywhere (the owner's Qoder Global of 2026-11-27): exactly what could be read here (the
        session's own model, the CLI list's result, nothing of this account's plan or credits), then, for an agent
        with its own model screen (Agent.model_screen), which command goes where to see it; empty for an agent with
        neither a CLI list nor such a screen. Nothing one account's screen shows is said of another."""
        if not self.kind.list_models and not self.kind.model_screen:
            return []
        lines = [self.text("read_head"), self.text("read_acp", current=current)]
        if self.kind.list_models and self.cli_read is not None:
            lines.append(f"  {self.list_command()}: {self.cli_read}")
        lines.append(self.text("read_account"))
        if self.kind.model_screen:
            screen, leave = (self.kind.model_screen + ("",))[:2]
            lines += [self.text("screen_head"), self.text("screen_open"), self.text("screen_model", screen=screen),
                      *([self.text("screen_leave", leave=leave)] if leave else []),
                      self.text("screen_note", screen=screen, prompt=self.kind.prompt.strip())]
        return lines

    def take_model(self, value: str, name: str, listed: str | None, current: tuple[str, str] | None) -> str:
        """The model chosen, put in effect: nothing to pass when the session reports it already; through ACP when the
        session lists it; else with the CLI's start flag (flag_model). SET, AGAIN (said; the list again), BACK or
        CLOSED."""
        if local_acp_models.same(value, name, current):
            self.choice = Choice(value, name, listed, "current")
        elif listed == "acp":
            found = self.model_choice()
            problem = self.set_model(found[0], found[1], value) if found is not None else self.text("not_listed")
            if problem is not None:
                self.say(self.text("model_refused", name=printable(name), why=problem))
                return AGAIN
            kind, source = found
            self.choice = (Choice(value, name, "acp", "config",
                                  f"session/set_config_option {source.get('id') or 'model'}={value}")
                           if kind == "config" else
                           Choice(value, name, "acp", "set_model", f"session/set_model {value}"))
        else:
            done = self.flag_model(value, name)
            if done != SET:
                return done
        self.unchosen = None
        self.say(self.text("model_set", name=printable(name)), *self.state_lines())
        self.chat.note("flow", f"{self.kind.key} model chosen: {name} ({value})")
        return SET

    def flag_model(self, value: str, name: str) -> str:
        """A model only the CLI lists, given with the CLI's start flag (Agent.model_flag): only when the installed
        version's own help names the flag and the value is plain (SAFE); the CLI is started again with it (a new
        session, after the user's word when messages were sent), and the model is taken only when the session then
        reports it as its model: else said, and the user chooses again (no other model is chosen for them). SET,
        AGAIN, BACK (the user's word was no) or CLOSED (said)."""
        flag = self.kind.model_flag
        why = (self.text("no_flag") if flag is None else
               self.text("unsafe") if not local_acp_models.safe_value(value) else
               None if self.help_names(flag) else
               self.text("help_lacks", command=f"{self.kind.program} --help", flag=flag))
        if why is not None:
            self.say(self.text("cannot_pass", name=printable(name), why=why))
            return AGAIN
        if not self.new_session_ok(f"{flag} {value}"):
            return BACK
        self.say(self.text("model_restarting", flag=flag, value=value))
        if not self.reopen(value, self.start_effort):
            return CLOSED
        now = self.selected()
        if not local_acp_models.same(value, name, now):
            self.unchosen = printable(now[1]) if now is not None else self.text("unknown")
            self.say(self.text("flag_not_taken", flag=flag, value=value, current=self.unchosen))
            return AGAIN
        self.choice = Choice(value, name, "cli", "flag", f"{flag} {value}")
        return SET

    def state_lines(self) -> list[str]:
        """What is known of the model (local_acp_models), one line each: a catalog, this account, the ACP session's
        choice, a real request."""
        if self.choice is None:
            return []
        screen = self.kind.model_screen[0] if self.kind.model_screen else None
        return local_acp_models.state_lines(self.text, self.choice, self.list_command(), screen)

    def new_session_ok(self, flags: str) -> bool:
        """Before the CLI is started again (a new session): nothing to ask when no message was sent in this one; else
        said first, and only the user's yes goes on (the earlier messages stay in the chat's local history only)."""
        if not self.sent:
            return True
        self.say(self.text("new_session_word", flags=flags, count=self.sent))
        return fold((self.chat.read(self.text("credits_prompt")) or "").strip()) in YES

    def reopen(self, model: str | None, effort: str | None) -> bool:
        """The CLI started again with its start flags (the model's and the effort's, each only when given, before its
        last argument), before the next message: the same opening; False once what went wrong is said (nothing is sent
        then)."""
        if self.connection is not None:
            self.connection.close()
        args = list(self.kind.args)
        flags = [*([str(self.kind.model_flag), model] if model else []),
                 *([str(self.kind.effort_flag), effort] if effort else [])]
        command = [self.command[0], *args[:-1], *flags, *args[-1:]]
        if self.connect(command) is None:
            return False
        self.start_model, self.start_effort, self.sent = model, effort, 0
        self.chat.note("flow", f"{self.kind.key} started again: {' '.join([self.kind.program, *command[1:]])}")
        return True

    def reselect(self) -> bool:
        """`/models` typed in the session: the model in effect and its three states, then the same local menu, then the
        effort; nothing is sent to the model. True: the session goes on (as chosen, or as it was); False: it is closed
        (said)."""
        self.connection.drain(self.on_message)
        if self.choice is not None:
            self.say(self.text("state_now", name=printable(self.choice.name)), *self.state_lines())
        while True:
            chosen = self.choose_model()
            if chosen == BACK:
                self.say(self.text("nothing_changed"))
                return True
            if chosen == CLOSED:
                return False
            done = self.choose_effort()
            if done is None:
                continue                                 # Esc at the effort: the models again
            return done

    def set_model(self, kind: str, source: Mapping[str, Any], value: str) -> str | None:
        """The model set in agy's session (session/set_config_option, or the older session/set_model): why agy did
        not take it, or None."""
        try:
            if kind == "config":
                found = self.connection.request("session/set_config_option", {
                    "sessionId": self.session_id, "configId": source.get("id"), "value": value}, self.on_message,
                    SET_WAIT)
                if isinstance(found, Mapping) and isinstance(found.get("configOptions"), list):
                    self.config = list(found["configOptions"])
                    now = self.model_choice()
                    if now is not None and now[0] == "config" and str(now[1].get("currentValue")) != value:
                        return self.text("kept", current=short(now[1].get("currentValue")))
            else:
                self.connection.request("session/set_model", {"sessionId": self.session_id, "modelId": value},
                                        self.on_message, SET_WAIT)
                self.models = {**source, "currentModelId": value}          # the session's model from now on
        except AcpError as exc:
            return exc.text
        except TimeoutError:
            return self.text("timeout", method="the model's setting", seconds=int(SET_WAIT))
        return None

    # --- the effort (the owner's request of 2026-11-21) -------------------------------------------------------------
    def choose_effort(self) -> bool | None:
        """The effort (thinking level) for the chosen model: the session's ACP option of category thought_level when
        agy reports one (session/set_config_option, taken only as agy then reports it), else, for a CLI with a start
        flag (grok's --reasoning-effort), the levels the chosen model reports, given by starting it again with the flag
        before anything is sent. Default leaves the CLI's own setting; a max it does not offer is shown, never replaced
        by a lower level; ✓ the one kept for this agent and model. True once set, or when nothing can be set (one line
        says so); None on Esc (the models again); False when the CLI could not be started again (said; nothing sent)."""
        option = self.effort_option()
        if option is not None:
            return self.choose_config_effort(option)
        found = self.model_efforts()
        if found is not None and found[0]:
            return self.choose_start_effort(*found)
        if self.start_effort is not None:   # a level given at start that this model does not report is not kept
            if not self.new_session_ok(self.text("flags_default", flag=str(self.kind.effort_flag))):
                self.say(self.text("nothing_changed"))
                return True
            if not self.restart(None, self.selected()):
                return False
        self.effort = None
        self.say(self.text("effort_none"))
        return True

    def effort_option(self) -> Mapping[str, Any] | None:
        """The session's ACP option of category thought_level (or id thought_level), as agy last reported it."""
        for option in self.config:
            if isinstance(option, Mapping) and option.get("type", "select") == "select" and (
                    option.get("category") == "thought_level" or option.get("id") == "thought_level"):
                return option
        return None

    def model_entries(self) -> list[Mapping[str, Any]]:
        """Every model entry agy reports: the session's `models`, the installed version's `_meta.modelState`, and the
        options of the session's model option (groups flattened)."""
        found: list[Mapping[str, Any]] = []
        for source in (self.models, self.reported_models):
            found += [model for model in (source or {}).get("availableModels") or [] if isinstance(model, Mapping)]
        choice = self.model_choice()
        if choice is not None and choice[0] == "config":
            for entry in choice[1].get("options") or []:
                if isinstance(entry, Mapping) and isinstance(entry.get("options"), list):
                    found += [option for option in entry["options"] if isinstance(option, Mapping)]
                elif isinstance(entry, Mapping):
                    found.append(entry)
        return found

    def model_efforts(self) -> tuple[list[tuple[str, str, str]], str | None] | None:
        """The levels the chosen model reports for the CLI's start flag (grok's models: `_meta.reasoningEfforts`), as
        (value, name, description), and the default it names; None when the CLI has no such flag, or the model reports
        no level."""
        chosen = self.selected()
        if self.kind.effort_flag is None or chosen is None:
            return None
        for entry in self.model_entries():
            if str(entry.get("modelId") or entry.get("value")) != chosen[0]:
                continue
            meta = entry.get("_meta") if isinstance(entry.get("_meta"), Mapping) else {}
            default = meta.get("defaultReasoningEffort")
            return (effort_rows(meta.get("reasoningEfforts")),
                    default if isinstance(default, str) and FLAG_VALUE.match(default) else None)
        return None

    def effort_key(self) -> str:
        chosen = self.selected()
        return f"{self.kind.key}|{chosen[0] if chosen else ''}"

    def kept_effort(self) -> tuple[bool, str | None]:
        """The effort kept in this project for this agent and model (the last one chosen): (True, its value or None
        for Default); (False, None) when none is kept."""
        found = (self.chat.state.get("efforts") or {}).get(self.effort_key())
        if isinstance(found, Mapping):
            value = found.get("effort")
            return True, value if isinstance(value, str) else None
        return False, None

    def remember(self, value: str | None) -> None:
        self.chat.state.setdefault("efforts", {})[self.effort_key()] = {"effort": value, "time": now()}
        self.chat.save()

    def effort_items(self, rows: Sequence[tuple[str, str, str]], default_note: str) -> list[Item]:
        """Default first, then each level as agy names it (✓: the one kept for this model), then max when agy offers
        none: shown, never chosen. A kept level the session no longer offers is said (the owner's request of
        2026-11-24): it is chosen again, never replaced by itself."""
        found, kept = self.kept_effort()
        if found and kept is not None and kept not in [value for value, _, _ in rows]:
            chosen = self.selected()
            self.say(self.text("effort_kept_gone", level=printable(kept),
                               model=printable(chosen[1] if chosen else self.text("unknown"))))
        items = [Item(self.text("effort_default"), note=default_note, chosen=found and kept is None)]
        items += [Item(printable(name), note=printable(description), chosen=found and kept == value)
                  for value, name, description in rows]
        if not any(fold(value) == "max" or fold(name) == "max" for value, name, _ in rows):
            items.append(Item("max", enabled=False, note=self.text("effort_max_missing", top=printable(rows[-1][1]))))
        return items

    def choose_config_effort(self, option: Mapping[str, Any]) -> bool | None:
        rows, current = self.choices("config", option)
        if not rows:
            self.say(self.text("effort_none"))
            return True
        names = {value: name for value, name, _ in rows}
        chosen = self.selected()
        items = self.effort_items(rows, self.text("effort_default_now", current=printable(
            names.get(str(current), current) if current is not None else self.text("unknown"))))
        start = next((number for number, item in enumerate(items) if item.chosen), 0)
        while True:
            index = self.chat.choose_item(self.text("effort_title", model=printable(chosen[1] if chosen else
                                                                                    self.text("unknown"))),
                                          items, start)
            if index is None or not 0 <= index <= len(rows):
                return None
            start = index
            if index == 0:
                self.effort = None
                self.chat.note("flow", f"{self.kind.key} effort: its own setting ({current})")
                self.remember(None)
                return True
            value, name, _ = rows[index - 1]
            if value != current:
                problem = self.set_option(option, value)
                if problem is not None:
                    self.say(self.text("effort_refused", name=printable(name), why=problem))
                    continue
            self.effort = (value, name, "config")
            self.say(self.text("effort_set", name=printable(name)))
            self.chat.note("flow", f"{self.kind.key} effort chosen: {name} ({value})")
            self.remember(value)
            return True

    def set_option(self, option: Mapping[str, Any], value: str) -> str | None:
        """The thinking level set in agy's session (session/set_config_option): why it is not taken, or None once agy
        reports it as the session's current value (a set it does not report back is not taken as done)."""
        try:
            found = self.connection.request("session/set_config_option", {
                "sessionId": self.session_id, "configId": option.get("id"), "value": value}, self.on_message, SET_WAIT)
        except AcpError as exc:
            return exc.text
        except TimeoutError:
            return self.text("timeout", method="the effort's setting", seconds=int(SET_WAIT))
        if isinstance(found, Mapping) and isinstance(found.get("configOptions"), list):
            self.config = list(found["configOptions"])
        now_option = self.effort_option()
        current = now_option.get("currentValue") if now_option is not None else None
        if current is None or str(current) != value:
            return self.text("effort_kept", current=short(current) if current is not None else self.text("unknown"))
        return None

    def choose_start_effort(self, rows: list[tuple[str, str, str]], default: str | None) -> bool | None:
        flag = str(self.kind.effort_flag)
        chosen = self.selected()
        items = self.effort_items(rows, self.text("effort_default_start", default=self.text(
            "effort_its_default", level=printable(default)) if default else ""))
        start = next((number for number, item in enumerate(items) if item.chosen), 0)
        index = self.chat.choose_item(self.text("effort_title", model=printable(chosen[1] if chosen else
                                                                                self.text("unknown"))), items, start)
        if index is None or not 0 <= index <= len(rows):
            return None
        value, name = (None, self.text("effort_default")) if index == 0 else rows[index - 1][:2]
        if value != self.start_effort:
            if not self.new_session_ok(f"{flag} {value}" if value else self.text("flags_default", flag=flag)):
                self.say(self.text("nothing_changed"))
                return True
            if not self.restart(value, chosen):
                return False
        self.effort = (value, name, "start") if value else None
        if value:
            self.say(self.text("effort_started", name=printable(name), flag=flag, value=value))
            self.chat.note("flow", f"{self.kind.key} effort chosen: {name} (given at start: {flag} {value})")
        else:
            self.chat.note("flow", f"{self.kind.key} effort: its own setting (nothing given at start)")
        self.remember(value)
        return True

    def restart(self, value: str | None, model: tuple[str, str] | None) -> bool:
        """The CLI started again with its effort flag and `value` (without it for None: its own setting), before
        anything was sent: the same opening, then the model chosen before set again, taken only as the CLI then
        reports it. False once what went wrong is said; nothing is sent then."""
        flag = str(self.kind.effort_flag)
        self.say(self.text("effort_restarting", flag=flag, value=value) if value else
                 self.text("effort_restarting_default", flag=flag))
        if not self.reopen(self.start_model, value):
            return False
        if model is None:
            return True
        found = self.model_choice()
        rows, current = self.choices(*found) if found is not None else ([], None)
        if current == model[0]:
            return True
        problem = (self.text("not_listed") if found is None or not any(row[0] == model[0] for row in rows) else
                   self.set_model(found[0], found[1], model[0]))
        if problem is not None:
            self.say(self.text("effort_model_lost", name=printable(model[1]), why=problem))
            return False
        return True

    def effort_now(self) -> tuple[str, str] | None:
        """The effort in effect now, as (value, name): the level given at start; for an ACP option, its current value
        as agy reports it (which may differ from the one chosen); None for the CLI's own setting."""
        if self.effort is None:
            return None
        if self.effort[2] == "start":
            return self.effort[0], self.effort[1]
        option = self.effort_option()
        rows, current = self.choices("config", option) if option is not None else ([], None)
        if current is None:
            return None
        return current, next((name for value, name, _ in rows if value == current), current)

    def effort_label(self) -> str | None:
        """The effort the role line shows for this session: the one in effect, when one was chosen."""
        found = self.effort_now()
        return found[1] if found else None

    def effort_line(self, sent: tuple[str, str] | None) -> str | None:
        """Under an answer: the effort in effect when the message was sent, and what that rests on (agy's report of
        its session's option, or the flag given at start, which the CLI does not report back)."""
        if self.effort is None:
            return None
        value, name, how = self.effort
        if how == "start":
            return self.text("effort_answer_start", name=printable(name), flag=str(self.kind.effort_flag), value=value)
        if sent is None or sent[0] != value:
            return self.text("effort_answer_changed", name=printable(name),
                             current=printable(sent[1]) if sent else self.text("unknown"))
        return self.text("effort_answer_config", name=printable(sent[1]))

    def credit_word(self) -> bool:
        """The owner's own word, for this session, that no extra credit can be spent: the CLI reports nothing of plans
        or credits, and its provider spends bought credits or a top-up past a plan's included usage. Anything but yes:
        nothing is sent. Kept in the chat's record as the owner's word, never as a plan."""
        self.say(self.text(str(self.kind.credit_text)))
        if fold((self.chat.read(self.text("credits_prompt")) or "").strip()) not in YES:
            self.chat.note("flow", f"{self.kind.key}: no word on extra credits; nothing was sent")
            return False
        self.chat.note("flow", f"{self.kind.key}: the owner's word for this session: no Extra Usage credit balance and "
                               f"Auto Top Up off (their own check; the plan is not reported)")
        return True

    # --- the messages ---------------------------------------------------------------------------------------------
    def talk(self) -> None:
        """The user's lines, each sent as typed, once; /end (or Ctrl+C at the prompt, or the end of the input) goes
        back to the chat; /models opens the local model menu (reselect: nothing is sent to the model); any other line
        starting with "/" is never sent."""
        while True:
            self.connection.drain(self.on_message)
            if self.connection.ended:
                raise Disconnected("agy's output closed")
            try:
                line = self.chat.read(self.chat.with_roles(self.kind.prompt))   # the role line: this session's
            except KeyboardInterrupt:
                self.say("")
                return
            if line is None:
                return
            text = line.strip()
            if not text:
                continue
            if text.startswith("/"):
                words = text[1:].split()
                if words and fold(words[0]) in END_WORDS:
                    return
                if words and fold(words[0]) in MODEL_WORDS:        # the local menu; nothing goes to the model
                    if not self.reselect():
                        return
                    continue
                self.say(self.text("slash", name=printable(words[0])) if words else self.text("ready"))
                continue
            if not self.prompt(text):
                return

    def prompt(self, text: str) -> bool:
        """One message, sent once; from the send, its waiting line (local_wait) until the answer streams; its answer
        as it streams, then, under it, the model selected when it was sent (and the one ACP reports, when it does), the
        token counts as reported, and the time from the send to the answer complete on the screen with the end-to-end
        output tokens/s (the time is kept once in the turn record). False when the session is over (the connection
        ended)."""
        self.parts, self.line_open, self.cost, self.permission_wait, self.held = [], False, None, 0.0, []
        selected = self.selected()
        effort = self.effort_now()                      # as in effect when the message is sent
        self.effort_sent = effort[1] if effort else None
        self.chat.note("you", text, to=self.kind.key)
        self.sent += 1
        self.waiting = self.chat.waiting(printable(selected[1]) if selected else self.kind.title)
        try:
            return self.answer(selected, effort, text)
        finally:
            self.waiting.stop()
            self.waiting = None

    def answer(self, selected: tuple[str, str] | None, effort: tuple[str, str] | None, text: str) -> bool:
        waiting = self.waiting
        try:
            number = self.connection.call("session/prompt", {"sessionId": self.session_id,
                                                             "prompt": [{"type": "text", "text": text}]})
            try:
                result = self.connection.wait(number, self.on_message)
            except KeyboardInterrupt:
                result = self.cancel(number)
        except Disconnected:
            waiting.stop()
            self.end_line()
            self.say(self.text("cut"))
            self.keep_answer(selected, outcome="cut")
            self.chat.note("flow", f"{self.kind.key}: the connection ended before the answer was complete; not "
                                   "sent again")
            return False
        except AcpError as exc:
            waiting.stop()
            self.end_line()
            self.refused(selected, exc.code, exc.message or exc.text, exc.data)
            return True
        except TimeoutError:
            waiting.stop()
            self.end_line()
            self.say(self.text("cancel_timeout", seconds=int(CANCEL_WAIT)))
            self.keep_answer(selected, outcome="cut")
            self.chat.note("flow", f"{self.kind.key}: the cancelled turn did not end; nothing is sent again")
            return False
        self.end_line()
        elapsed = waiting.stop()                        # the answer is complete on the screen
        if self.held:                                   # only the CLI's own error text came: a refusal, shown once
            self.refused(selected, None, "", None)
            return True
        found = result if isinstance(result, Mapping) else {}
        stop = found.get("stopReason")
        if stop in STOPS:
            self.say(self.text(f"stop_{stop}"))
        model = reported(found, MODEL)
        usage = usage_of(found)
        kept = counts(usage) if usage is not None else None
        language = self.chat.language
        line = self.text("tokens_line", tokens=token_text(language, [kept]))
        if self.cost is not None:
            cost = self.cost
            if isinstance(cost, Mapping):
                amount = cost.get("amount")
                cost = (f"{number(amount, language) if isinstance(amount, (int, float)) else short(amount)} "
                        f"{short(cost.get('currency') or '')}").strip()
            line += self.text("cost_reported", cost=short(cost))
        under = self.effort_line(effort)
        cancelled = stop == "cancelled"
        took = None if cancelled else "  " + local_wait.took_text(language, elapsed, (kept or {}).get("output"),
                                                                  None, self.permission_wait or None)
        notice = None if cancelled else local_acp_models.plan_notice(self.kind.plan_notices, "".join(self.parts))
        if notice is not None:                          # its plan notice, not an answer: said once, never sent again
            self.say(model_line(language, selected, [short(model)] if model else []), *([under] if under else []),
                     self.text("plan_block", model=printable(selected[1]) if selected else self.text("unknown"),
                               said=printable(notice)),
                     self.text("plan_meaning"), self.text("plan_unknown"), self.text("plan_after"))
            if self.choice is not None:
                self.choice.request = local_acp_models.PLAN
            self.keep_answer(selected, short(model) if model else None, kept, "plan_blocked",
                             short(stop) if stop else None, elapsed, plan_notice=notice)
            self.chat.note("flow", f"{self.kind.key}: a plan block, not an answer ({notice}); nothing is sent again")
            return True
        self.say(model_line(language, selected, [short(model)] if model else []), *([under] if under else []), line,
                 *([took] if took else []))
        if self.choice is not None and not cancelled and self.choice.request is not True:
            self.choice.request = True                  # the real request's state, said once it changes
            self.say(self.text("request_line", name=printable(self.choice.name), how=self.text("request_ok")))
        self.keep_answer(selected, short(model) if model else None, kept, "cancelled" if cancelled else "answered",
                         short(stop) if stop else None, None if cancelled else elapsed)
        return True

    def refused(self, selected: tuple[str, str] | None, code: Any, message: str, data: Any) -> None:
        """A request the CLI did not accept (its error answer, or only its own "[Error] ..." text, which is held back
        and not shown apart): shown once. With an HTTP status (local_acp_models.refusal): the provider's words, the
        pricing page it names and its reason as reported, else "not reported" (nothing is guessed about a plan or a
        quota); else as before. Kept once; nothing is sent again, and no other model is chosen."""
        held = "".join(self.held).strip()
        self.held = []
        found = local_acp_models.refusal(code, message, data, held)
        words = message or held.removeprefix(local_acp_models.ERROR_MARK).strip() or "?"
        if found.status is not None:
            lines = [self.text("refused", model=printable(selected[1]) if selected else self.text("unknown"),
                               status=found.status, said=printable(found.said or short(words)))]
            if found.code is not None and found.code != found.status:
                lines.append(self.text("refused_code", code=found.code))
            if found.pricing:
                lines.append(self.text("refused_pricing", url=printable(found.pricing)))
            lines.append(self.text("refused_reason", reason=printable(found.reason)) if found.reason else
                         self.text("refused_no_reason"))
            lines.append(self.text("refused_after"))
        else:
            lines = [self.text("failed", why=short(words, 300))]
        self.say(*lines)
        if self.choice is not None:
            self.choice.request = False
        self.keep_answer(selected, outcome="error", text=held or None, error_code=found.code,
                         http_status=found.status, pricing_url=found.pricing)
        self.chat.note("flow", f"{self.kind.key}: no answer ({short(words, 300)}); nothing is sent again")

    def cancel(self, number: int) -> Any:
        """Ctrl+C during a turn: the waiting line cleared for good; agy is asked to cancel the turn (session/cancel),
        and the turn's end awaited; each permission agy still asks is answered "cancelled"."""
        if self.waiting is not None:
            self.waiting.stop()
        self.end_line()
        self.say(self.text("stopping"))
        self.connection.notify("session/cancel", {"sessionId": self.session_id})
        self.chat.note("flow", f"{self.kind.key}: the turn was cancelled (session/cancel)")
        return self.connection.wait(number, self.on_cancelled, CANCEL_WAIT)

    def keep_answer(self, selected: tuple[str, str] | None, model: str | None = None,
                    usage: Mapping[str, Any] | None = None, outcome: str = "answered", stop: str | None = None,
                    elapsed: float | None = None, text: str | None = None, error_code: int | None = None,
                    pricing_url: str | None = None, http_status: int | None = None,
                    plan_notice: str | None = None) -> None:
        """The turn, into the chat's transcript, once, for /usage, /usage details and `history`: the answer as it came
        (a refusal's: the CLI's own error text, `text`); the model selected when it was sent (`selected`, `model_id`),
        where it was listed and how it was passed (`listed_by`, `model_given_as`) and whether the request was accepted
        (`accepted`; a refusal's error code, the HTTP status its words named and its pricing page: `error_code`,
        `http_status`, `pricing_url`; a plan block's notice, `plan_notice`, with the outcome "plan_blocked" and
        `accepted` false); the one ACP reported (`by`); the counts as kept
        (`usage`: None for each field not reported); how it ended; the time from the send to the answer complete on
        the screen (`elapsed_s`, only for an answer), and of it the user's time at permission questions; the effort
        chosen, how it was given and what the CLI reported of it when sent. A cut or refused turn with no text is kept
        by its flow note alone."""
        if outcome in ("cut", "error") and not self.parts and not text:
            return
        chosen = self.effort
        given = (None if chosen is None else f"{self.kind.effort_flag} {chosen[0]}" if chosen[2] == "start" else
                 f"session/set_config_option {(self.effort_option() or {}).get('id') or 'thought_level'}={chosen[0]}")
        choice = self.choice
        self.chat.note(self.kind.key, text if text is not None else "".join(self.parts), by=model,
                       selected=selected[1] if selected else None,
                       listed_by=choice.listed if choice else None, model_given_as=choice.given if choice else None,
                       accepted={"answered": True, "error": False, "plan_blocked": False}.get(outcome),
                       error_code=error_code, http_status=http_status, pricing_url=pricing_url,
                       plan_notice=plan_notice,
                       model_id=selected[0] if selected else None, usage=dict(usage) if usage is not None else None,
                       outcome=outcome, stop=stop, cut=True if outcome == "cut" else None, effort=self.effort_sent,
                       effort_how=chosen[2] if chosen is not None else None,
                       elapsed_s=round(elapsed, 3) if elapsed is not None else None,
                       permission_wait_s=round(self.permission_wait, 3) if self.permission_wait else None,
                       effort_chosen=chosen[1] if chosen is not None else "default", effort_given_as=given,
                       effort_reported=self.effort_sent if chosen is not None and chosen[2] == "config" else None)

    # --- what agy sends ---------------------------------------------------------------------------------------------
    def on_message(self, message: Mapping[str, Any]) -> None:
        """A message agy sends while a request waits: an update shown as it comes, a permission asked of the user;
        any other request refused (this client offers agy no files and no terminal of its own)."""
        method = message.get("method")
        params = message.get("params") if isinstance(message.get("params"), Mapping) else {}
        if "id" not in message:
            if method == "session/update":
                self.update(params)
            return
        if method == "session/request_permission":
            self.permission(message["id"], params)
        else:
            self.connection.respond(message["id"], error={"code": METHOD_NOT_FOUND,
                                                          "message": f"{method} is not offered by this client"})

    def on_cancelled(self, message: Mapping[str, Any]) -> None:
        """As on_message, while a cancelled turn ends: each permission agy still asks is answered "cancelled"."""
        if "id" in message and message.get("method") == "session/request_permission":
            self.connection.respond(message["id"], {"outcome": {"outcome": "cancelled"}})
            return
        self.on_message(message)

    def update(self, params: Mapping[str, Any]) -> None:
        """A session/update: the answer's text as it streams; a tool agy uses, in one short line; the session's
        options as they change. Thoughts, plans, the commands agy offers and the user's own message are not shown."""
        update = params.get("update") if isinstance(params.get("update"), Mapping) else {}
        kind = update.get("sessionUpdate")
        if kind == "agent_message_chunk":
            content = update.get("content") if isinstance(update.get("content"), Mapping) else {}
            self.write(str(content.get("text") or "") if content.get("type") == "text" else
                       f"[{short(content.get('type') or '?')}]")
        elif kind == "tool_call":
            self.end_line()
            self.say(f"  · {short(update.get('title') or update.get('kind') or '?')}")
        elif kind == "tool_call_update" and update.get("status") == "failed":
            self.end_line()
            self.say(self.text("tool_failed", title=short(update.get("title") or update.get("toolCallId") or "?")))
        elif kind == "config_option_update" and isinstance(update.get("configOptions"), list):
            self.config = list(update["configOptions"])
        elif kind == "usage_update" and update.get("cost") is not None:
            self.cost = update["cost"]

    def write(self, piece: str) -> None:
        """Part of the answer, on the screen at once (a carriage return is no part of it: it could hide text). The
        CLI's own "[Error] ..." text (Qoder's, before its error answer) and what follows it in the turn are held back:
        the turn's end shows the refusal once (refused)."""
        if not piece:
            return
        if self.held or piece.lstrip().startswith(local_acp_models.ERROR_MARK):
            self.held.append(piece)
            return
        self.quiet()                                   # the waiting line cleared before the text
        shown = printable(piece.replace("\r", ""))
        self.chat.out.write(shown)
        self.chat.out.flush()
        self.parts.append(piece)
        self.line_open = not shown.endswith("\n")
        self.after()

    def end_line(self) -> None:
        if self.line_open:
            self.quiet()
            self.chat.out.write("\n")
            self.chat.out.flush()
            self.line_open = False
            self.after()

    # --- a permission -----------------------------------------------------------------------------------------------
    def permission(self, number: Any, params: Mapping[str, Any]) -> None:
        """A permission agy asks, with the waiting line held meanwhile (never drawn over the question) and the time
        the user takes to answer counted apart; then the line may stand again."""
        self.quiet()
        self.asking = True
        try:
            self.ask_permission(number, params)
        finally:
            self.asking = False
            self.after()

    def ask_permission(self, number: Any, params: Mapping[str, Any]) -> None:
        """A permission agy asks: what it would do, as it says it, then its own options; the user's choice goes back.
        Esc or Enter alone refuses once (agy's reject_once option), or, when agy offers none, cancels the turn."""
        self.end_line()
        tool = params.get("toolCall") if isinstance(params.get("toolCall"), Mapping) else {}
        title = short(tool.get("title") or tool.get("kind") or "?")
        options = [option for option in params.get("options") or []
                   if isinstance(option, Mapping) and option.get("optionId") is not None]
        self.say(self.text("permission", title=title), *self.details(tool))
        refusal = next((option for option in options if option.get("kind") == "reject_once"), None)
        esc = self.text("esc_reject" if refusal is not None else "esc_cancel")
        items = [Item(printable(option.get("name") or option["optionId"]),
                      note=self.text(f"kind_{option.get('kind')}") if f"kind_{option.get('kind')}" in TEXT else "")
                 for option in options]
        asked = local_wait.CLOCK()
        try:
            index = self.pick(self.text("permission_title", title=title), items, esc) if items else None
        except KeyboardInterrupt:
            self.connection.respond(number, {"outcome": {"outcome": "cancelled"}})
            self.chat.note("flow", f"{self.kind.key} permission ({title}): cancelled with Ctrl+C")
            raise
        finally:
            self.permission_wait += local_wait.CLOCK() - asked
        chosen = options[index] if index is not None else refusal
        if chosen is None:
            self.connection.respond(number, {"outcome": {"outcome": "cancelled"}})
            self.connection.notify("session/cancel", {"sessionId": self.session_id})
            self.say(self.text("cancelled_turn"))
            self.chat.note("flow", f"{self.kind.key} permission ({title}): the turn was cancelled")
            return
        self.connection.respond(number, {"outcome": {"outcome": "selected", "optionId": chosen["optionId"]}})
        self.say(f"  → {printable(chosen.get('name') or chosen['optionId'])}")
        self.chat.note("flow", f"{self.kind.key} permission ({title}): {chosen['optionId']}")

    @staticmethod
    def details(tool: Mapping[str, Any]) -> list[str]:
        """What agy says it would do: its kind and the files it names; the command, when it gives one."""
        paths = [short(place.get("path")) for place in tool.get("locations") or []
                 if isinstance(place, Mapping) and place.get("path")]
        lines = []
        if tool.get("kind") or paths:
            lines.append("    " + " · ".join([short(tool.get("kind") or "?"), *paths[:3]]))
        raw = tool.get("rawInput") if isinstance(tool.get("rawInput"), Mapping) else {}
        command = raw.get("command")
        if command:
            lines.append(f"    {short(' '.join(map(str, command)) if isinstance(command, list) else command, 300)}")
        return lines

    def pick(self, title: str, items: Sequence[Item], esc: str) -> int | None:
        """One of agy's options: with the keys in a Windows console, else a numbered list where a number not in it is
        said and asked again; None on Esc or Enter alone."""
        chat = self.chat
        if chat.console is not None:
            return local_console.pick(chat.console, chat.out, title, items, self.text("permission_keys", esc=esc))
        while True:
            self.say(title)
            for number, item in enumerate(items, 1):
                self.say(f"  {number:>3}    {item.text}" + (f"  — {item.note}" if item.note else ""))
            self.say(f"  {self.text('permission_line', esc=esc)}")
            answer = (chat.read(self.text("number")) or "").strip()
            if not answer:
                return None
            if answer.isdigit() and 1 <= int(answer) <= len(items):
                return int(answer) - 1
            self.say(self.text("no_number", value=printable(answer)))

    def close(self) -> None:
        if self.connection is not None:
            self.connection.close()


# --- the chat's entry -------------------------------------------------------------------------------------------------
def item_name(agent: Agent, language: str) -> str:
    """The agent's /models item: Antigravity's is said in the user's language, the others are product names."""
    found = TEXT.get(f"item_{agent.key}")
    return found[language] if found else agent.title


end_tree = local_setup.end_tree
END_TREE: Any = end_tree


def say(kind: Agent, language: str, key: str, **values: Any) -> str:
    """One of TEXT's lines in `language`, with the agent's program, name and /models item filled in (`agent`, a
    value of its own, is the label agy or grok gave of itself)."""
    names = {"program": kind.program, "agent_name": kind.title, "item": item_name(kind, language)}
    return TEXT[key][language].format(**{**names, **values})


def facts(agent: Agent, language: str, sign_in: Sequence[str] | None = None,
          signing_in: bool = False) -> local_setup.Facts:
    """What the agent's definition says of its setup, for its connection menu: the command its Sign in item names
    (`sign_in`, with the file found; else its definition's own) and how it signs in, said beside that item; its
    Documentation opens the page that documents its sign-in when the menu is for one (`signing_in`, when the agent
    names such a page), else its install page."""
    command = " ".join([Path(sign_in[0]).stem, *sign_in[1:]]) if sign_in else " ".join([agent.program, *agent.login])
    return local_setup.Facts(agent.title, agent.page or None, agent.windows or None, agent.programs,
                             say(agent, language, agent.login_how), command,
                             docs=(agent.sign_in_page if signing_in and agent.sign_in_page else agent.page) or None)


def menu_items(chat: Any) -> list[tuple[str, Item, list[str] | None]]:
    """/models' last items, one per agent (Antigravity chat, Grok Build, ...), by its key, with the command its
    detection found (the one its session starts: None, no program where it is looked for). One not found is a
    passive line whose Enter opens its setup help. Nothing is started to show them."""
    language = chat.language
    found = []
    for key, agent in AGENTS.items():
        name = item_name(agent, language)
        command = COMMANDS[key](chat.env, chat.dir)
        if command is None:
            found.append((key, Item(name, enabled=False, opens=True, note=local_setup.TEXT["passive"][language]),
                          None))
        else:
            found.append((key, Item(name, note=say(agent, language, agent.note_text)), command))
    return found


def recheck(chat: Any, agent: Agent) -> list[str] | None:
    """Re-check: the chat's PATH takes a new terminal's folders it lacks, then the agent is looked for again (no
    model call); the one sentence when it was found only there."""
    chat.say(local_setup.TEXT["checking"][chat.language])
    local_setup.take_new_path(chat)
    command = COMMANDS[agent.key](chat.env, chat.dir)
    line = local_setup.new_terminal(chat, command[0] if command else None, agent.program)
    if line:
        chat.say(line)
    return command


def sign_in_with(chat: Any, agent: Agent, argv: Sequence[str]) -> int | None:
    """The agent's official sign-in (local_sign_in, the shared one), with the file found and the environment its
    sessions get, and its `browser_env`; noted by its command and exit code alone (nothing it prints is kept). Its
    exit code, None when it did not run or end."""
    chat.note("flow", f"{agent.key}: its official sign-in chosen: {' '.join([agent.program, *argv[1:]])}")
    plan = local_sign_in.Plan(agent.title, agent.program, tuple(argv), " ".join([Path(argv[0]).stem, *argv[1:]]),
                              chat.dir, {**agent_environment(chat.env, agent), **dict(agent.browser_env)},
                              agent.login_output, agent.opens_browser and not agent.browser_env,
                              say(agent, chat.language, agent.login_how))
    code = local_sign_in.run(chat, plan)
    ended = "it did not run or end" if code is None else f"exit code {code}"
    chat.note("flow", f"{agent.key}: the sign-in ended ({ended})")
    return code


def run(chat: Any, key: str = "antigravity", command: list[str] | None = None, sign_in: bool = False) -> bool:
    """One agent from /models' item, or from Sign in (/connect, /models' "Sign in to a provider…": `sign_in`, its
    official sign-in first): its session with the command found for it (`command`; None: not installed), from the
    opening to /end, its program always closed after it, and the chat said to be as it was (True). When it cannot be
    opened, its connection menu (local_setup) instead, whose steps are done here: Sign in (then checked again, and its
    session opened at once, its models first), Re-check (looked for again, then opened again); False on Back
    (nothing changed)."""
    agent = AGENTS[key]
    while True:
        if command is None:
            step = local_setup.show(chat, facts(agent, chat.language), local_setup.State(local_setup.NOT_FOUND))
            if step != local_setup.RECHECK:
                return False
            command = recheck(chat, agent)
            continue
        if sign_in:
            sign_in = False
            sign_in_with(chat, agent, Session(chat, agent, command).sign_in_command())
            command = recheck(chat, agent)
            continue
        session = Session(chat, agent, command)
        chat.antigravity = session                     # the chat's role line names this session's model meanwhile
        try:
            session.run()
        except KeyboardInterrupt:
            chat.say("")
        finally:
            chat.antigravity = None
            session.close()
        if session.problem is None:
            chat.say(say(agent, chat.language, "ended"))
            chat.note("flow", f"{key} session closed")
            return True
        kind, why = session.problem
        signing_in = kind in (local_setup.NEEDS_SIGN_IN, local_setup.UNKNOWN)
        argv = session.sign_in_command() if signing_in else None
        step = local_setup.show(chat, facts(agent, chat.language, argv, signing_in),
                                local_setup.State(kind, path=command[0], why=why))
        if step == local_setup.OPEN_SIGN_IN and argv:
            sign_in_with(chat, agent, argv)
        elif step != local_setup.RECHECK:
            return False
        command = recheck(chat, agent)
