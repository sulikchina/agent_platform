"""The task flow's chat (outside the roadmap: a proposal; docs/local-tasks.md, section 11): one terminal session that
stays open, where you talk in plain messages instead of typing a command for each.

    .venv\\Scripts\\python.exe integrations\\local_chat.py --dir C:\\work\\myproject

- **A message is a question by default.** It goes through the read-only door (integrations/local_accounts.py, with
  its protections: the offered tools only, Codex only with its own flag, a folder holding dotenv files refused) to
  the chat's model: the one chosen for the chat with `/models`, else the project's writer (its coder choice), in the
  project's "chat" conversation; nothing is written. A tool that reads with shell commands of its own choosing (Codex)
  asks the user before each question. Only the answer is shown: the door's account, session, counts and notes stay
  out of the way (`usage` shows the counts). When the answer ends with a proposal (a line `TASK: ...`), the chat asks
  before starting it.
- **A task starts only from "task: ..." ("görev: ...") or a proposal you accept**, one at a time. Its progress shows
  in short lines as it happens (preparing, writing, the tests, the review, the outcome); what needs you is shown in
  full: an approval it waits for, an error, a quota or fee stop, a call whose outcome is not known. Status, continue,
  approve, reject, usage, result, the roles and the project's settings are plain words, English or Turkish, with or
  without Turkish letters and capitals; there are no flags to type.
- **Commands, accounts and models (the owner's request of 2026-11-19).** `/` on an empty line lists every command at
  once, A to Z (integrations/local_console.py: in a Windows console, before Enter): English names for everyone, each
  with a short description in English, Turkish or Russian (`/language`); the older Turkish words still work.
  `/accounts` shows each profile's tools with the masked account and the plan as the tool reported it, as last known
  or, with `refresh`, checked now (the tools' own status commands). `/models [tool][@profile]` shows a tool's models
  for the account signed in now, with their cost and whether this account's access to each is verified, reading the
  account's own list again when the account changed; a model is chosen there for the chat, the writer or the
  reviewer, and kept per project and profile. None of them sends a model request; a priced model, or one whose cost is
  not known, is never chosen; Codex for the chat never makes it a writer or reviewer.
- **Antigravity chat (the owner's request of 2026-11-20).** `/models`' last item opens a session of the official
  Antigravity CLI (`agy acp`, the Agent Client Protocol over stdio; integrations/local_antigravity.py) that the user
  drives directly: only what is typed there is sent, agy's answers and permission requests show here and each
  permission is the user's to decide; it is never the chat's model, a writer or a reviewer.
- **Sign in (the owner's request of 2026-11-27).** One operation for every provider (integrations/local_sign_in.py):
  `/models`' last item "Sign in to a provider…", the first item of a provider's connection menu, and `/connect
  [tool][@profile]`. The provider's official CLI sign-in (a package tool's through local-ai-accounts' connect for the
  profile; an ACP agent's own), the address of the attempt opened and left on the screen to copy, a device code shown
  with its address, a sign-in done only in the CLI opened in this terminal; then checked again and its models at once.
  Nothing it prints is kept in the chat's records.
- **The role line (the owner's request of 2026-11-21).** In a terminal, above every prompt (the session's too): Chat,
  Writer and Reviewer as provider:model, in the user's language; drawn from the chat's own records alone, never sent.
- **The effort (the owner's request of 2026-11-21).** `/models` → model → role → effort: Default (the tool's own,
  nothing given) and the levels the model really takes, as local-ai-accounts 0.4.6 says (Codex: its model/list; Claude
  Code: Claude's model documentation); a max the model does not take is shown, never lowered to another level; a model
  whose levels are not known, or that takes none, gets one line instead. Kept per project, profile, model and role
  (the chat's in its state, the writer's and reviewer's in the project's roles); given as the tool's own setting
  (claude --effort, codex -c model_reasoning_effort), and under the answer said as given, with what the tool's own
  record names when it names anything: never as the provider's check.
- **The task flow's own commands do the work** (local_tasks.main): the same engine, gates, approvals, sandbox, Lite
  tests and records.
- **Everything is kept** in agent-platform's local data folder (chats/<project>.json and .jsonl, outside every
  repository): the project's current task, the chat's choices and the transcript; settings.json holds the language.
  Opening the chat again shows where things stand; it never moves a task on by itself, and a call whose outcome is
  not known is never sent again (the engine's rule).
"""

from __future__ import annotations

import argparse
import importlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from types import ModuleType
from typing import Any, TextIO

if __package__ in (None, ""):          # run as a script (integrations\local_chat.py): agent-platform/ on the path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from integrations import (local_accounts, local_antigravity, local_chat_details, local_console,  # noqa: E402
                          local_handover, local_setup, local_sign_in, local_tasks, local_wait)
from integrations.lai_package import (PACKAGE_VARIABLE, TASKS, NotEnabled, contract_problems, load_api,  # noqa: E402
                                      takes_effort)
from integrations.local_accounts import CODEX_FLAG, printable  # noqa: E402
from integrations.local_console import Item  # noqa: E402
from integrations.local_projects import (DEFAULT_EFFORT, EFFORT, NAME, PROVIDER, Choice, ProjectError,  # noqa: E402
                                         Projects, choice_problems, data_home, git_head, now, read_json, write_json)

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
YES, NO = ("yes", "y", "evet", "e", "да", "д"), ("no", "n", "hayir", "h", "нет", "н")
# A sign-in the package uses (local_ai_accounts' USABLE_MODES, 0.4.2): the rest are not signed in, refused or unknown.
USABLE = ("chatgpt", "subscription", "grok", "login", "free")
MODES = ('  A question gets an answer and changes nothing. "task: <what to change>" makes the change in a copy of your '
         'last commit, then tests and reviews it. "/" lists everything you can do.')
TASKS_SCRIPT = Path(local_tasks.__file__).resolve()
AP_SCRIPT = Path(__file__).resolve().with_name("ap.py")
LANGUAGES = ("en", "tr", "ru")
SETTINGS = "settings.json"           # in agent-platform's local data folder: the user's language, for every project
# The roles a model is chosen for in `/models`, by the words that name them (fold()ed): English for everyone, the
# chat's older Turkish words, and Russian.
ROLE_WORDS = {"chat": "chat", "sohbet": "chat", "чат": "chat", "writer": "coder", "coder": "coder",
              "yazici": "coder", "автор": "coder", "reviewer": "reviewer", "inceleyici": "reviewer",
              "ревьюер": "reviewer"}
CHOSEN_WHY = "chosen in the chat (/models)"
# A question cut with Ctrl+C before its answer was on the screen, as its turn record keeps it.
CUT_NOTE = ("(cut with Ctrl+C before the answer was on the screen: whether it was answered is not known, and nothing "
            "is sent again)")

# What the chat says in the user's language (`/language`): the command list, the accounts and the models.
TEXT: dict[str, dict[str, str]] = {
    "list_head": {"en": "Commands, A to Z (type / and the name, then Enter):",
                  "tr": "Komutlar, A'dan Z'ye (/ ve adını yazın, sonra Enter):",
                  "ru": "Команды от A до Z (введите / и имя, затем Enter):"},
    "list_foot": {
        "en": 'Any other message is a question: the chat\'s model reads the project and answers; nothing is changed. '
              '"task: <what to change>" starts a change. The older Turkish words still work (durum, devam, kullanım, '
              'geçmiş, hesaplar, …).',
        "tr": 'Başka her mesaj bir sorudur: sohbetin modeli projeyi okur ve yanıtlar; hiçbir şey değişmez. "task: '
              '<what to change>" (ya da "görev: ...") bir değişiklik başlatır. Eski Türkçe sözcükler de çalışır '
              '(durum, devam, kullanım, geçmiş, hesaplar, …).',
        "ru": 'Любое другое сообщение — вопрос: модель чата читает проект и отвечает; ничего не меняется. "task: '
              '<what to change>" начинает изменение. Старые турецкие слова тоже работают (durum, devam, kullanım, '
              'geçmiş, hesaplar, …).'},
    "languages": {"en": "Türkçe açıklamalar: /language tr · Описания на русском: /language ru",
                  "tr": "English descriptions: /language en · Описания на русском: /language ru",
                  "ru": "English descriptions: /language en · Türkçe açıklamalar: /language tr"},
    "terminal_mark": {"en": "(in a terminal)", "tr": "(terminalde)", "ru": "(в терминале)"},
    "model_mark": {"en": "· asks a model", "tr": "· modele sorar", "ru": "· обращается к модели"},
    "language_now": {"en": "the descriptions are in English; /language tr or /language ru changes that",
                     "tr": "açıklamalar Türkçe; /language en ya da /language ru bunu değiştirir",
                     "ru": "описания на русском; /language en или /language tr меняет язык"},
    "language_set": {"en": "→ the descriptions are in English from now on, in every project",
                     "tr": "→ açıklamalar bundan sonra her projede Türkçe",
                     "ru": "→ описания теперь на русском, во всех проектах"},
    "language_unknown": {"en": "unknown language {value}: en, tr or ru",
                         "tr": "bilinmeyen dil {value}: en, tr ya da ru",
                         "ru": "неизвестный язык {value}: en, tr или ru"},
    "acc_head_known": {
        "en": "accounts, by profile and tool, as last known (nothing was started; /accounts refresh checks them now "
              "with the tools' own status commands, no model call):",
        "tr": "hesaplar, profil ve araca göre, son bilinen hâliyle (hiçbir şey başlatılmadı; /accounts refresh şimdi "
              "araçların kendi durum komutlarıyla denetler, model çağrısı yok):",
        "ru": "аккаунты по профилям и инструментам, последнее известное (ничего не запускалось; /accounts refresh "
              "проверяет сейчас собственными командами статуса инструментов, без вызова модели):"},
    "acc_head_now": {
        "en": "accounts, by profile and tool, checked now with the tools' own status commands (no model call):",
        "tr": "hesaplar, profil ve araca göre, araçların kendi durum komutlarıyla şimdi denetlendi (model çağrısı "
              "yok):",
        "ru": "аккаунты по профилям и инструментам, проверены сейчас собственными командами статуса (без вызова "
              "модели):"},
    "connected": {"en": "connected: {who}", "tr": "bağlı: {who}", "ru": "подключён: {who}"},
    "not_verified": {
        "en": "not verified: {who}; paid usage beyond the plan: {paid} (until your statement holds, calls are refused: "
              "/statement)",
        "tr": "doğrulanmadı: {who}; plan dışı ücretli kullanım: {paid} (beyanınız geçerli olana dek çağrılar "
              "reddedilir: /statement)",
        "ru": "не подтверждён: {who}; платное использование сверх плана: {paid} (пока нет вашего заявления, вызовы "
              "отклоняются: /statement)"},
    "not_signed_in": {"en": "not signed in (/connect)", "tr": "oturum açık değil (/connect)",
                      "ru": "вход не выполнен (/connect)"},
    "blocked": {"en": "blocked: {why}", "tr": "engellendi: {why}", "ru": "заблокирован: {why}"},
    "free_who": {"en": "no sign-in, free models only", "tr": "oturum yok, yalnız ücretsiz modeller",
                 "ru": "без входа, только бесплатные модели"},
    "no_email": {"en": "an account with no e-mail address shown", "tr": "e-posta adresi gösterilmeyen bir hesap",
                 "ru": "аккаунт без показанного адреса"},
    "sign_in": {"en": "sign-in {key}", "tr": "oturum {key}", "ru": "вход {key}"},
    "plan": {"en": "plan {plan} (as the tool reports it)", "tr": "plan {plan} (aracın bildirdiği)",
             "ru": "план {plan} (как сообщает инструмент)"},
    "no_plan": {"en": "plan not reported", "tr": "plan bildirilmedi", "ru": "план не сообщён"},
    "checked_now": {"en": "checked now, {time} UTC", "tr": "şimdi denetlendi, {time} UTC",
                    "ru": "проверено сейчас, {time} UTC"},
    "last_checked": {"en": "last known: checked {time} UTC", "tr": "son bilinen: {time} UTC'de denetlendi",
                     "ru": "последнее известное: проверено {time} UTC"},
    "last_statement": {"en": "last known: your statement for {who} ({date}{stale})",
                       "tr": "son bilinen: {who} için beyanınız ({date}{stale})",
                       "ru": "последнее известное: ваше заявление для {who} ({date}{stale})"},
    "stale": {"en": ", its text has changed since: not counted", "tr": ", metni o zamandan beri değişti: sayılmaz",
              "ru": ", его текст с тех пор изменился: не учитывается"},
    "nothing_known": {"en": "not checked yet · last known: nothing on record",
                      "tr": "henüz denetlenmedi · son bilinen: kayıt yok",
                      "ru": "ещё не проверялся · последнее известное: записей нет"},
    "chat_only": {"en": "chat only: never a writer or reviewer in the task flow",
                  "tr": "yalnız sohbet: görev akışında asla yazıcı ya da inceleyici olmaz",
                  "ru": "только чат: никогда не автор и не ревьюер в потоке задач"},
    "not_offered": {"en": "not offered here (never started): {names}",
                    "tr": "burada sunulmuyor (hiç başlatılmaz): {names}",
                    "ru": "здесь не предлагаются (никогда не запускаются): {names}"},
    "changed": {"en": "  ! the account changed: {old} → {new}", "tr": "  ! hesap değişti: {old} → {new}",
                "ru": "  ! аккаунт сменился: {old} → {new}"},
    "plan_changed": {"en": "  ! the plan changed: {old} → {new}", "tr": "  ! plan değişti: {old} → {new}",
                     "ru": "  ! план сменился: {old} → {new}"},
    "recheck": {
        "en": "  · your {role} choice {model} was made for {old}: /models {tool}@{profile} checks it for this account",
        "tr": "  · {role} seçiminiz {model}, {old} için yapılmıştı: /models {tool}@{profile} bu hesap için denetler",
        "ru": "  · ваш выбор ({role}) {model} сделан для {old}: /models {tool}@{profile} проверит его для этого "
              "аккаунта"},
    "role_coder": {"en": "writer", "tr": "yazıcı", "ru": "автор"},
    "role_reviewer": {"en": "reviewer", "tr": "inceleyici", "ru": "ревьюер"},
    "role_chat": {"en": "chat", "tr": "sohbet", "ru": "чат"},
    "role_coder-alt": {"en": "writer's alternative", "tr": "yazıcının yedeği", "ru": "запасная модель автора"},
    "role_reviewer-alt": {"en": "reviewer's alternative", "tr": "inceleyicinin yedeği",
                          "ru": "запасная модель ревьюера"},
    "models_usage": {"en": 'say "/models <tool>[@profile] [refresh]", or "/models" to choose from a list',
                     "tr": '"/models <araç>[@profil] [refresh]" yazın ya da listeden seçmek için "/models"',
                     "ru": 'введите "/models <инструмент>[@профиль] [refresh]" или "/models", чтобы выбрать из списка'},
    "number": {"en": "number> ", "tr": "numara> ", "ru": "номер> "},
    "no_number": {"en": "no {value} in the list: nothing changed", "tr": "listede {value} yok: hiçbir şey değişmedi",
                  "ru": "в списке нет {value}: ничего не изменилось"},
    "tool_unknown": {"en": "{tool} is not a tool local-ai-accounts knows ({names}); nothing was started",
                     "tr": "{tool}, local-ai-accounts'un bildiği bir araç değil ({names}); hiçbir şey başlatılmadı",
                     "ru": "{tool} — не инструмент local-ai-accounts ({names}); ничего не запускалось"},
    "tool_not_offered": {"en": "{tool} is not offered here: {why}; it is never started",
                         "tr": "{tool} burada sunulmuyor: {why}; hiç başlatılmaz",
                         "ru": "{tool} здесь не предлагается: {why}; он никогда не запускается"},
    # The shared sign-in (the owner's request of 2026-11-27): /models' last item and /connect, one operation.
    "sign_in_item": {"en": "Sign in to a provider…", "tr": "Bir sağlayıcıya giriş yap…",
                     "ru": "Войти в провайдера…"},
    "sign_in_item_note": {"en": "its official sign-in, then its models (/connect)",
                          "tr": "resmî girişi, sonra modelleri (/connect)",
                          "ru": "его официальный вход, затем модели (/connect)"},
    "sign_in_which": {"en": "Sign in: which provider?", "tr": "Giriş yap: hangi sağlayıcı?",
                      "ru": "Вход: какой провайдер?"},
    "connect_usage": {"en": 'say "/connect <tool>[@profile]", or "/connect" to choose from a list',
                      "tr": '"/connect <araç>[@profil]" yazın ya da listeden seçmek için "/connect"',
                      "ru": 'введите "/connect <инструмент>[@профиль]" или "/connect", чтобы выбрать из списка'},
    "connect_agent_profile": {"en": "{title} signs in with its own account, not a local-ai-accounts profile: say "
                                    "/connect {key}",
                              "tr": "{title} kendi hesabıyla giriş yapar, local-ai-accounts profiliyle değil: "
                                    "/connect {key} yazın",
                              "ru": "{title} входит под собственной учётной записью, не профилем local-ai-accounts: "
                                    "введите /connect {key}"},
    "provider_unknown": {"en": "{name} is not a provider here ({names}); nothing was started",
                         "tr": "{name} burada bir sağlayıcı değil ({names}); hiçbir şey başlatılmadı",
                         "ru": "{name} — здесь нет такого провайдера ({names}); ничего не запущено"},
    "read_again": {"en": "  (read again for this account: the list kept was read for {old}; no model call)",
                   "tr": "  (bu hesap için yeniden okundu: saklanan liste {old} için okunmuştu; model çağrısı yok)",
                   "ru": "  (прочитан заново для этого аккаунта: сохранённый список был для {old}; без вызова "
                         "модели)"},
    "billing_free": {"en": "free", "tr": "ücretsiz", "ru": "бесплатно"},
    "billing_included": {"en": "included in the plan", "tr": "plan içinde", "ru": "входит в план"},
    "billing_paid": {"en": "extra paid: never used", "tr": "ek ücretli: asla kullanılmaz",
                     "ru": "за доплату: никогда не используется"},
    "billing_unknown": {"en": "cost unknown: never used", "tr": "maliyeti bilinmiyor: asla kullanılmaz",
                        "ru": "стоимость неизвестна: никогда не используется"},
    "access_own": {"en": "in this account's list", "tr": "bu hesabın listesinde", "ru": "в списке этого аккаунта"},
    "access_used": {"en": "used by this account", "tr": "bu hesapta kullanıldı", "ru": "использовалась этим аккаунтом"},
    "access_not": {"en": "access not verified for this account", "tr": "bu hesapta erişim doğrulanmadı",
                   "ru": "доступ для этого аккаунта не проверен"},
    "default_mark": {"en": "(the tool's default)", "tr": "(aracın varsayılanı)", "ru": "(по умолчанию)"},
    "pick_line": {"en": "  your {role} choice {model}, for this account: {billing} · {access}",
                  "tr": "  {role} seçiminiz {model}, bu hesap için: {billing} · {access}",
                  "ru": "  ваш выбор ({role}) {model} для этого аккаунта: {billing} · {access}"},
    "pick_missing": {"en": "  ! your {role} choice {model} is not in this account's list: choose another here",
                     "tr": "  ! {role} seçiminiz {model} bu hesabın listesinde yok: buradan başka birini seçin",
                     "ru": "  ! ваш выбор ({role}) {model} отсутствует в списке этого аккаунта: выберите другую "
                           "модель"},
    "no_models": {"en": "  the list holds no model", "tr": "  listede model yok", "ru": "  в списке нет моделей"},
    "no_list": {"en": "  no model list: {why}", "tr": "  model listesi yok: {why}",
                "ru": "  нет списка моделей: {why}"},
    "nothing_changed": {"en": "nothing changed", "tr": "hiçbir şey değişmedi", "ru": "ничего не изменилось"},
    "permission": {
        "en": "! {title} reads the project with shell commands it chooses, on this computer under its own read-only "
              "rules (not agent-platform's sandbox), and a command could run the project's code. Ask it this "
              "question? (yes / no)",
        "tr": "! {title} projeyi kendi seçtiği kabuk komutlarıyla okur, bu bilgisayarda kendi salt okunur "
              "kurallarıyla (agent-platform'un sanal alanında değil); bir komut projenin kodunu çalıştırabilir. Bu "
              "soruyu ona sorayım mı? (yes / no)",
        "ru": "! {title} читает проект командами оболочки по своему выбору, на этом компьютере по своим правилам "
              "только для чтения (не в песочнице agent-platform), и команда может запустить код проекта. Задать ему "
              "этот вопрос? (yes / no)"},
    "permission_prompt": {"en": "allow> ", "tr": "izin> ", "ru": "разрешить> "},
    "not_asked": {"en": "not asked: no model request was sent", "tr": "sorulmadı: model isteği gönderilmedi",
                  "ru": "не задан: запрос к модели не отправлен"},
    "menu_hint": {"en": "↑↓ move · Enter choose · Esc back (nothing changes)",
                  "tr": "↑↓ gez · Enter seç · Esc geri (hiçbir şey değişmez)",
                  "ru": "↑↓ перемещение · Enter выбор · Esc назад (ничего не меняется)"},
    "line_hint": {"en": "the number chooses; Enter alone goes back (nothing changes)",
                  "tr": "numara seçer; yalnız Enter geri döner (hiçbir şey değişmez)",
                  "ru": "номер выбирает; пустой Enter — назад (ничего не меняется)"},
    "models_title": {"en": "Models", "tr": "Modeller", "ru": "Модели"},
    "all_models": {"en": "All models", "tr": "Tüm modeller", "ru": "Все модели"},
    "accounts_of": {"en": "{title}: which account?", "tr": "{title}: hangi hesap?", "ru": "{title}: какой аккаунт?"},
    "roles_for": {"en": "{model} · {title}: for which role?", "tr": "{model} · {title}: hangi rol için?",
                  "ru": "{model} · {title}: для какой роли?"},
    "role_chat_item": {"en": "Chat", "tr": "Sohbet", "ru": "Чат"},
    "default_short": {"en": "default", "tr": "varsayılan", "ru": "по умолчанию"},
    "role_coder_item": {"en": "Writer", "tr": "Yazıcı", "ru": "Автор"},
    "role_reviewer_item": {"en": "Reviewer", "tr": "İnceleyici", "ru": "Ревьюер"},
    "result_chat": {"en": "Chat model → {title} / {model}", "tr": "Sohbet modeli → {title} / {model}",
                    "ru": "Модель чата → {title} / {model}"},
    "result_coder": {"en": "Writer model → {title} / {model}", "tr": "Yazıcı modeli → {title} / {model}",
                     "ru": "Модель автора → {title} / {model}"},
    "result_reviewer": {"en": "Reviewer model → {title} / {model}", "tr": "İnceleyici modeli → {title} / {model}",
                        "ru": "Модель ревьюера → {title} / {model}"},
    "profile_suffix": {"en": " (profile {profile})", "tr": " (profil {profile})", "ru": " (профиль {profile})"},
    "checking": {"en": "checking {count} account(s) with the tools' own status commands (no model call)…",
                 "tr": "{count} hesap araçların kendi durum komutlarıyla denetleniyor (model çağrısı yok)…",
                 "ru": "проверка аккаунтов ({count}) собственными командами статуса инструментов (без вызова "
                       "модели)…"},
    "reading_lists": {"en": "reading {count} model list(s) (no model call)…",
                      "tr": "{count} model listesi okunuyor (model çağrısı yok)…",
                      "ru": "чтение списков моделей ({count}) (без вызова модели)…"},
    "no_account": {"en": "{title}: no signed-in account here — {why}",
                   "tr": "{title}: burada oturum açık hesap yok — {why}",
                   "ru": "{title}: здесь нет аккаунта с выполненным входом — {why}"},
    "no_account_at_all": {"en": "no tool has a signed-in account here — {why}",
                          "tr": "burada hiçbir aracın oturum açık hesabı yok — {why}",
                          "ru": "здесь ни у одного инструмента нет аккаунта с выполненным входом — {why}"},
    "not_found": {"en": "tool not found: {why}", "tr": "araç bulunamadı: {why}", "ru": "инструмент не найден: {why}"},
    "not_started": {"en": "found but could not be run: {why}", "tr": "bulundu ama çalıştırılamadı: {why}",
                    "ru": "найден, но не запустился: {why}"},
    "query_failed": {"en": "status query failed: {why}", "tr": "durum sorgusu başarısız: {why}",
                     "ru": "запрос статуса не удался: {why}"},
    "not_on_path": {"en": "no {tool} program where local-ai-accounts looks (PATH)",
                    "tr": "local-ai-accounts'un baktığı yerde (PATH) {tool} programı yok",
                    "ru": "программы {tool} нет там, где ищет local-ai-accounts (PATH)"},
    "not_checked": {"en": "not checked yet", "tr": "henüz denetlenmedi", "ru": "ещё не проверялся"},
    "last_known": {"en": "last known", "tr": "son bilinen", "ru": "последнее известное"},
    "cost_varies": {"en": "the cost depends on the account", "tr": "ücret hesaba göre değişir",
                    "ru": "стоимость зависит от аккаунта"},
    "cannot_choose": {"en": "{item} cannot be chosen: {why}", "tr": "{item} seçilemez: {why}",
                      "ru": "{item} нельзя выбрать: {why}"},
    "permission_note": {"en": "each question asks your permission first", "tr": "her soru önce izninizi ister",
                        "ru": "каждый вопрос сначала спрашивает ваше разрешение"},
    "its_default": {"en": "its default model", "tr": "varsayılan modeli", "ru": "модель по умолчанию"},
    # The /models title for a role with no model (the owner's word of 2026-11-26), instead of "None / its default".
    "choose_chat": {"en": "Choose a chat model → /models", "tr": "Sohbet modeli seç → /models",
                    "ru": "Выберите модель чата → /models"},
    "not_chosen": {"en": "not chosen yet", "tr": "henüz seçilmedi", "ru": "ещё не выбран"},
    # The setup help's words for a package tool (local_setup).
    "signed_out": {"en": "not signed in", "tr": "oturum açık değil", "ru": "вход не выполнен"},
    "no_program_path": {"en": "its file is not named by this local-ai-accounts",
                        "tr": "dosyasını bu local-ai-accounts sürümü söylemiyor",
                        "ru": "файл эта версия local-ai-accounts не называет"},
    "refresh_hint": {"en": "/models {tool} refresh checks every profile again; /connect signs in",
                     "tr": "/models {tool} refresh tüm profilleri yeniden denetler; /connect oturum açar",
                     "ru": "/models {tool} refresh проверяет все профили заново; /connect — вход"},
    # The effort (thinking level) after the role (the owner's request of 2026-11-21): the levels are the package's
    # (local-ai-accounts 0.4.6: Codex's model/list, Claude's model documentation), the level names the tools' own.
    "effort_title": {"en": "{model} · {title} · {role}: which effort (thinking level)?",
                     "tr": "{model} · {title} · {role}: hangi effort (düşünme düzeyi)?",
                     "ru": "{model} · {title} · {role}: какой effort (уровень размышления)?"},
    "effort_default": {"en": "Default", "tr": "Varsayılan", "ru": "По умолчанию"},
    "effort_default_tool": {"en": "{tool}'s own default for this model: {level}; nothing is given",
                            "tr": "{tool} aracının bu model için varsayılanı: {level}; hiçbir şey verilmez",
                            "ru": "значение {tool} по умолчанию для этой модели: {level}; ничего не передаётся"},
    "effort_default_own": {"en": "{tool}'s own setting; nothing is given (its default is not reported)",
                           "tr": "{tool} aracının kendi ayarı; hiçbir şey verilmez (varsayılanı bildirilmiyor)",
                           "ru": "собственная настройка {tool}; ничего не передаётся (значение по умолчанию не "
                                 "сообщается)"},
    "effort_max_missing": {"en": "not offered by {model} (its highest: {top}); never lowered to another level",
                           "tr": "{model} bunu sunmuyor (en yükseği: {top}); asla başka bir düzeye düşürülmez",
                           "ru": "{model} не предлагает (высший уровень: {top}); никогда не понижается до другого"},
    "effort_old_package": {"en": "  effort: this local-ai-accounts takes no effort level (an older version; 0.4.6 "
                                 "takes one): {tool}'s own default is used",
                           "tr": "  effort: bu local-ai-accounts effort düzeyi almıyor (eski bir sürüm; 0.4.6 alır): "
                                 "{tool} aracının varsayılanı kullanılır",
                           "ru": "  effort: этот local-ai-accounts не принимает уровень effort (старая версия; 0.4.6 "
                                 "принимает): используется значение {tool} по умолчанию"},
    "effort_no_basis": {"en": "the package gave no levels", "tr": "paket düzey bildirmedi",
                        "ru": "пакет не сообщил уровней"},
    "effort_short": {"en": "effort {level}", "tr": "effort {level}", "ru": "effort {level}"},
    "effort_again": {"en": "effort must be chosen again", "tr": "effort yeniden seçilmeli",
                     "ru": "effort нужно выбрать заново"},
    "result_effort": {"en": " · effort {level}", "tr": " · effort {level}", "ru": " · effort {level}"},
    "result_effort_default": {"en": " · effort: the tool's default", "tr": " · effort: aracın varsayılanı",
                              "ru": " · effort: по умолчанию инструмента"},
    "effort_setting": {"en": "its own setting", "tr": "kendi ayarı", "ru": "собственная настройка"},
    # Under an answer (the owner's request of 2026-11-24): the level chosen, the one given to the tool and the one
    # the provider verified, each apart (no tool here reports the provider's check), and the tool's own record of it.
    "effort_three": {"en": "  effort: chosen {chosen} · given to {tool}: {how} · verified by the provider: not "
                           "reported",
                     "tr": "  effort: seçilen {chosen} · {tool} aracına iletilen: {how} · sağlayıcının doğruladığı: "
                           "bildirilmedi",
                     "ru": "  effort: выбрано {chosen} · передано {tool}: {how} · подтверждено провайдером: не "
                           "сообщено"},
    "effort_own_record": {"en": " · {tool}'s own record: {named}", "tr": " · {tool} kendi kaydında: {named}",
                          "ru": " · собственная запись {tool}: {named}"},
    "effort_not_taken": {"en": "  ! effort: {level} was given, but {reported} answered, which {takes} ({basis}): "
                               "{level} may not have applied",
                         "tr": "  ! effort: {level} iletildi, ama yanıtlayan {reported} {takes} ({basis}): {level} "
                               "uygulanmamış olabilir",
                         "ru": "  ! effort: передан {level}, но ответила {reported}, которая {takes} ({basis}): "
                               "{level} мог не примениться"},
    "takes_none": {"en": "takes no effort level", "tr": "hiçbir effort düzeyi almıyor",
                   "ru": "не принимает уровни effort"},
    "takes_only": {"en": "takes {levels} only", "tr": "yalnız {levels} alıyor", "ru": "принимает только {levels}"},
    # The effort step's one item when no level can be chosen (the owner's words of 2026-11-24: an alias whose version
    # is not known shows "Default · effort support not verified").
    "effort_default_unverified": {"en": "Default · effort support not verified",
                                  "tr": "Varsayılan · effort desteği doğrulanmadı",
                                  "ru": "По умолчанию · поддержка effort не подтверждена"},
    "effort_default_none": {"en": "Default · this model takes no effort level",
                            "tr": "Varsayılan · bu model effort düzeyi almıyor",
                            "ru": "По умолчанию · эта модель не принимает уровни effort"},
    "effort_default_old": {"en": "Default · this local-ai-accounts takes no effort level",
                           "tr": "Varsayılan · bu local-ai-accounts effort düzeyi almıyor",
                           "ru": "По умолчанию · этот local-ai-accounts не принимает уровни effort"},
    "effort_old_basis": {"en": "this local-ai-accounts takes no effort level (an older version; 0.4.6 takes one)",
                         "tr": "bu local-ai-accounts effort düzeyi almıyor (eski bir sürüm; 0.4.6 alır)",
                         "ru": "этот local-ai-accounts не принимает уровни effort (старая версия; 0.4.6 принимает)"},
    # A kept choice the model no longer takes: said, and chosen again; never lowered by itself.
    "effort_stale": {"en": "! the chat's effort {level} for {model} can no longer be given: {why}. Nothing was sent: "
                           "choose the effort again (Enter alone or Esc: nothing is sent)",
                     "tr": "! sohbetin {model} için effort seçimi {level} artık verilemez: {why}. Hiçbir şey "
                           "gönderilmedi: effort'u yeniden seçin (yalnız Enter ya da Esc: hiçbir şey gönderilmez)",
                     "ru": "! effort чата {level} для {model} больше нельзя передать: {why}. Ничего не отправлено: "
                           "выберите effort заново (пустой Enter или Esc: ничего не отправляется)"},
    "effort_chosen_again": {"en": "→ the chat's effort for {model}: {level} (chosen again)",
                            "tr": "→ sohbetin {model} için effort'u: {level} (yeniden seçildi)",
                            "ru": "→ effort чата для {model}: {level} (выбран заново)"},
    "effort_kept_invalid": {"en": "  ! your earlier {role} effort {level} for {model} is not offered now: choose again",
                            "tr": "  ! {model} için önceki {role} effort seçiminiz {level} şimdi sunulmuyor: yeniden "
                                  "seçin",
                            "ru": "  ! ваш прежний effort ({role}) {level} для {model} сейчас не предлагается: "
                                  "выберите снова"},
    "effort_pick_unverified": {"en": "  ! your {role} effort {level} for {model} cannot be given now: {why}; it is "
                                     "refused, never lowered, until you choose again (/models)",
                               "tr": "  ! {model} için {role} effort seçiminiz {level} şimdi verilemez: {why}; yeniden "
                                     "seçene dek (/models) reddedilir, asla düşürülmez",
                               "ru": "  ! ваш effort ({role}) {level} для {model} сейчас нельзя передать: {why}; "
                                     "отклоняется, никогда не понижается, пока вы не выберете снова (/models)"},
    "effort_differs": {"en": "  ! effort: {level} given to {tool}, but its own record names {named}",
                       "tr": "  ! effort: {tool} aracına {level} verildi, ama kendi kaydı {named} diyor",
                       "ru": "  ! effort: {tool} передан {level}, но его собственная запись называет {named}"},
    "effort_pick_missing": {"en": "  ! your {role} effort {level} for {model} is not among its levels now ({levels}): "
                                  "it is refused, never lowered, until you choose again (/models)",
                            "tr": "  ! {model} için {role} effort seçiminiz {level}, şimdi düzeyleri arasında yok "
                                  "({levels}): yeniden seçene dek (/models) reddedilir, asla düşürülmez",
                            "ru": "  ! ваш effort ({role}) {level} для {model} сейчас не среди его уровней "
                                  "({levels}): отклоняется, никогда не понижается, пока вы не выберете снова "
                                  "(/models)"},
    # Under each answer of the chat's model (the owner's request of 2026-11-24): the model selected and the one the
    # tool reports as having answered (an alias's version shows only there); then the effort and the time (local_wait).
    "answer_model": {"en": "  model: {selected} · answered, as {tool} reports it: {reported}",
                     "tr": "  model: {selected} · {tool} aracına göre yanıtlayan: {reported}",
                     "ru": "  модель: {selected} · ответила, по данным {tool}: {reported}"},
    "answer_model_none": {"en": "  model: {selected} · {tool} did not report the answering model",
                          "tr": "  model: {selected} · {tool} yanıtlayan modeli bildirmedi",
                          "ru": "  модель: {selected} · {tool} не сообщил отвечавшую модель"},
    "tool_default_model": {"en": "{tool}'s default", "tr": "{tool} varsayılanı", "ru": "по умолчанию {tool}"},
    # What /usage's figures mean, at its end (the owner's request of 2026-11-21); the English names in brackets are
    # the ones the questions' and the task's lines use.
    "usage_terms": {
        "en": "  terms:\n"
              "    input: what was sent to the model — your message and the context the tool adds\n"
              "    output: the answer the model wrote\n"
              "    thinking (reasoning): tokens the model spent reasoning before it answered; counted, not shown\n"
              "    cache read / cache write: input the provider read from its cache, or stored in it for later\n"
              "    total: the total the provider reports for each answer; never added up from the parts\n"
              "    not reported: the provider gave no such field; 0 means it reported zero",
        "tr": "  terimler:\n"
              "    girdi (input): modele giden metin — mesajınız ve aracın eklediği bağlam\n"
              "    çıktı (output): modelin yazdığı yanıt\n"
              "    düşünme (reasoning, thinking): modelin yanıtlamadan önce akıl yürütmeye harcadığı token; sayılır, "
              "gösterilmez\n"
              "    önbellek (cache read / cache write): sağlayıcının önbelleğinden okunan ya da sonrası için oraya "
              "yazılan girdi\n"
              "    toplam (total): sağlayıcının her yanıt için bildirdiği toplam; parçalardan hesaplanmaz\n"
              "    bildirilmedi: sağlayıcı o alanı vermedi; 0 ise sağlayıcı gerçekten sıfır bildirdi",
        "ru": "  термины:\n"
              "    вход (input): текст, отправленный модели, — ваше сообщение и контекст, который добавляет "
              "инструмент\n"
              "    выход (output): ответ, который написала модель\n"
              "    рассуждение (reasoning, thinking): токены, потраченные моделью на размышление перед ответом; "
              "считаются, не показываются\n"
              "    кэш (cache read / cache write): вход, прочитанный из кэша провайдера или записанный туда на "
              "будущее\n"
              "    всего (total): итог, который провайдер сообщает для каждого ответа; из частей не складывается\n"
              "    не сообщено: провайдер не дал этого поля; 0 — провайдер действительно сообщил ноль"},
    # The passing "/" menu (local_console.Slash): its keys' line, and what it says when no command starts so.
    "slash_hint": {"en": "↑↓ choose · Tab complete · Enter run · Esc close",
                   "tr": "↑↓ seç · Tab tamamla · Enter çalıştır · Esc kapat",
                   "ru": "↑↓ выбор · Tab дополнить · Enter выполнить · Esc закрыть"},
    "slash_none": {"en": "no command starts with {typed}: Enter says so and sends nothing to the model; Esc closes",
                   "tr": "{typed} ile başlayan komut yok: Enter bunu söyler, modele hiçbir şey gitmez; Esc kapatır",
                   "ru": "нет команды, начинающейся с {typed}: Enter скажет об этом и ничего не отправит модели; Esc "
                         "закрывает"},
    # The opening (the owner's request of 2026-11-24, third): the folder, a new or a resumed chat, the provider session.
    "folder": {"en": "  folder: {path}", "tr": "  klasör: {path}", "ru": "  папка: {path}"},
    "chat_new": {"en": "  new chat: nothing is kept for this folder yet",
                 "tr": "  yeni sohbet: bu klasör için henüz kayıt yok",
                 "ru": "  новый чат: для этой папки ещё ничего не сохранено"},
    "chat_resumed": {"en": "  resumed chat: {count} kept for this folder (the last {time})",
                     "tr": "  sürdürülen sohbet: bu klasörün {n} mesajı kayıtlı (sonuncusu {time})",
                     "ru": "  продолженный чат: сохранено сообщений этой папки: {n} (последнее {time})"},
    "session_same": {
        "en": "  provider session: {title} {thread} ({account}, last used {time}): the next question continues this "
              "same session while that account is signed in",
        "tr": "  sağlayıcı oturumu: {title} {thread} ({account}, son kullanım {time}): o hesap oturum açıkken sonraki "
              "soru bu aynı oturumu sürdürür",
        "ru": "  сессия провайдера: {title} {thread} ({account}, последний раз {time}): пока этот аккаунт подключён, "
              "следующий вопрос продолжит эту же сессию"},
    "session_local": {
        "en": "  provider session: none is kept for {title}: only the local history was restored; the next question "
              "gives it to a new session",
        "tr": "  sağlayıcı oturumu: {title} için kayıtlı oturum yok: yalnız yerel geçmiş geri yüklendi; sonraki soru "
              "onu yeni bir oturuma verir",
        "ru": "  сессия провайдера: для {title} сохранённой сессии нет: восстановлена только локальная история; "
              "следующий вопрос передаст её новой сессии"},
    "session_unsupported": {
        "en": "  provider session: {title} does not continue a session here: only the local history was restored; "
              "the next question gives it to a new session",
        "tr": "  sağlayıcı oturumu: {title} burada oturum sürdürmez: yalnız yerel geçmiş geri yüklendi; sonraki soru "
              "onu yeni bir oturuma verir",
        "ru": "  сессия провайдера: {title} здесь не продолжает сессии: восстановлена только локальная история; "
              "следующий вопрос передаст её новой сессии"},
    "session_unknown": {
        "en": "  provider session: not known here (this local-ai-accounts shows no sessions; 0.4.8 does); the local "
              "history was restored",
        "tr": "  sağlayıcı oturumu: burada bilinmiyor (bu local-ai-accounts oturumları göstermiyor; 0.4.8 gösterir); "
              "yerel geçmiş geri yüklendi",
        "ru": "  сессия провайдера: здесь неизвестна (эта версия local-ai-accounts не показывает сессии, 0.4.8 "
              "показывает); локальная история восстановлена"},
    "chat_none": {"en": "  chat: no model is chosen yet (/models chooses one)",
                  "tr": "  sohbet: henüz model seçilmedi (/models ile seçin)",
                  "ru": "  чат: модель ещё не выбрана (выберите в /models)"},
    "roles_later": {"en": "  writer and reviewer: not chosen yet; the first task asks for them (/models can choose "
                          "them now)",
                    "tr": "  yazıcı ve inceleyici: henüz seçilmedi; ilk görev bunları sorar (/models ile şimdi de "
                          "seçilebilir)",
                    "ru": "  автор и ревьюер: ещё не выбраны; первая задача спросит о них (в /models их можно "
                          "выбрать сейчас)"},
    "role_kept": {"en": "  {role} {choice}: kept for the first task, which sets the project up",
                  "tr": "  {role} {choice}: projeyi kuracak ilk görev için saklandı",
                  "ru": "  {role} {choice}: сохранено для первой задачи, которая настроит проект"},
    "kept_for_task": {"en": " (kept for the first task, which sets the project up)",
                      "tr": " (projeyi kuracak ilk görev için saklandı)",
                      "ru": " (сохранено для первой задачи, которая настроит проект)"},
    "no_chat_model": {"en": "no model is chosen for this folder's chat yet: /models chooses one (nothing was sent)",
                      "tr": "bu klasörün sohbeti için henüz model seçilmedi: /models ile seçin (hiçbir şey "
                            "gönderilmedi)",
                      "ru": "для чата этой папки модель ещё не выбрана: выберите её в /models (ничего не "
                            "отправлено)"},
    "task_no_git": {
        "en": "a task works on a copy of the folder's last commit, and {path} is not a git repository: run `git init` "
              "there and commit the files once; nothing was started",
        "tr": "bir görev klasörün son commit'inin bir kopyasında çalışır ve {path} bir git deposu değil: orada `git "
              "init` çalıştırıp dosyaları bir kez commit edin; hiçbir şey başlatılmadı",
        "ru": "задача работает с копией последнего коммита папки, а {path} не git-репозиторий: выполните там `git "
              "init` и один раз закоммитьте файлы; ничего не запущено"},
    "task_no_commit": {
        "en": "{path} is a git repository with no commit yet: commit the files once (git add, git commit); nothing "
              "was started",
        "tr": "{path} henüz commit'i olmayan bir git deposu: dosyaları bir kez commit edin (git add, git commit); "
              "hiçbir şey başlatılmadı",
        "ru": "в git-репозитории {path} ещё нет коммитов: один раз закоммитьте файлы (git add, git commit); ничего "
              "не запущено"},
    "task_not_top": {
        "en": "a task works on a whole git repository, and this one's top folder is {top}: open the chat there (ap "
              "chat in that folder) to start one; this folder's chat stays for questions; nothing was started",
        "tr": "bir görev bütün bir git deposunda çalışır ve bu deponun üst klasörü {top}: görev için sohbeti orada "
              "açın (o klasörde ap chat); bu klasörün sohbeti sorular için kalır; hiçbir şey başlatılmadı",
        "ru": "задача работает со всем git-репозиторием, а его верхняя папка — {top}: чтобы начать задачу, откройте "
              "чат там (ap chat в той папке); чат этой папки остаётся для вопросов; ничего не запущено"},

    # The task flow in the chat, the history and the rest of what the chat itself says (the owner's request of
    # 2026-11-27: the whole experience in the user's language; commands, file names and model ids stay as they are, and
    # a provider's own words are kept, with their meaning and the next step under them).
    "modes": {"en": '  A question gets an answer and changes nothing. "task: <what to change>" makes the change in a '
                    'copy of your last commit, then tests and reviews it. "/" lists everything you can do.',
              "tr": '  Bir soru yanıt alır ve hiçbir şeyi değiştirmez. "task: <değiştirilecek şey>" değişikliği son '
                    "commit'inizin bir kopyasında yapar, sonra test eder ve inceletir. \"/\" yapabileceğiniz her şeyi "
                    "listeler.",
              "ru": '  Вопрос получает ответ и ничего не меняет. "task: <что изменить>" вносит изменение в копию '
                    'вашего последнего коммита, затем тестирует его и отдаёт на ревью. "/" показывает всё, что можно '
                    'сделать.'},
    "history_none": {"en": "nothing in this chat yet", "tr": "bu sohbette henüz bir şey yok",
                     "ru": "в этом чате пока ничего нет"},
    "history_no_such": {"en": "no message {which}: the messages are 1 to {count}",
                        "tr": "{which} numaralı mesaj yok: mesajlar 1 ile {count} arasında",
                        "ru": "сообщения {which} нет: сообщения с 1 по {count}"},
    "history_older": {"en": "  ({n} older message(s): geçmiş <number> opens any of them)",
                      "tr": "  ({n} eski mesaj: geçmiş <numara> herhangi birini açar)",
                      "ru": "  (старых сообщений: {n}; history <номер> открывает любое)"},
    "history_foot": {"en": '  "geçmiş <number>" (history <number>) shows one message whole',
                     "tr": '  "geçmiş <numara>" (history <numara>) bir mesajı tümüyle gösterir',
                     "ru": '  "history <номер>" показывает одно сообщение целиком'},
    "last_time": {"en": "  last time ({time}):", "tr": "  son kez ({time}):", "ru": "  в прошлый раз ({time}):"},
    "last_you": {"en": "  you: {text}", "tr": "  siz: {text}", "ru": "  вы: {text}"},
    "kept_count": {"en": "  {n} messages are kept: geçmiş (history) lists them",
                   "tr": "  {n} mesaj saklı: geçmiş (history) bunları listeler",
                   "ru": "  сохранено сообщений: {n}; history показывает их"},
    "p_created": {"en": "task {task}: preparing a copy of your last commit",
                  "tr": "görev {task}: son commit'inizin bir kopyası hazırlanıyor",
                  "ru": "задача {task}: готовится копия вашего последнего коммита"},
    "p_tests": {"en": "running the tests…", "tr": "testler çalıştırılıyor…", "ru": "запуск тестов…"},
    "p_passed": {"en": "tests passed", "tr": "testler geçti", "ru": "тесты прошли"},
    "p_failed": {"en": "tests did not pass", "tr": "testler geçmedi", "ru": "тесты не прошли"},
    "p_exit": {"en": " (exit code {code})", "tr": " (çıkış kodu {code})", "ru": " (код выхода {code})"},
    "p_approved": {"en": "review: approved", "tr": "inceleme: onaylandı", "ru": "ревью: одобрено"},
    "p_verdict": {"en": "review: {verdict}", "tr": "inceleme: {verdict}", "ru": "ревью: {verdict}"},
    "p_changes": {"en": "changes requested", "tr": "değişiklik istendi", "ru": "запрошены изменения"},
    "p_fix": {"en": "fix round {n}: {why}", "tr": "düzeltme turu {n}: {why}", "ru": "раунд исправлений {n}: {why}"},
    "p_containers": {"en": "removed leftover test containers: {names}",
                     "tr": "kalan test konteynerleri kaldırıldı: {names}",
                     "ru": "удалены оставшиеся тестовые контейнеры: {names}"},
    "p_handover": {"en": "handover: the {role}'s first request carried this task's brief",
                   "tr": "devir: {role} ilk isteğinde bu görevin özetini aldı",
                   "ru": "передача: первый запрос ({role}) содержал сводку этой задачи"},
    "s_reviewing": {"en": "reviewing ({who})…", "tr": "inceleniyor ({who})…", "ru": "идёт ревью ({who})…"},
    "s_repair": {"en": "asking for a readable reply again…", "tr": "okunabilir bir yanıt yeniden isteniyor…",
                 "ru": "повторный запрос читаемого ответа…"},
    "s_fixing": {"en": "fixing ({who})…", "tr": "düzeltiliyor ({who})…", "ru": "исправление ({who})…"},
    "s_writing": {"en": "writing the change ({who})…", "tr": "değişiklik yazılıyor ({who})…",
                  "ru": "пишется изменение ({who})…"},
    "s_fixing_n": {"en": "fixing, step {n}…", "tr": "düzeltiliyor, adım {n}…", "ru": "исправление, шаг {n}…"},
    "s_writing_n": {"en": "writing, step {n}…", "tr": "yazılıyor, adım {n}…", "ru": "запись, шаг {n}…"},
    "o_completed": {"en": '→ completed. "result" shows the change and how to take it in; "usage" what it used.',
                    "tr": '→ tamamlandı. "result" değişikliği ve onu nasıl alacağınızı, "usage" neler harcandığını '
                          'gösterir.',
                    "ru": '→ завершено. "result" показывает изменение и как его принять, "usage" — что '
                          'израсходовано.'},
    "o_waiting": {"en": "→ waits for your approval: {what}", "tr": "→ onayınızı bekliyor: {what}",
                  "ru": "→ ждёт вашего одобрения: {what}"},
    "o_waiting_how": {"en": '  say "approve", or "reject: <why>"', "tr": '  "approve" ya da "reject: <neden>" yazın',
                      "ru": '  напишите "approve" или "reject: <почему>"'},
    "o_paused": {"en": "→ paused: {why}", "tr": "→ duraklatıldı: {why}", "ru": "→ приостановлено: {why}"},
    "o_paused_how": {"en": '  when that is solved, say "continue"', "tr": '  bu çözülünce "continue" yazın',
                     "ru": '  когда это решено, напишите "continue"'},
    "o_not_completed": {"en": '→ not completed: {why}. "result" shows the work; nothing is taken in by itself.',
                        "tr": '→ tamamlanmadı: {why}. "result" yapılan işi gösterir; hiçbir şey kendiliğinden '
                              'alınmaz.',
                        "ru": '→ не завершено: {why}. "result" показывает работу; ничего не принимается само.'},
    "o_stopped": {"en": '→ stopped while {status}: say "continue" to go on (a call whose outcome is not known is never '
                        'sent again)',
                  "tr": '→ şu aşamada durdu: {status}; sürdürmek için "continue" yazın (sonucu bilinmeyen bir çağrı '
                        'asla yeniden gönderilmez)',
                  "ru": '→ остановлено на этапе {status}: напишите "continue", чтобы продолжить (вызов с неизвестным '
                        'исходом не повторяется)'},
    "m_failed": {"en": "  meaning: the provider did not complete this call (its own words above); once its quota is "
                       "back, or with another model (/select), say continue",
                 "tr": "  anlamı: sağlayıcı bu çağrıyı tamamlamadı (kendi sözleri yukarıda); kotası dönünce ya da "
                       "başka bir modelle (/select) continue yazın",
                 "ru": "  значение: провайдер не завершил этот вызов (его слова выше); когда квота вернётся или с "
                       "другой моделью (/select), напишите continue"},
    "m_refused": {"en": "  meaning: nothing was sent: the call was refused before it went out (the reason above); fix "
                        "that (sign-in, statement, model) or choose another model (/select), then continue",
                  "tr": "  anlamı: hiçbir şey gönderilmedi: çağrı gitmeden reddedildi (neden yukarıda); onu düzeltin "
                        "(giriş, beyan, model) ya da başka bir model seçin (/select), sonra continue",
                  "ru": "  значение: ничего не отправлено: вызов отклонён до отправки (причина выше); исправьте это "
                        "(вход, заявление, модель) или выберите другую модель (/select), затем continue"},
    "m_uncertain": {"en": "  meaning: whether the call was answered is not known; nothing is sent again until you "
                          "settle it with the command below, after looking at the tool's own record",
                    "tr": "  anlamı: çağrının yanıtlanıp yanıtlanmadığı bilinmiyor; aracın kendi kaydına baktıktan "
                          "sonra aşağıdaki komutla çözene kadar hiçbir şey yeniden gönderilmez",
                    "ru": "  значение: неизвестно, был ли получен ответ; ничего не отправляется повторно, пока вы не "
                          "закроете вызов командой ниже, посмотрев собственный журнал инструмента"},
    "m_budget_requests": {"en": "  meaning: the task's model-call limit is reached; raise it (/limits), then continue",
                          "tr": "  anlamı: görevin model çağrısı sınırı doldu; artırın (/limits), sonra continue",
                          "ru": "  значение: достигнут лимит вызовов модели для задачи; увеличьте его (/limits), "
                                "затем continue"},
    "m_budget_time": {"en": "  meaning: the task's working time is used up; raise it (/limits), then continue",
                      "tr": "  anlamı: görevin çalışma süresi doldu; artırın (/limits), sonra continue",
                      "ru": "  значение: рабочее время задачи исчерпано; увеличьте его (/limits), затем continue"},
    "m_tests": {"en": "  meaning: the tests could not run (the reason above); fix the test environment (/environment, "
                      "/tests, /try-tests), then continue",
                "tr": "  anlamı: testler çalışamadı (neden yukarıda); test ortamını düzeltin (/environment, /tests, "
                      "/try-tests), sonra continue",
                "ru": "  значение: тесты не смогли запуститься (причина выше); исправьте среду тестов (/environment, "
                      "/tests, /try-tests), затем continue"},
    "m_unreadable": {"en": "  meaning: the model's reply could not be read; choose another model (/select), then "
                           "continue",
                     "tr": "  anlamı: modelin yanıtı okunamadı; başka bir model seçin (/select), sonra continue",
                     "ru": "  значение: ответ модели не удалось прочитать; выберите другую модель (/select), затем "
                           "continue"},
    "c_stopped": {"en": "stopped: nothing is sent again by itself; `continue` goes on from the last kept step",
                  "tr": "durduruldu: hiçbir şey kendiliğinden yeniden gönderilmez; `continue` son saklanan adımdan "
                        "sürdürür",
                  "ru": "остановлено: ничего не отправляется повторно само; `continue` продолжает с последнего "
                        "сохранённого шага"},
    "c_bye": {"en": "bye: the chat, its task and its conversation are kept; open it again to go on",
              "tr": "hoşça kalın: sohbet, görevi ve konuşması saklandı; sürdürmek için yeniden açın",
              "ru": "до свидания: чат, его задача и разговор сохранены; откройте его снова, чтобы продолжить"},
    "setup_ask": {"en": "{dir} is not a project of the task flow yet. Name who writes the code and who reviews it: a "
                        "tool the package offers with its model (claude:sonnet, opencode:opencode/<a free model>), and "
                        "the local-ai-accounts profile each one uses (signed in, with its statement made).",
                  "tr": "{dir} henüz görev akışının bir projesi değil. Kodu kimin yazacağını ve kimin inceleyeceğini "
                        "belirtin: paketin sunduğu bir araç ve modeli (claude:sonnet, opencode:opencode/<ücretsiz bir "
                        "model>) ve her birinin kullandığı local-ai-accounts profili (giriş yapılmış, beyanı "
                        "verilmiş).",
                  "ru": "{dir} ещё не проект потока задач. Укажите, кто пишет код и кто его проверяет: инструмент, "
                        "который предлагает пакет, с его моделью (claude:sonnet, opencode:opencode/<бесплатная "
                        "модель>), и профиль local-ai-accounts каждого (с выполненным входом и сделанным "
                        "заявлением)."},
    "setup_writer": {"en": "writer (provider:model): ", "tr": "yazıcı (sağlayıcı:model): ",
                     "ru": "автор (провайдер:модель): "},
    "setup_writer_profile": {"en": "writer's profile [default]: ", "tr": "yazıcının profili [default]: ",
                             "ru": "профиль автора [default]: "},
    "setup_reviewer": {"en": "reviewer (provider:model): ", "tr": "inceleyici (sağlayıcı:model): ",
                       "ru": "ревьюер (провайдер:модель): "},
    "setup_reviewer_profile": {"en": "reviewer's profile [default]: ", "tr": "inceleyicinin profili [default]: ",
                               "ru": "профиль ревьюера [default]: "},
    "setup_again": {"en": "not set up (the reason is above); try again",
                    "tr": "kurulmadı (neden yukarıda); yeniden deneyin",
                    "ru": "не настроено (причина выше); попробуйте снова"},
    "setup_none": {"en": "not set up: nothing was started; the chat goes on",
                   "tr": "kurulmadı: hiçbir şey başlatılmadı; sohbet sürüyor",
                   "ru": "не настроено: ничего не запущено; чат продолжается"},
    "w_role": {"en": "  {role} {choice} · profile {profile} · {account}",
               "tr": "  {role} {choice} · profil {profile} · {account}",
               "ru": "  {role} {choice} · профиль {profile} · {account}"},
    "w_chat": {"en": "  chat {choice} · profile {profile} · {account}",
               "tr": "  sohbet {choice} · profil {profile} · {account}",
               "ru": "  чат {choice} · профиль {profile} · {account}"},
    "w_chat_writer": {"en": "  chat: the writer's model answers the questions (/models chooses another)",
                      "tr": "  sohbet: soruları yazıcının modeli yanıtlar (/models başkasını seçer)",
                      "ru": "  чат: на вопросы отвечает модель автора (/models выбирает другую)"},
    "w_task": {"en": "  current task {task}: {status}", "tr": "  geçerli görev {task}: {status}",
               "ru": "  текущая задача {task}: {status}"},
    "proposal_dropped": {"en": "dropped: no task was started", "tr": "bırakıldı: görev başlatılmadı",
                         "ru": "отменено: задача не запущена"},
    "unknown_command": {"en": 'unknown command: /{body}; it was not sent to the model. "/" lists everything (for '
                              'example {known})',
                        "tr": 'bilinmeyen komut: /{body}; modele gönderilmedi. "/" her şeyi listeler (örneğin {known})',
                        "ru": 'неизвестная команда: /{body}; она не отправлена модели. "/" показывает всё (например, '
                              '{known})'},
    "in_terminal": {"en": "      in the terminal: {line}", "tr": "      terminalde: {line}",
                    "ru": "      в терминале: {line}"},
    "no_proposal": {"en": "nothing to answer yes or no to: no proposal waits (an answer that ends with `TASK: ...` "
                          "makes one)",
                    "tr": "evet ya da hayır denecek bir şey yok: bekleyen öneri yok (`TASK: ...` ile biten bir yanıt "
                          "öneri yapar)",
                    "ru": "отвечать да или нет не на что: предложения нет (его делает ответ, который заканчивается "
                          "`TASK: ...`)"},
    "propose": {"en": '→ start this as a task? "{text}" (yes / no)',
                "tr": '→ bu bir görev olarak başlatılsın mı? "{text}" (evet / hayır)',
                "ru": '→ начать это как задачу? "{text}" (да / нет)'},
    "q_not_answered": {"en": "! not answered ({status}): {message}", "tr": "! yanıtlanmadı ({status}): {message}",
                       "ru": "! нет ответа ({status}): {message}"},
    "qm_failed": {"en": "  meaning: the provider did not answer this question (its own words above); ask again later, "
                        "or choose another model (/models)",
                  "tr": "  anlamı: sağlayıcı bu soruyu yanıtlamadı (kendi sözleri yukarıda); daha sonra yeniden sorun "
                        "ya da başka bir model seçin (/models)",
                  "ru": "  значение: провайдер не ответил на этот вопрос (его слова выше); спросите позже или выберите "
                        "другую модель (/models)"},
    "qm_refused": {"en": "  meaning: nothing was sent: the question was refused before it went out (the reason above); "
                         "fix that (sign-in, statement, model) or choose another model (/models)",
                   "tr": "  anlamı: hiçbir şey gönderilmedi: soru gitmeden reddedildi (neden yukarıda); onu düzeltin "
                         "(giriş, beyan, model) ya da başka bir model seçin (/models)",
                   "ru": "  значение: ничего не отправлено: вопрос отклонён до отправки (причина выше); исправьте это "
                         "(вход, заявление, модель) или выберите другую модель (/models)"},
    "q_uncertain": {"en": "  whether it was answered is not known, and nothing is sent again; settle it after looking "
                          "at the tool's own record:",
                    "tr": "  yanıtlanıp yanıtlanmadığı bilinmiyor ve hiçbir şey yeniden gönderilmez; aracın kendi "
                          "kaydına baktıktan sonra çözün:",
                    "ru": "  неизвестно, был ли получен ответ, и ничего не отправляется повторно; закройте вызов, "
                          "посмотрев собственный журнал инструмента:"},
    "task_empty": {"en": 'say what to change after "task:"', "tr": '"task:" sonrasına neyin değişeceğini yazın',
                   "ru": 'напишите после "task:", что изменить'},
    "task_busy": {"en": "task {task} is {status}: one task at a time; say continue to go on with it",
                  "tr": "görev {task} şu durumda: {status}; aynı anda bir görev; sürdürmek için continue yazın",
                  "ru": "задача {task} в состоянии {status}: одна задача за раз; напишите continue, чтобы продолжить "
                        "её"},
    "no_task": {"en": 'no task yet: say "task: <what to change>"',
                "tr": 'henüz görev yok: "task: <değiştirilecek şey>" yazın',
                "ru": 'задач пока нет: напишите "task: <что изменить>"'},
    "no_pause": {"en": "nothing waits for an approval now", "tr": "şu an onay bekleyen bir şey yok",
                 "ru": "сейчас ничто не ждёт одобрения"},
    "role_usage": {"en": 'say "{name}: provider:model" (and @profile to change the profile)',
                   "tr": '"{name}: sağlayıcı:model" yazın (profili değiştirmek için @profil ekleyin)',
                   "ru": 'напишите "{name}: провайдер:модель" (и @профиль, чтобы сменить профиль)'},
    "role_set": {"en": "→ the {role} is now {choice}, profile {profile} (the earlier choice is kept in the project's "
                       "history)",
                 "tr": "→ {role} artık {choice}, profil {profile} (önceki seçim projenin geçmişinde saklı)",
                 "ru": "→ {role} теперь {choice}, профиль {profile} (прежний выбор сохранён в истории проекта)"},
    "select_usage": {"en": "/select writer|reviewer <provider:model>[@profile]: this task's writer or reviewer from "
                           "its next call (the project's own choice stays); then continue",
                     "tr": "/select writer|reviewer <sağlayıcı:model>[@profil]: yalnız bu görevin yazıcısı ya da "
                           "inceleyicisi, bir sonraki çağrısından (projenin kendi seçimi kalır); sonra continue",
                     "ru": "/select writer|reviewer <провайдер:модель>[@профиль]: автор или ревьюер только этой "
                           "задачи, со следующего вызова (выбор проекта остаётся); затем continue"},
    "select_done": {"en": "→ in this task the {role} is now {choice} (profile {profile}) from its next call; the "
                          "earlier choice is kept in the task's history",
                    "tr": "→ bu görevde {role} artık {choice} (profil {profile}), bir sonraki çağrısından itibaren; "
                          "önceki seçim görevin geçmişinde saklı",
                    "ru": "→ в этой задаче {role} теперь {choice} (профиль {profile}), со следующего вызова; прежний "
                          "выбор сохранён в истории задачи"},
    "select_handover": {"en": "  on continue, its first request carries this task's handover: the goal, your "
                              "decisions, the work, the tests, open findings, why it stopped and the next step, from "
                              "the task's record (no extra model call); a pause waiting for you stays waiting",
                        "tr": "  continue dediğinizde ilk isteği bu görevin devir özetini taşır: amaç, kararlarınız, "
                              "yapılan iş, testler, açık bulgular, neden durduğu ve sıradaki adım; görevin kaydından "
                              "(ek model çağrısı yok); sizi bekleyen bir onay beklemede kalır",
                        "ru": "  после continue его первый запрос несёт сводку передачи этой задачи: цель, ваши "
                              "решения, работу, тесты, открытые замечания, почему она остановилась и следующий шаг, из "
                              "записи задачи (без дополнительного вызова модели); ожидающее вашего решения остаётся "
                              "ожидающим"},
    "handover_goes": {"en": "→ handover: the new {role}'s first request carries this task's brief (made from its "
                            "record; no extra model call)",
                      "tr": "→ devir: yeni {role} ilk isteğinde bu görevin özetini alır (kaydından üretilir; ek model "
                            "çağrısı yok)",
                      "ru": "→ передача: первый запрос нового исполнителя ({role}) несёт сводку этой задачи (из её "
                            "записи; без дополнительного вызова модели)"},
}
# What a pause's kind means, under the provider's own words (the chat's outcome): its TEXT key.
MEANINGS = {"failed": "m_failed", "refused": "m_refused", "uncertain": "m_uncertain",
            "budget_requests": "m_budget_requests", "budget_time": "m_budget_time", "environment": "m_tests",
            "tests_not_run": "m_tests", "unreadable": "m_unreadable"}


@dataclass(frozen=True)
class Command:
    """One thing the chat does, or shows how to do in a terminal. The `/` list, help and what a typed line does all
    read COMMANDS, so they cannot disagree. Its name is English, for everyone; `aliases` are the older words that still
    work (Turkish, as fold() leaves them); `about` is a short description in English, Turkish and Russian. A command
    with `run` is the chat's (its method); one without is the terminal's, and `terminal` holds its command lines:
    (program, *arguments), program "tasks" (local_tasks.py), "package" (local-ai-accounts' own command line) or "ap";
    {dir}, {profile} and {task} are filled in, <...> is the user's to choose."""
    name: str
    about: Mapping[str, str]
    usage: str = ""                              # what follows the name, as the list shows it
    aliases: tuple[str, ...] = ()
    run: str | None = None
    # "" | "text" (`word: text`) | "note" (`word[: note]`) | "number" (`word [n]`) | "refresh" (`word [yenile]`) |
    # "models" (`word [tool][@profile] [refresh]`) | "connect" (`word [tool][@profile]`) | "language"
    # (`word [en|tr|ru]`)
    takes: str = ""
    model: bool = False
    terminal: tuple[tuple[str, ...], ...] = ()

    @property
    def names(self) -> tuple[str, ...]:
        """Its words, as fold() leaves them; each works after "/" too."""
        return (self.name, *self.aliases)

    @property
    def shown(self) -> str:
        """How it is typed, as the list shows it."""
        return f"/{self.name}" + (f" {self.usage}" if self.usage else "")


def about(en: str, tr: str, ru: str) -> dict[str, str]:
    return {"en": en, "tr": tr, "ru": ru}


def _package(*args: str) -> tuple[str, ...]:
    return ("package", "--profile", "{profile}", *args)


def _tasks(*args: str) -> tuple[str, ...]:
    return ("tasks", *args)


# What the chat and the platform can do, by what is typed (the words fold()ed). Each terminal command line is one the
# command line's own parser accepts (tests/test_local_chat_menu.py); nothing here is a promise of a command not built.
COMMANDS = (
    Command("accounts", about("connected accounts and their plans, as last known; refresh checks them now (no model "
                              "call)",
                              "bağlı hesaplar ve planları, son bilinen hâliyle; refresh şimdi denetler (model çağrısı "
                              "yok)",
                              "подключённые аккаунты и их планы, как известно; refresh проверяет сейчас (без вызова "
                              "модели)"),
            "[refresh]", ("hesaplar",), "accounts_view", "refresh"),
    Command("alternatives", about("alternative models, used only after a used-up quota or a missing model",
                                  "yedek modeller: yalnız kota bitince ya da model bulunmayınca kullanılır",
                                  "запасные модели: только после исчерпания квоты или при отсутствии модели"),
            aliases=("alternatifler",),
            terminal=(_tasks("project", "set-role", "--dir", "{dir}", "--role", "coder", "--use", "<provider:model>",
                             "--alt", "<provider:model>", "--why", "<why>"),)),
    Command("approve", about("allow the step the task waits at", "görevin beklediği adıma izin ver",
                             "разрешить шаг, которого ждёт задача"),
            "[note]", ("onayla",), "approve", "note", True),
    Command("check", about("the install's check: the pinned packages, local-ai-accounts, the task flow",
                           "kurulum denetimi: sabitlenmiş paketler, local-ai-accounts, görev akışı",
                           "проверка установки: закреплённые пакеты, local-ai-accounts, поток задач"),
            aliases=("kontrol",), terminal=(_tasks("check"),)),
    Command("connect", about("sign in to a provider with its official sign-in, then choose from its models",
                             "bir sağlayıcıya resmî girişiyle giriş yap, sonra modellerinden seç",
                             "войти в провайдера его официальным входом, затем выбрать из его моделей"),
            "[tool][@profile]", ("baglan",), "connect", "connect"),
    Command("continue", about("go on from where the task stopped; a call whose outcome is not known is never sent "
                              "again",
                              "görevi durduğu yerden sürdür; sonucu bilinmeyen bir çağrı asla yeniden gönderilmez",
                              "продолжить задачу с места остановки; вызов с неизвестным исходом не повторяется"),
            aliases=("devam",), run="go_on", model=True),
    Command("disconnect", about("sign out of a tool; checked after", "bir aracın oturumunu kapat; sonra denetlenir",
                                "выйти из инструмента; с проверкой после"),
            terminal=(_package("--provider", "<tool>", "disconnect"),)),
    Command("environment", about("the test environment: an image already on this computer that you approve",
                                 "test ortamı: bu bilgisayarda zaten olan, onayladığınız bir imaj",
                                 "среда тестов: образ, уже имеющийся на компьютере и одобренный вами"),
            aliases=("ortam",),
            terminal=(_tasks("project", "set-environment", "--dir", "{dir}", "--image", "<image>", "--why", "<why>"),
                      _tasks("project", "set-environment", "--dir", "{dir}", "--default"))),
    Command("help", about("this list", "bu liste", "этот список"), aliases=("yardim", "?"), run="menu"),
    Command("history", about("the messages by number, or one whole", "mesajlar numarasıyla ya da biri tümüyle",
                             "сообщения по номерам или одно целиком"),
            "[number]", ("gecmis",), "history", "number"),
    Command("language", about("the language of these descriptions", "bu açıklamaların dili", "язык этих описаний"),
            "[en|tr|ru]", run="set_language", takes="language"),
    Command("limits", about("the task's limits: fix rounds, model calls, minutes and turns",
                            "görev sınırları: düzeltme turları, model çağrıları, dakikalar, adımlar",
                            "лимиты задачи: раунды исправлений, вызовы модели, минуты, шаги"),
            aliases=("limitler",),
            terminal=(_tasks("project", "set-limits", "--dir", "{dir}", "--max-requests", "<n>", "--why", "<why>"),)),
    Command("models", about("a tool's models for your account, with their cost; choose one for the chat, the writer "
                            "or the reviewer",
                            "bir aracın hesabınızdaki modelleri ve ücretleri; sohbet, yazıcı ya da inceleyici için "
                            "birini seçin",
                            "модели инструмента для вашего аккаунта и их стоимость; выбор для чата, автора или "
                            "ревьюера"),
            "[tool][@profile] [refresh]", ("modeller",), "models_view", "models"),
    Command("no", about("after a proposal: do not start it", "bir öneriden sonra: başlatma",
                        "после предложения: не запускать"),
            aliases=("n", "hayir", "h"), run="answer"),
    Command("quit", about("leave; everything is kept", "çık; her şey saklanır", "выйти; всё сохраняется"),
            aliases=("exit", "cik", "cikis"), run="leave"),
    Command("reject", about("refuse the step the task waits at; the writer is told why",
                            "görevin beklediği adımı reddet; yazıcıya nedeni söylenir",
                            "отклонить шаг, которого ждёт задача; автору сообщается причина"),
            "[why]", ("reddet",), "reject", "note", True),
    Command("result", about("the task's change, and the git commands that take it in",
                            "görevin değişikliği ve onu almak için git komutları",
                            "изменение задачи и команды git, чтобы его принять"),
            aliases=("sonuc",), run="result"),
    Command("review", about("ask Codex for an opinion on the tested change",
                            "test edilmiş değişikliği Codex’e incelet", "попросить Codex проверить изменения"),
            "codex [instruction]", run="review", takes="text", model=True),
    Command("reviewer", about("who reviews from now on", "bundan sonra kim inceler", "кто проверяет с этого момента"),
            "provider:model[@profile]", ("inceleyici",), "set_reviewer", "text"),
    Command("select", about("this task's writer or reviewer, from its next call; continue then hands the task over",
                            "yalnız bu görevin yazıcısı ya da inceleyicisi, bir sonraki çağrısından; continue görevi "
                            "devreder",
                            "автор или ревьюер только этой задачи, со следующего вызова; continue передаёт задачу"),
            "writer|reviewer <provider:model>", ("sec",), "select_role", "text"),
    Command("settings", about("the project's writer, reviewer, tests, environment and limits",
                              "projenin yazıcısı, inceleyicisi, testleri, ortamı ve sınırları",
                              "автор, ревьюер, тесты, среда и лимиты проекта"),
            aliases=("ayarlar",), run="settings"),
    Command("settle", about("settle a call cut short, after looking at the tool's own record",
                            "yarıda kesilen bir çağrıyı, aracın kendi kaydına baktıktan sonra çöz",
                            "закрыть прерванный вызов, посмотрев собственный журнал инструмента"),
            aliases=("coz",), terminal=(_package("ops", "--resolve", "<op>", "--as", "<answered|not-answered>"),)),
    Command("setup", about("the short command ap: once, then `ap chat` in every new terminal",
                           "kısa komut ap: bir kez kurun, sonra her yeni terminalde `ap chat`",
                           "короткая команда ap: один раз, затем `ap chat` в любом новом терминале"),
            aliases=("kurulum",), terminal=(("ap", "setup"), ("ap", "setup", "--remove"))),
    Command("statement", about("your paid-usage statement, only after you checked that setting of the account",
                               "ücretli kullanım beyanınız, yalnız hesabın o ayarını denetledikten sonra",
                               "ваше заявление о платном использовании, только после проверки этой настройки "
                               "аккаунта"),
            aliases=("beyan",), terminal=(_package("--provider", "<tool>", "confirm"),
                                          _package("--provider", "<tool>", "confirm", "--i-checked"))),
    Command("status", about("where the current task stands", "geçerli görev ne durumda", "состояние текущей задачи"),
            "[details]", ("durum",), "status", "details"),
    Command("task", about("start a change in a copy of your last commit, then tested and reviewed; one at a time",
                          "son commit'inizin bir kopyasında değişiklik başlat; sonra test edilir ve incelenir; bir "
                          "seferde bir tane",
                          "начать изменение в копии последнего коммита, затем тесты и ревью; по одному"),
            "<what to change>", ("gorev",), "start", "text", True),
    Command("tasks", about("the project's tasks", "projenin görevleri", "задачи проекта"), aliases=("gorevler",),
            run="task_list"),
    Command("tests", about("Lite: the project's own test command, instead of pytest",
                           "Lite: pytest yerine projenin kendi test komutu",
                           "Lite: собственная команда тестов проекта вместо pytest"),
            aliases=("testler",),
            terminal=(_tasks("project", "set-tests", "--dir", "{dir}", "--command", "<command>", "--test-cwd",
                             "<folder>"), _tasks("project", "set-tests", "--dir", "{dir}", "--pytest"))),
    Command("try-tests", about("try the tests once, as a task would run them, with no model",
                               "testleri bir görevin çalıştıracağı gibi bir kez dene, model olmadan",
                               "запустить тесты один раз, как в задаче, без модели"),
            aliases=("dene",), terminal=(_tasks("project", "try-tests", "--dir", "{dir}"),)),
    Command("usage", about("what the questions and the task used, from the records",
                           "soruların ve görevin harcadıkları, kayıtlardan",
                           "сколько израсходовали вопросы и задача, по записям"),
            "[details]", ("kullanim",), "usage", "details"),
    Command("writer", about("who writes the code from now on", "bundan sonra kodu kim yazar",
                            "кто пишет код с этого момента"),
            "provider:model[@profile]", ("yazici", "coder"), "set_writer", "text"),
    Command("yes", about("after a proposal: start it as a task", "bir öneriden sonra: görev olarak başlat",
                         "после предложения: запустить как задачу"),
            aliases=("y", "evet", "e"), run="answer"),
)
BY_NAME = {name: command for command in COMMANDS for name in command.names}
SHOWN_WIDTH = max(len(command.shown) for command in COMMANDS)
FREE_TEXT = ("<command>", "<why>")          # shown in quotes: what replaces them holds spaces


# What a status answer says of a tool in a profile, each apart: signed in (connected, or not verified until the user's
# statement holds), not signed in, the tool not found, found but not started, its status query failed, blocked.
USABLE_STATES = ("connected", "not verified")
# Stable results, not checked again by /models unless asked (refresh): the others may have been passing troubles.
SETTLED_STATES = ("not signed in", "blocked")
# How the package's command line says that a tool could not be started (run_tool: "could not start <title>: ...").
NOT_STARTED = re.compile(r"(?i)could not start\b")
NOT_INSTALLED = re.compile(r"(?i)\bis not installed on this computer\b")


def account_info(code: int | None, data: Any) -> dict[str, Any]:
    """What the package's own status query (`status --json`) says of one tool in one profile, as the chat keeps and
    shows it: its state, one of connected, not verified, not signed in, not found (no program of the tool where the
    package looks), not started (found, but starting it failed), query failed (it ran, but its answer could not be
    read), blocked; the account's sign-in kind, the address as the package masked it, the tool's own key for an
    account with no address, the plan as the tool reported it (None when it reported none: never guessed), the
    paid-usage state, and why (for a state that is not usable). `text` says it in a line, in English."""
    if not isinstance(data, Mapping):
        return _info("query failed", why="the status query gave no answer")
    if data.get("error"):
        why = printable(data["error"])
        state = ("not started" if NOT_STARTED.search(why) else "not found" if NOT_INSTALLED.search(why) else
                 "query failed")
        return _info(state, why=why)
    if data.get("blocked"):
        return _info("blocked", why=printable(data.get("reason") or "by local-ai-accounts"))
    if data.get("supported") is False:
        return _info("not found", why=printable(data.get("reason") or "it is not installed on this computer"))
    account = data.get("account") if isinstance(data.get("account"), Mapping) else {}
    mode, email, plan = account.get("mode"), account.get("email"), account.get("plan")
    paid = (data.get("paid_usage") or {}).get("state") if isinstance(data.get("paid_usage"), Mapping) else None
    found = {"mode": mode if isinstance(mode, str) else None,
             "email": str(email) if email and email != "unknown" else None,
             "plan": str(plan) if isinstance(plan, str) and plan.strip() else None,
             "key": str(account["key"]) if account.get("key") else None, "paid": paid}
    if mode in USABLE:
        return _info("connected" if paid is not None and str(paid).startswith("none") else "not verified", **found)
    if mode == "none":
        return _info("not signed in", **found)
    if mode in ("apikey", "other"):
        return _info("blocked", why=f"a sign-in the package does not use ({printable(account.get('note') or mode)})",
                     **found)
    return _info("query failed", why=printable(account.get("note") or "the tool did not say"), **found)


def _info(state: str, *, why: str | None = None, mode: str | None = None, email: str | None = None,
          plan: str | None = None, key: str | None = None, paid: Any = None) -> dict[str, Any]:
    found = {"state": state, "why": why, "mode": mode, "email": email, "plan": plan, "key": key, "paid": paid}
    who = ("no sign-in, free models only" if mode == "free" else printable(email) if email else
           "an account with no e-mail address shown")
    text = {"connected": f"connected: {who}" + (f", plan {printable(plan)}" if plan and mode != "free" else ""),
            "not verified": f"not verified: {who}; paid usage beyond the plan: {printable(paid or 'not checked')} "
                            f"(until your statement holds, calls are refused: /statement)",
            "not signed in": "not signed in (/connect)", "not found": f"tool not found: {why}",
            "not started": f"found but could not be run: {why}", "query failed": f"status query failed: {why}",
            }.get(state, f"{state}: {why}")
    return {**found, "text": text}


def account_state(code: int | None, data: Any) -> str:
    """The package's status answer for one tool in one profile, in a few words (English): connected (with the masked
    e-mail address, or "no sign-in, free models only"), not verified (signed in, but the gate does not yet count paid
    usage as ruled out), not signed in, tool not found, found but could not be run, status query failed, or
    blocked."""
    return str(account_info(code, data)["text"])


def package_folder(api: ModuleType) -> str | None:
    """The folder that holds the package `api` belongs to: on PYTHONPATH, its command line runs this same code."""
    package = sys.modules.get(api.__name__.rpartition(".")[0])
    origin = getattr(package, "__file__", None)
    return str(Path(origin).resolve().parents[1]) if origin else None


def package_query(chat: Chat, profile: str, provider: str, *command: str,
                  timeout: float = 300.0) -> tuple[int | None, Any]:
    """One of the package's own safe queries through its command line, in a process of its own (so that several can
    run at a time), started in the project's folder: its exit code and its JSON (lines printed before the JSON, such
    as a list's changes, as `notes`), or {"error": ...} with what it printed instead. It reads no credential file's
    contents."""
    folder = package_folder(chat.api)
    if folder is None:
        return None, {"error": "local-ai-accounts' own command line is not here"}
    argv = [sys.executable, "-B", "-m", chat.api.__name__.rpartition(".")[0],
            *(["--home", chat.args.home] if chat.args.home else []), "--profile", profile, "--provider", provider,
            *command]
    env = {**chat.env, "PYTHONIOENCODING": "utf-8",
           "PYTHONPATH": os.pathsep.join(part for part in (folder, chat.env.get("PYTHONPATH")) if part)}
    try:
        done = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
                              cwd=str(chat.dir), timeout=timeout, stdin=subprocess.DEVNULL, check=False)
    except subprocess.TimeoutExpired:
        return None, {"error": f"no answer within {timeout:.0f} s"}
    except OSError as exc:
        return None, {"error": f"{type(exc).__name__}: {exc}"}
    text = done.stdout
    start = re.search(r"^\{", text, re.M)
    try:
        found = json.loads(text[start.start():]) if start else None
    except ValueError:
        found = None
    if not isinstance(found, dict):
        said = "\n".join(part.strip() for part in (done.stderr, text) if part.strip())
        return done.returncode, {"error": said[:400] or f"no answer (exit code {done.returncode})"}
    notes = [line.strip() for line in text[:start.start()].splitlines() if line.strip()] if start else []
    return done.returncode, {**found, "notes": notes} if notes else found


def package_status(chat: Chat, profile: str, provider: str) -> tuple[int | None, Any]:
    """`status --json`: the tool's own status command, such as `claude auth status` (no model call, no usage
    record)."""
    return package_query(chat, profile, provider, "status", "--json")


def package_models(chat: Chat, profile: str, provider: str, refresh: bool) -> tuple[int | None, Any]:
    """`models --json`: the list the package keeps, with each model's cost and availability for the account signed in
    now; with `refresh`, the tool's own list read now first (no model call)."""
    return package_query(chat, profile, provider, "models", *(["--refresh"] if refresh else []), "--json")


def found_profiles(chat: Chat) -> list[str]:
    """The local-ai-accounts profiles on this computer, by their folders' names only (the package keeps each under
    <its data folder>/profiles/<name>; nothing inside is read)."""
    package = chat.api.__name__.rpartition(".")[0]
    try:
        home = importlib.import_module(f"{package}.home") if package else None
    except ImportError:
        return []
    default_home = getattr(home, "default_home", None)
    if not callable(default_home):
        return []
    try:
        base = Path(chat.args.home) if chat.args.home else Path(default_home(chat.env))
        return sorted(path.name for path in (base / "profiles").iterdir() if path.is_dir() and NAME.match(path.name))
    except (OSError, TypeError, ValueError):
        return []


def package_sign_in(chat: Any, profile: str, provider: str) -> int | None:
    """A package tool's official sign-in, which the user chose (the shared one, local_sign_in; the owner's request of
    2026-11-27): local-ai-accounts' own `connect` for the profile and tool, which runs the tool's sign-in in that
    profile's own folder (its account separation). How it goes is the tool's definition's (0.4.10's setup facts: it
    prints the address of the attempt, read here as it comes, or it is the tool's own screen, in this terminal; an
    older package says neither: its screen). Its exit code (None: it did not run or end)."""
    folder = package_folder(chat.api)
    package = chat.api.__name__.rpartition(".")[0] or "local_ai_accounts"
    argv = (sys.executable, "-B", "-m", package, *(["--home", chat.args.home] if chat.args.home else []),
            "--profile", profile, "--provider", provider, "connect")
    env = {**chat.env, "PYTHONIOENCODING": "utf-8", "PYTHONUNBUFFERED": "1",
           **({"PYTHONPATH": os.pathsep.join(part for part in (folder, chat.env.get("PYTHONPATH")) if part)}
              if folder else {})}
    row = chat.registry(profile).get(provider) or {}
    setup = row.get("setup") if isinstance(row.get("setup"), Mapping) else {}
    command, programs = sign_in_command(setup, provider)
    output = local_sign_in.ADDRESS if setup.get("sign_in_output") == local_sign_in.ADDRESS else local_sign_in.SCREEN
    opens = setup.get("sign_in_opens_browser")
    shown = f"{command} — {local_setup.text(chat.language, 'through_package', profile=printable(profile))}"
    return local_sign_in.run(chat, local_sign_in.Plan(printable(row.get("title") or provider), programs[0], argv,
                                                      shown, chat.dir, env, output,
                                                      opens if isinstance(opens, bool) else None))


def sign_in_command(setup: Mapping[str, Any], provider: str) -> tuple[str, tuple[str, ...]]:
    """A package tool's sign-in as its definition names it ("claude auth login --claudeai"; an older package names
    none: "local-ai-accounts connect"), and the programs it is found as."""
    programs = tuple(printable(name) for name in setup.get("programs") or ()) or (printable(provider),)
    args = [printable(arg) for arg in setup.get("sign_in") or ()]
    return (" ".join([programs[0], *args]) if args else "local-ai-accounts connect"), programs


# The package's queries, its sign-in and the console, which the tests replace with stand-ins.
STATUS_QUERY: Any = package_status
MODELS_QUERY: Any = package_models
PROFILES_FOUND: Any = found_profiles
PACKAGE_SIGN_IN: Any = package_sign_in
CONSOLE: Any = local_console.console_for


def fold(text: str) -> str:
    """Text as the words are matched: lower case, Turkish letters and accents as plain ones (görev -> gorev,
    KULLANIM -> kullanim, GEÇMİŞ -> gecmis)."""
    plain = unicodedata.normalize("NFKD", text.replace("ı", "i").replace("İ", "I"))
    return "".join(char for char in plain if not unicodedata.combining(char)).lower()


def choice_text(role: Mapping[str, Any]) -> str:
    return f"{role.get('provider')}:{role.get('model')}" if role.get("model") else str(role.get("provider"))


# The effort levels' order where a tool's own names are known (Codex's none to xhigh, Claude Code's low to max), so
# that "its highest" is said right; a level not here keeps the tool's own order.
EFFORT_ORDER = ("none", "minimal", "low", "medium", "high", "xhigh", "max")


def effort_of(role: Mapping[str, Any]) -> str | None:
    """A role's or a pick's effort level as kept, or None (the tool's own default)."""
    effort = role.get("effort")
    return effort if isinstance(effort, str) and EFFORT.match(effort) else None


def count_of(usage: Any, name: str) -> Any:
    """One count of a call's usage as the package gives it (its Usage, or a mapping): None when there is none."""
    if usage is None:
        return None
    return usage.get(name) if isinstance(usage, Mapping) else getattr(usage, name, None)


# A message's tokens as its turn record keeps them (the ACP sessions' names), and the package's name for each. A
# call's record gives a total of the package's own (input plus output), never the provider's: it is not taken.
USAGE_KEYS = ("input", "output", "thought", "cached", "cache_write", "total")
REPORTED_KEYS = USAGE_KEYS[:-1]
PACKAGE_NAMES = {"thought": "reasoning"}


def usage_sums(calls: Sequence[Any], keys: Sequence[str] = USAGE_KEYS) -> dict[str, int | None]:
    """The counts of some calls (the package's Usage or mappings), each summed when every call reported it, else
    None: never a part taken for the whole."""
    found: dict[str, int | None] = {}
    for key in keys:
        values = [count_of(call, PACKAGE_NAMES.get(key, key)) for call in calls]
        found[key] = sum(values) if values and all(local_wait.is_count(value) for value in values) else None
    return found


def effort_suffix(role: Mapping[str, Any]) -> str:
    """", effort high" after a choice that has one; nothing for the tool's own default."""
    effort = effort_of(role)
    return f", effort {printable(effort)}" if effort else ""


def highest(levels: Sequence[str]) -> str:
    """The highest of a model's effort levels: by EFFORT_ORDER where the names are known there, else the last one."""
    known = [level for level in levels if level in EFFORT_ORDER]
    return max(known, key=EFFORT_ORDER.index) if known else levels[-1]


def parse_models(argument: str) -> tuple[str | None, str | None, bool] | None:
    """`/models`' argument: [tool][@profile] [refresh]; None when it is not one."""
    words = argument.split()
    refresh = bool(words) and fold(words[-1]) in REFRESH
    if refresh:
        words = words[:-1]
    if len(words) > 1:
        return None
    if not words:
        return None, None, refresh
    tool, at, profile = words[0].partition("@")
    tool = fold(tool)
    if (tool and not PROVIDER.match(tool)) or (at and not NAME.match(profile)):
        return None
    return tool or None, profile if at else None, refresh


def parse_connect(argument: str) -> tuple[str | None, str | None] | None:
    """`/connect`'s argument: [tool][@profile]; None when it is not one."""
    parsed = parse_models(argument)
    if parsed is None or parsed[2]:
        return None
    return parsed[0], parsed[1]


def fingerprint(entry: Mapping[str, Any]) -> dict[str, Any]:
    """Which account a kept check names: its sign-in kind, masked address, key and plan."""
    return {"mode": entry.get("mode"), "account": entry.get("account"), "key": entry.get("key"),
            "plan": entry.get("plan")}


def access(row: Mapping[str, Any], own: bool) -> str:
    """Whether this account's access to a model is verified: "used" (it answered for this account), "own" (in a list
    the tool gave for this account, read for it), else "not" (a general list: documentation, or a priced catalog that
    is the same for every account)."""
    if row.get("availability") == "used":
        return "used"
    return "own" if own and row.get("availability") == "listed" and row.get("price") is None else "not"


def billing_label(row: Mapping[str, Any], language: str) -> str:
    kind = row.get("billing")
    return TEXT[f"billing_{kind}" if kind in ("free", "included", "paid") else "billing_unknown"][language]


def when(time: Any) -> str:
    """A time the package or the chat wrote (ISO 8601, UTC), as the chat shows it."""
    text = printable(time)
    return f"{text[:16].replace('T', ' ')} UTC" if re.match(r"\d{4}-\d\d-\d\dT\d\d:\d\d", text) else text


def local_time(time: Any) -> str:
    """A record's time (kept in UTC) as this computer's local time, to the minute; as it is when it is not one."""
    try:
        moment = datetime.fromisoformat(str(time))
    except ValueError:
        return printable(time) if time else "?"
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone().strftime("%Y-%m-%d %H:%M")


def command_menu(language: str, color: bool = True) -> local_console.Slash:
    """The passing menu "/" opens in a console (the owner's word of 2026-11-24): every command of COMMANDS, A to Z by
    its English name, found by it or by its older words, with its description in the user's language and the same
    marks as the list's; reverse video for the chosen line unless colour is off ("›" marks it anyway). Opening,
    filtering and closing it starts nothing and asks no model; Enter gives the line to the chat as if typed whole."""
    entries = [local_console.Entry(command.name, tuple(fold(word) for word in command.names),
                                   command.about[language] + (
                                       f" {TEXT['terminal_mark'][language]}" if command.terminal else
                                       f" {TEXT['model_mark'][language]}" if command.model else ""))
               for command in COMMANDS]
    return local_console.Slash(entries, fold, TEXT["slash_hint"][language], TEXT["slash_none"][language], color)


def has_model(chat: Mapping[str, Any]) -> bool:
    """Whether a role names a tool: the chat's own choice, or the writer's; none in a folder with neither."""
    return bool(chat.get("provider")) and chat.get("provider") != "None"


def interactive(stream: Any) -> bool:
    """Whether the chat reads a terminal (where the user types), not a pipe or a file."""
    try:
        return bool(callable(getattr(stream, "isatty", None)) and stream.isatty())
    except (OSError, ValueError):
        return False


def fit(parts: Sequence[str], width: int) -> list[str]:
    """The role line: one line when it fits the terminal's width, else two (as many parts on the first as fit); a line
    still too long is cut with "…"."""
    room = max(20, width - 1)
    whole = "  " + " · ".join(parts)
    if len(whole) <= room:
        return [whole]
    first: list[str] = []
    for part in parts:
        if first and len("  " + " · ".join([*first, part])) > room:
            break
        first.append(part)
    lines = ["  " + " · ".join(first)]
    if len(first) < len(parts):
        lines.append("  " + " · ".join(parts[len(first):]))
    return [line if len(line) <= room else line[:room - 1] + "…" for line in lines]


def agent_title(key: Any, language: str | None = None) -> str | None:
    """The name of the ACP agent a transcript entry's `who` names (Antigravity, Grok Build, ...), or, with a language,
    its /models item as that language says it (Antigravity chat, Antigravity sohbeti); None for any other."""
    agent = local_antigravity.AGENTS.get(str(key))
    if agent is None:
        return None
    return local_antigravity.item_name(agent, language) if language else agent.title


def acp_chosen(text: Any) -> tuple[str, str, str] | None:
    """A flow note of a model chosen in an ACP session (its agent's key, the model's name and id), else None."""
    found = local_antigravity.CHOSEN.match(text) if isinstance(text, str) else None
    return (found[1], found[2], found[3]) if found else None


def who_label(entry: Mapping[str, Any]) -> str:
    """Who a transcript message is from, as the chat shows it: an answer of a model chosen for the chat names it."""
    if entry.get("who") == "answer" and entry.get("by"):
        return f"chat ({printable(entry['by'])})"
    if entry.get("who") == "you" and entry.get("to") in local_antigravity.AGENTS:   # a message of an ACP session
        return f"you → {entry['to']}"
    if entry.get("who") in local_antigravity.AGENTS:          # the model selected when it was sent, else ACP's
        model = entry.get("selected") or entry.get("by")
        return f"{entry['who']} ({printable(model)})" if model else str(entry["who"])
    return WHO.get(str(entry.get("who")), "?")


class Chat:
    def __init__(self, directory: Path, api: ModuleType, args: argparse.Namespace, env: Mapping[str, str],
                 home: Path, stdin: TextIO, out: TextIO) -> None:
        self.dir, self.api, self.args, self.env, self.home = directory, api, args, dict(env), home
        self.stdin, self.out = stdin, out
        self.console = CONSOLE(stdin)
        self.key = api.project_key(directory)
        self.state_file = home / "chats" / f"{self.key}.json"
        self.transcript = home / "chats" / f"{self.key}.jsonl"
        found = read_json(self.state_file)
        self.state: dict[str, Any] = found if isinstance(found, dict) else {
            "schema": 1, "project": self.key, "path": str(directory), "task": None}
        self.proposal: str | None = None
        self.language = self.saved_language()
        # The Antigravity session while it is open (local_antigravity.run): its model is the chat's on the role line.
        self.antigravity: Any = None
        # Where the user types in a terminal (its input area), the role line stands above the prompt.
        self.live = self.console is not None or interactive(stdin)
        # Where the chat also writes to a terminal, a message's waiting line is drawn (local_wait).
        self.animate = self.live and (self.console is not None or interactive(out))
        # Whether each kept effort can still be given (effort_valid), until the chat's records change.
        self.effort_checks: dict[tuple[Any, ...], bool] = {}

    # --- the screen and the record -----------------------------------------------------------------------------------
    def say(self, *lines: str) -> None:
        for line in lines:
            print(line, file=self.out)
        self.out.flush()

    def read(self, prompt: str, menu: bool = False) -> str | None:
        """One line typed, None at the end of the input. At the chat's own prompt (`menu`), in a Windows console, "/"
        on an empty line lists the commands at once (local_console)."""
        if menu and self.console is not None:
            line = local_console.read_line(self.console, prompt, self.out, self.stdin.readline, self.menu,
                                           self.slash_menu())
        else:
            self.out.write(prompt)
            self.out.flush()
            line = self.stdin.readline()
        # A byte order mark is no part of what was typed: Windows PowerShell puts one before text it pipes in.
        return None if line == "" else line.rstrip("\r\n").lstrip("﻿")

    def with_roles(self, prompt: str) -> str:
        """A prompt with the role line above it where the user types in a terminal; piped input gets the prompt
        alone. Drawn again for every prompt, so that it always says the roles as they are now."""
        if not self.live:
            return prompt
        try:
            return "\n".join([*self.role_lines(), prompt])
        except (ProjectError, OSError, ValueError):
            return prompt

    def role_lines(self) -> list[str]:
        """The compact role line (the owner's request of 2026-11-21): the chat's model (the Antigravity session's
        while it is open), the writer's and the reviewer's (the active task's own choices, else the project's), each as
        provider:model, the role names in the user's language. From the chat's own records alone: nothing is started,
        no account is asked and no model is called to draw it, and it is never part of a message. One line when it fits
        the terminal, else two."""
        language = self.language
        if self.antigravity is not None:
            chosen = self.antigravity.selected()
            chat: Mapping[str, Any] = {"provider": self.antigravity.kind.key, "model": chosen[0] if chosen else None,
                                       "effort_label": self.antigravity.effort_label()}
        else:
            chat = self.chat_choice()
        roles = self.task_roles() or (self.project() or {}).get("roles") or self.pending_roles()
        parts = [f"{TEXT['role_' + name + '_item'][language]} {self.role_text(role)}"
                 for name, role in (("chat", chat), ("coder", roles.get("coder") or {}),
                                    ("reviewer", roles.get("reviewer") or {}))]
        return fit(parts, self.width())

    def role_text(self, role: Mapping[str, Any]) -> str:
        provider = role.get("provider")
        if not provider or provider == "None":
            return "—"
        model = role.get("model")
        shown = (f"{printable(provider)}:{printable(model)}" if model else
                 f"{printable(provider)} ({TEXT['default_short'][self.language]})")
        effort = role.get("effort_label") or effort_of(role)        # the ACP session's as its agent names it
        if not role.get("effort_label") and effort_of(role) and not self.effort_valid(role):
            return shown + f" ({TEXT['effort_again'][self.language]})"   # never shown as if it would be given
        return shown + (f" ({TEXT['effort_short'][self.language].format(level=printable(effort))})" if effort else "")

    def effort_valid(self, role: Mapping[str, Any]) -> bool:
        """Whether a role's kept effort can still be given to its model, as the package says (its local levels:
        nothing is started, no account asked, no model called); remembered until the chat's records change."""
        key = (str(role.get("profile") or "default"), str(role.get("provider")), role.get("model"), effort_of(role))
        if key not in self.effort_checks:
            levels, _, _ = self.levels_now(key[0], key[1], key[2])
            self.effort_checks[key] = levels is not None and key[3] in levels
        return self.effort_checks[key]

    def task_roles(self) -> Mapping[str, Any] | None:
        """The current task's own roles while it is active (its record's: `task select` changes them for that task
        alone; a Codex opinion of /review is kept apart, never there); None once it is over, or with no task."""
        task = self.state.get("task")
        if not task:
            return None
        try:
            record = read_json(Projects(self.home).runs(self.key) / str(task) / "task.json")
        except (ProjectError, OSError, ValueError):
            return None
        if not isinstance(record, dict) or record.get("status") in FINAL or not isinstance(record.get("roles"),
                                                                                           Mapping):
            return None
        return record["roles"]

    def width(self) -> int:
        size = getattr(self.console, "size", None)
        if callable(size):
            try:
                return int(size()[0])
            except (OSError, ValueError, TypeError, IndexError):
                pass
        return shutil.get_terminal_size((100, 30)).columns

    def note(self, who: str, text: str, **more: Any) -> None:
        """One message into the transcript, whole ("full": since 0.2.0rc3; before, only the first 4,000 characters
        were kept); `more` adds what else it needs (an answer's model: `by`)."""
        self.transcript.parent.mkdir(parents=True, exist_ok=True)
        entry = {"time": now(), "who": who, "text": text, "full": True,
                 **{key: value for key, value in more.items() if value is not None}}
        with self.transcript.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def save(self) -> None:
        self.state["updated"] = now()
        write_json(self.state_file, self.state)
        self.effort_checks.clear()

    def saved_language(self) -> str:
        try:
            found = read_json(self.home / SETTINGS)
        except ProjectError:
            found = None
        chosen = found.get("language") if isinstance(found, dict) else None
        return chosen if chosen in LANGUAGES else "en"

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
        head = f"#{number}  {str(entry.get('time'))[:16].replace('T', ' ')}  {who_label(entry)}:"
        text = entry.get("text")
        lines = [head, *printable(text).split("\n")] if isinstance(text, str) and text else [head]
        note = self.kept_note(entry)
        return [*lines, note] if note else lines

    def history(self, which: str | None = None) -> None:
        """`geçmiş` lists the messages by number; `geçmiş <number>` shows one whole. Read from the transcript only."""
        entries = self.entries()
        if not entries:
            self.say(TEXT["history_none"][self.language])
            return
        if which:
            if not which.isdigit() or not 1 <= int(which) <= len(entries):
                self.say(TEXT["history_no_such"][self.language].format(which=which, count=len(entries)))
                return
            self.say(*self.full(int(which), entries[int(which) - 1]))
            return
        first = max(1, len(entries) - LISTED + 1)
        if first > 1:
            self.say(TEXT["history_older"][self.language].format(n=first - 1))
        for number in range(first, len(entries) + 1):
            entry = entries[number - 1]
            text = entry.get("text") if isinstance(entry.get("text"), str) else ""
            lines = printable(text).split("\n")
            more = f" … ({len(lines) - 1} more lines)" if len(lines) > 1 else ""
            short = "" if self.kept_note(entry) is None else " (incomplete)"
            self.say(f"{number:>4}  {str(entry.get('time'))[11:16]}  {who_label(entry)}: "
                     f"{lines[0][:90]}{more}{short}")
        self.say(TEXT["history_foot"][self.language])

    def last_exchange(self) -> None:
        """On opening again: the last answer whole, after the question it answered."""
        entries = self.entries()
        answers = [n for n, entry in enumerate(entries) if entry.get("who") == "answer"]
        if not answers:
            return
        at = answers[-1]
        asked = next((n for n in range(at - 1, -1, -1) if entries[n].get("who") == "you"), None)
        language = self.language
        self.say(TEXT["last_time"][language].format(time=str(entries[at].get("time"))[:16].replace("T", " ")))
        if asked is not None:
            self.say(TEXT["last_you"][language].format(text=printable(entries[asked].get("text") or "")))
        self.say(f"  {who_label(entries[at])}:", *self.full(at + 1, entries[at])[1:], "")
        self.say(TEXT["kept_count"][language].format(n=len(entries)))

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

    def registry(self, profile: str) -> dict[str, Mapping[str, Any]]:
        """The package's registry as its providers() gives it: the only list of tools here."""
        return {str(row.get("provider")): row for row in self.accounts(profile).providers()}

    def shell_tools(self, profile: str) -> set[str]:
        """The offered tools whose turns run, or may run, shell commands they choose (the door's own rule): a question
        to one needs the user's word each time."""
        named = set(self.api.CONTRACT.get("providers_running_shell_commands") or ())
        return {name for name, row in self.registry(profile).items()
                if row.get("offered") is True and (row.get("runs_shell_commands") is not False or name in named)}

    def task_tools(self) -> set[str]:
        """The tools that can write or review in the task flow (CONTRACT["model_only_turns"])."""
        return {str(name) for name in (self.api.CONTRACT.get("model_only_turns") or {}).get("providers") or ()}

    def project(self) -> dict[str, Any] | None:
        return Projects(self.home).load(self.key)

    def writer(self) -> dict[str, Any]:
        return ((self.project() or {}).get("roles") or {}).get("coder") or {}

    def pending_roles(self) -> dict[str, Any]:
        """The writer and reviewer chosen in /models while the folder was no project yet: kept for the first task,
        which makes the project with them (they answer no question before that)."""
        found = self.state.get("pending_roles")
        return {name: role for name, role in found.items() if isinstance(role, Mapping)} if isinstance(
            found, Mapping) else {}

    def chat_choice(self) -> dict[str, Any]:
        """Who answers the chat's questions: the model chosen for the chat in this project (`/models`), with the
        effort chosen for it there, else the writer's choice, with the tool's own effort (a writer's effort is the
        writer's, for the task flow)."""
        chosen = self.state.get("chat")
        if isinstance(chosen, Mapping) and chosen.get("provider"):
            return {"profile": str(chosen.get("profile") or "default"), "provider": str(chosen["provider"]),
                    "model": chosen.get("model"), "own": True, "effort": effort_of(chosen)}
        writer = self.writer()
        return {"profile": str(writer.get("profile") or "default"), "provider": str(writer.get("provider")),
                "model": writer.get("model"), "own": False, "effort": None}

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
        language = self.language
        line: str | None = None
        if kind == "created":
            if record.get("task"):             # this chat's task from its first moment, even if the run is cut
                self.state["task"] = record["task"]
                self.save()
            line = TEXT["p_created"][language].format(task=record.get("task"))
        elif kind == "model step" and entry.get("step") == "started":
            line = self.step_line(entry, language)
        elif kind == "tests started":
            line = TEXT["p_tests"][language]
        elif kind == "tests":
            code = entry.get("exit_code")
            line = TEXT["p_passed"][language] if entry.get("passed") else (
                TEXT["p_failed"][language] + (TEXT["p_exit"][language].format(code=code) if code is not None else ""))
        elif kind == "review":
            verdict = str(entry.get("verdict"))
            line = TEXT["p_approved"][language] if verdict == "approve" else TEXT["p_verdict"][language].format(
                verdict=TEXT["p_changes"][language] if verdict == "changes_requested" else verdict.replace("_", " "))
        elif kind == "fix round":
            line = TEXT["p_fix"][language].format(n=entry.get("round"),
                                                  why="; ".join(str(b) for b in entry.get("because") or []))
        elif kind == "leftover containers" and entry.get("removed"):
            line = TEXT["p_containers"][language].format(names=", ".join(str(n) for n in entry["removed"]))
        elif kind == "handover":
            named = TEXT.get(f"role_{entry.get('role')}")
            line = TEXT["p_handover"][language].format(role=named[language] if named else entry.get("role"))
        if line:
            self.say(f"  · {printable(line)}")

    @staticmethod
    def step_line(entry: Mapping[str, Any], language: str = "en") -> str:
        who = choice_text(entry)
        role = entry.get("role")
        if role == "reviewer":
            return TEXT["s_reviewing"][language].format(who=who)
        if role == "helper":
            return TEXT["s_repair"][language]
        found = STEP.match(str(entry.get("request_id") or ""))
        fixing = bool(found) and found[1].startswith("fix")
        turn = int(found[2]) if found else 1
        if turn <= 1:
            return TEXT["s_fixing" if fixing else "s_writing"][language].format(who=who)
        return TEXT["s_fixing_n" if fixing else "s_writing_n"][language].format(n=turn)

    def outcome(self, out: str, err: str, cut: bool = True) -> str | None:
        """Where the task stands after a command, in a line or two, and in full what needs the user: the approval it
        waits for, the reason it paused, a call cut short with the command that settles it (unless `cut` is False:
        shown already), a refusal or an error. The status, or None when the command showed no task."""
        self.problems(err)
        found = SHOWN.findall(out)
        if not found:
            return None
        task, status, kind, message = found[-1]
        message = message or status
        language = self.language
        if status == "completed":
            self.say(TEXT["o_completed"][language])
        elif status == "waiting":
            pause = PAUSE.search(out)
            self.say(TEXT["o_waiting"][language].format(what=pause[2] if pause else message),
                     TEXT["o_waiting_how"][language])
        elif status == "paused":
            meaning = MEANINGS.get(kind)                   # the provider's words above, what they mean here under them
            self.say(TEXT["o_paused"][language].format(why=message), *([TEXT[meaning][language]] if meaning else []),
                     TEXT["o_paused_how"][language])
        elif status == "not_completed":
            self.say(TEXT["o_not_completed"][language].format(why=message))
        else:
            self.say(TEXT["o_stopped"][language].format(status=status))
        for explanation, settle in CUT.findall(out) if cut else []:
            self.say(f"! {explanation}", f"    {settle}")
        self.note("flow", f"task {task}: {status}" + (f" ({message})" if message != status else ""))
        return status

    # --- a session -----------------------------------------------------------------------------------------------------
    def run(self) -> int:
        """The folder's chat, new or resumed (the owner's word of 2026-11-24: any folder opens one, git or not, with
        no project; the writer, the reviewer and git are asked for by the first task). Opening shows where things
        stand and sends, moves on or approves nothing."""
        kept = self.entries()                       # read before anything of this session is written
        self.welcome(self.project() or {}, kept)
        before = local_tasks.PROGRESS
        local_tasks.PROGRESS = self.progress
        try:
            while True:
                try:
                    line = self.read(self.with_roles("you> "), menu=True)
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
                    self.say(TEXT["c_stopped"][self.language])
        finally:
            local_tasks.PROGRESS = before
            self.save()
        self.say(TEXT["c_bye"][self.language])
        return local_tasks.OK

    def git_problem(self) -> str | None:
        """Why no task can start in this folder (git's own answers; nothing of the project runs): not a repository,
        not its top folder (a task clones the whole repository), or no commit yet; None when one can."""
        language = self.language
        done = subprocess.run(["git", "-C", str(self.dir), "rev-parse", "--show-toplevel"], capture_output=True,
                              text=True, encoding="utf-8", errors="replace", check=False)
        top = done.stdout.strip()
        if done.returncode != 0 or not top:
            return TEXT["task_no_git"][language].format(path=self.dir)
        if os.path.normcase(str(Path(top).resolve())) != os.path.normcase(str(self.dir.resolve())):
            return TEXT["task_not_top"][language].format(top=Path(top).resolve())
        if git_head(self.dir) is None:
            return TEXT["task_no_commit"][language].format(path=self.dir)
        return None

    def set_up_for_task(self) -> bool:
        """The first task in a folder that is no project yet: git first (a repository's top folder, with a commit),
        then the writer and the reviewer: the ones chosen in /models while there was no project, else asked here."""
        problem = self.git_problem()
        if problem:
            self.say(f"! {problem}")
            self.note("flow", f"no task started: {problem}")
            return False
        kept = self.state.get("pending_roles") if isinstance(self.state.get("pending_roles"), Mapping) else {}
        if all(isinstance(kept.get(name), Mapping) for name in ("coder", "reviewer")):
            return self.set_up_with(kept)
        return self.setup()

    def set_up_with(self, kept: Mapping[str, Any]) -> bool:
        """The project made from the writer and reviewer chosen in /models (with their efforts), by the task flow's
        own `project init` and `set-role` (their checks run again)."""
        coder, reviewer = kept["coder"], kept["reviewer"]
        code, _, err = self.tasks("project", "init", "--dir", str(self.dir), "--coder", choice_text(coder),
                                  "--coder-profile", str(coder.get("profile") or "default"), "--reviewer",
                                  choice_text(reviewer), "--reviewer-profile",
                                  str(reviewer.get("profile") or "default"))
        for role, pick in (("coder", coder), ("reviewer", reviewer)):
            if code == local_tasks.OK and effort_of(pick):
                code, _, err = self.tasks("project", "set-role", "--dir", str(self.dir), "--role", role, "--use",
                                          choice_text(pick), "--profile", str(pick.get("profile") or "default"),
                                          "--effort", str(effort_of(pick)), "--why", CHOSEN_WHY)
        if code != local_tasks.OK:
            self.problems(err)
            self.say(TEXT["nothing_changed"][self.language])
            return False
        self.state.pop("pending_roles", None)
        self.save()
        self.note("flow", f"project set up: writer {choice_text(coder)}, reviewer {choice_text(reviewer)} (chosen in "
                          f"/models)")
        return True

    def setup(self) -> bool:
        language = self.language
        self.say(TEXT["setup_ask"][language].format(dir=self.dir))
        for _ in range(3):
            answers = []
            for prompt in ("setup_writer", "setup_writer_profile", "setup_reviewer", "setup_reviewer_profile"):
                answer = self.read(TEXT[prompt][language])
                if answer is None:
                    return False
                answers.append(answer.strip())
            coder, coder_profile, reviewer, reviewer_profile = answers
            code, _, err = self.tasks("project", "init", "--dir", str(self.dir), "--coder", coder,
                                      "--coder-profile", coder_profile or "default", "--reviewer", reviewer,
                                      "--reviewer-profile", reviewer_profile or "default")
            if code == local_tasks.OK:
                self.state.pop("pending_roles", None)
                self.save()
                self.note("flow", f"project set up: writer {coder}, reviewer {reviewer}")
                return True
            self.problems(err)
            self.say(TEXT["setup_again"][language])
        self.say(TEXT["setup_none"][language])
        return False

    def welcome(self, project: Mapping[str, Any], kept: Sequence[Mapping[str, Any]] = ()) -> None:
        """The folder, whether its chat is new or resumed, the roles, the provider session a resumed chat goes on
        with (or that only the local history was restored), the last exchange and the current task's state."""
        language = self.language
        roles = project.get("roles") or {}
        self.say(f"agent-platform chat · {self.dir.name or self.dir}", TEXT["folder"][language].format(path=self.dir))
        if kept:
            count = f"{len(kept)} message" + ("" if len(kept) == 1 else "s")
            self.say(TEXT["chat_resumed"][language].format(count=count, n=len(kept),
                                                           time=local_time(kept[-1].get("time"))))
        else:
            self.say(TEXT["chat_new"][language])
        pending = self.state.get("pending_roles") if isinstance(self.state.get("pending_roles"), Mapping) else {}
        for name in ("coder", "reviewer"):
            role = roles.get(name) or {}
            if role:
                profile = str(role.get("profile") or "default")
                self.say(TEXT["w_role"][language].format(
                    role=TEXT[f"role_{name}"][language], choice=printable(choice_text(role)) + effort_suffix(role),
                    profile=printable(profile), account=self.known_account(profile, str(role.get("provider")))))
            elif isinstance(pending.get(name), Mapping):
                self.say(TEXT["role_kept"][language].format(
                    role=TEXT[f"role_{name}_item"][language],
                    choice=printable(choice_text(pending[name])) + effort_suffix(pending[name])))
        if not roles and not pending:
            self.say(TEXT["roles_later"][language])
        chat = self.chat_choice()
        if chat["own"]:
            self.say(TEXT["w_chat"][language].format(
                choice=printable(choice_text(chat)) + effort_suffix(chat), profile=printable(chat["profile"]),
                account=self.known_account(chat["profile"], chat["provider"])))
        elif has_model(chat):
            self.say(TEXT["w_chat_writer"][language])
        else:
            self.say(TEXT["chat_none"][language])
        if kept and has_model(chat):
            self.say(self.session_line(chat))
        self.say(TEXT["modes"][language])
        self.last_exchange()
        status = self.task_status()
        if status is not None:
            self.say(TEXT["w_task"][language].format(task=self.state["task"], status=status))
            if status not in FINAL:
                _, out, err = self.tasks("task", "status", "--dir", str(self.dir), "--task", self.state["task"])
                self.outcome(out, err)

    def session_line(self, chat: Mapping[str, Any]) -> str:
        """What a resumed chat goes on with at the provider: the same session where the tool continues one and the
        package keeps one for this folder (local-ai-accounts 0.4.8's sessions(), from its own records: nothing is
        started, no account asked, no model called), else that only the local history was restored. Whether that
        account is still signed in is the package's check before the next call."""
        language = self.language
        provider, profile = str(chat["provider"]), str(chat["profile"])
        title = self.title_of(provider)
        view = getattr(self.accounts(profile), "sessions", None)
        if not callable(view):
            return TEXT["session_unknown"][language]
        try:
            found = [entry for entry in view(self.dir, CHAT) if entry.get("provider") == provider]
            row = self.registry(profile).get(provider) or {}
        except Exception:  # noqa: BLE001 - a view: unreadable records leave it unknown
            return TEXT["session_unknown"][language]
        if ((row.get("support") or {}).get("continuation") or {}).get("supported") is not True:
            return TEXT["session_unsupported"][language].format(title=title)
        if not found:
            return TEXT["session_local"][language].format(title=title)
        thread = str(found[0].get("thread") or "")
        return TEXT["session_same"][language].format(
            title=title, thread=printable(thread[:8]) + ("…" if len(thread) > 8 else ""),
            account=printable(found[0].get("account") or "?"), time=local_time(found[0].get("updated")))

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
                self.say(TEXT["proposal_dropped"][self.language])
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
            if command.run is None:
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
            if command.takes in ("models", "connect", "language", "details") and parts and parts[0] in command.names:
                argument = text.strip().split(None, 1)[1] if len(parts) > 1 else ""
                if Chat.takes(command, argument):
                    return command, argument
        return None

    def slash(self, body: str) -> bool:
        """`/` alone: the list. `/word [what it takes]`: that command (a terminal's shows how to run it). Anything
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
        if command is not None and self.takes(command, argument):
            return getattr(self, str(command.run))(fold(argument) if command.takes in ("number", "refresh") else
                                                   argument) is not False
        known = ", ".join(f"/{name}" for name in ("status", "continue", "usage", "history", "accounts", "models",
                                                  "help"))
        self.say(TEXT["unknown_command"][self.language].format(body=printable(body.strip()), known=known))
        return True

    @staticmethod
    def takes(command: Command, argument: str) -> bool:
        if command.takes == "":
            return not argument
        if command.takes == "number":
            return not argument or argument.isdigit()
        if command.takes == "refresh":
            return not argument or fold(argument) in REFRESH
        if command.takes == "models":
            return parse_models(argument) is not None
        if command.takes == "connect":
            return parse_connect(argument) is not None
        if command.takes == "details":
            return not argument or fold(argument) == "details"
        if command.takes == "language":
            return len(argument.split()) <= 1
        return True                                            # text (may be empty: the command says what it needs)

    # --- the list, the language ---------------------------------------------------------------------------------------
    def menu(self, _: str = "") -> None:
        """Every command of COMMANDS in one list, A to Z by its English name: how it is typed and what it does, in the
        user's language; the terminal's are marked, and a model's (each typed alone shows its command line)."""
        language = self.language
        self.say(TEXT["list_head"][language])
        for command in sorted(COMMANDS, key=lambda found: found.name):
            mark = (f" {TEXT['terminal_mark'][language]}" if command.terminal else
                    f" {TEXT['model_mark'][language]}" if command.model else "")
            self.say(f"  {command.shown:<{SHOWN_WIDTH}}  {command.about[language]}{mark}")
        self.say(TEXT["list_foot"][language], TEXT["languages"][language])

    def slash_menu(self) -> local_console.Slash:
        return command_menu(self.language, color=not self.env.get("NO_COLOR"))

    def entry(self, command: Command) -> None:
        """A terminal's command: what it does, and its command line here (this Python, this release, this project)."""
        self.say(f"  {command.shown}  {command.about[self.language]}")
        for template in command.terminal:
            self.say(TEXT["in_terminal"][self.language].format(line=self.command_line(template)))

    def command_line(self, template: Sequence[str]) -> str:
        program, *args = template
        task = self.state.get("task") or "<task>"
        values = {"dir": str(self.dir), "profile": str(self.writer().get("profile") or "default"), "task": task}
        head = {"tasks": [f'& "{sys.executable}"', f'"{TASKS_SCRIPT}"'],
                "package": [f'& "{sys.executable}"', "-m", "local_ai_accounts"],
                "ap": [f'& "{sys.executable}"', f'"{AP_SCRIPT}"']}[program]
        shown = [arg.format(**values) for arg in args]
        return " ".join([*head, *(f'"{arg}"' if not arg or " " in arg or arg in FREE_TEXT else arg for arg in shown)])

    def set_language(self, argument: str = "") -> None:
        """`/language en|tr|ru`: the language of the list's descriptions and of the accounts and models, kept in
        agent-platform's local data folder for every project; with nothing, which one it is."""
        chosen = fold(argument.strip())
        if not chosen:
            self.say(TEXT["language_now"][self.language])
            return
        if chosen not in LANGUAGES:
            self.say(TEXT["language_unknown"][self.language].format(value=printable(argument.strip())))
            return
        self.language = chosen
        try:
            found = read_json(self.home / SETTINGS)
        except ProjectError:
            found = None
        write_json(self.home / SETTINGS, {**(found if isinstance(found, dict) else {}), "language": chosen,
                                          "updated": now()})
        self.say(TEXT["language_set"][chosen])

    # --- the accounts -------------------------------------------------------------------------------------------------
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
        return "account not known yet (/accounts refresh checks)"

    def profiles(self) -> list[str]:
        """The profiles shown: the chat's, the writer's and the reviewer's, then the others on this computer."""
        roles = (self.project() or {}).get("roles") or {}
        found = [self.chat_choice()["profile"], *(str((roles.get(name) or {}).get("profile") or "default")
                                                  for name in ("coder", "reviewer"))]
        try:
            found += [str(name) for name in PROFILES_FOUND(self)]
        except Exception:  # noqa: BLE001 - a view: profiles that cannot be listed are left out
            pass
        return list(dict.fromkeys(name for name in found if NAME.match(name)))

    def roles_by_pair(self) -> dict[tuple[str, str], list[str]]:
        """Where this project's roles go, by profile and tool: the writer, the reviewer, their alternatives, the
        chat."""
        found: dict[tuple[str, str], list[str]] = {}
        roles = (self.project() or {}).get("roles") or self.pending_roles()
        for name in ("coder", "reviewer"):
            role = roles.get(name) or {}
            profile = str(role.get("profile") or "default")
            if role.get("provider"):
                found.setdefault((profile, str(role["provider"])), []).append(name)
            for alternative in role.get("alternatives") or []:
                if isinstance(alternative, Mapping) and alternative.get("provider"):
                    found.setdefault((profile, str(alternative["provider"])), []).append(f"{name}-alt")
        chat = self.chat_choice()
        found.setdefault((chat["profile"], chat["provider"]), []).append("chat")
        return found

    def accounts_view(self, argument: str = "") -> None:
        """`/accounts`: by tool, each profile shown with its account as last known, masked, and the plan as the tool
        reported it (nothing is started); `/accounts refresh`: each checked now, several at a time, with the package's
        own status query (the tool's own status command: no model call, no usage record), and a change of account
        said, with the choices made for the earlier one. A signed-in profile has a line of its own; the others are
        grouped by what was found (not signed in, a status query that failed, ...), so that the same result is
        written once, and a tool not found on this computer is said once. A tool the package does not offer is never
        started; no credential file's contents are read here."""
        refresh = fold(argument) in REFRESH
        language = self.language
        self.say(TEXT["acc_head_now" if refresh else "acc_head_known"][language])
        profiles = self.profiles()
        registry = self.registry(profiles[0])
        offered = {name: row for name, row in registry.items() if row.get("offered") is True}
        usable = [name for name, row in offered.items() if not row.get("blocked") and row.get("installed") is not False]
        checked = self.check_many([(profile, name) for name in usable for profile in profiles]) if refresh else {}
        roles = self.roles_by_pair()
        task_tools = self.task_tools()
        for name, row in offered.items():
            self.say(f"  {printable(row.get('title') or name)} ({printable(name)})" +
                     ("" if name in task_tools else f" · {TEXT['chat_only'][language]}"))
            if row.get("blocked") or row.get("installed") is False:
                self.say(f"    {self.tool_state(name, row)}")
                continue
            alone: list[str] = []
            groups: dict[str, list[str]] = {}
            notes: list[str] = []
            for profile in profiles:
                labels = roles.get((profile, name)) or []
                where = f" ({', '.join(TEXT['role_' + label][language] for label in labels)})" if labels else ""
                if refresh:
                    before, entry = checked[(profile, name)]
                    when_text = TEXT["checked_now"][language].format(time=str(entry["time"])[11:16])
                    notes += self.change_notes(before, entry, profile, name)
                else:
                    entry = (self.state.get("accounts") or {}).get(f"{profile}|{name}")
                    when_text = (TEXT["last_checked"][language].format(time=str(entry.get("time"))[:16].replace(
                        "T", " ")) if isinstance(entry, Mapping) else "")
                if not isinstance(entry, Mapping):
                    known = self.known_text(profile, name, language)
                    if known == TEXT["nothing_known"][language]:
                        groups.setdefault(TEXT["not_checked"][language], []).append(printable(profile) + where)
                    else:
                        alone.append(f"    {printable(profile)}{where}: {known}")
                    continue
                if entry.get("kind") in USABLE_STATES or (entry.get("kind") is None and str(
                        entry.get("state")).startswith(USABLE_STATES)):
                    alone.append(f"    {printable(profile)}{where}: {self.state_words(entry, language)} · {when_text}")
                else:
                    key = self.state_words(entry, language) + (f" · {when_text}" if refresh else
                                                               f" · {TEXT['last_known'][language]}")
                    groups.setdefault(key, []).append(printable(profile) + where)
            self.say(*alone, *(f"    {text}: {', '.join(names)}" for text, names in groups.items()), *notes)
        hidden = [name for name, row in registry.items() if row.get("offered") is not True]
        if hidden:
            self.say(f"  {TEXT['not_offered'][language].format(names=', '.join(printable(n) for n in hidden))}")

    def tool_state(self, name: str, row: Mapping[str, Any]) -> str:
        """A tool that is blocked, or not found on this computer, said once for every profile."""
        language = self.language
        if row.get("blocked"):
            return TEXT["blocked"][language].format(why=printable(row["blocked"]))
        return TEXT["not_found"][language].format(why=TEXT["not_on_path"][language].format(tool=printable(name)))

    def check_many(self, pairs: Sequence[tuple[str, str]]) -> dict[tuple[str, str], tuple[Any, dict[str, Any]]]:
        """Each (profile, tool) checked now with the package's status query, several at a time (the tools' own status
        commands: no model call); each result kept as last known, with the one it replaced."""
        pairs = list(dict.fromkeys(pairs))
        if not pairs:
            return {}
        if len(pairs) > 1:
            self.say(TEXT["checking"][self.language].format(count=len(pairs)))
        with ThreadPoolExecutor(max_workers=min(8, len(pairs))) as pool:
            answers = list(pool.map(lambda pair: STATUS_QUERY(self, *pair), pairs))
        found = {pair: self.remember(*pair, account_info(*answer), save=False) for pair, answer in zip(pairs, answers)}
        self.save()
        return found

    def state_words(self, entry: Mapping[str, Any], language: str) -> str:
        """A kept check in the user's language: its state, the masked account and the plan as reported (a plan the
        tool did not report is said to be so, never guessed). A check kept by an earlier version (its line only) is
        shown as it was."""
        kind = entry.get("kind")
        if kind is None:
            return printable(entry.get("state"))
        who = self.who(entry, language)
        if kind == "connected":
            text = TEXT["connected"][language].format(who=who)
        elif kind == "not verified":
            text = TEXT["not_verified"][language].format(who=who, paid=printable(entry.get("paid") or "not checked"))
        elif kind == "not signed in":
            return TEXT["not_signed_in"][language]
        else:
            name = {"not found": "not_found", "not started": "not_started", "query failed": "query_failed",
                    "blocked": "blocked"}.get(str(kind), "query_failed")
            return TEXT[name][language].format(why=printable(entry.get("why")))
        if entry.get("mode") != "free":
            text += " · " + (TEXT["plan"][language].format(plan=printable(entry["plan"])) if entry.get("plan") else
                             TEXT["no_plan"][language])
        return text

    @staticmethod
    def who(entry: Mapping[str, Any], language: str) -> str:
        if entry.get("account"):
            return printable(entry["account"])
        if entry.get("mode") == "free":
            return TEXT["free_who"][language]
        if entry.get("key"):
            return TEXT["sign_in"][language].format(key=printable(entry["key"]))
        return TEXT["no_email"][language]

    def known_text(self, profile: str, provider: str, language: str) -> str:
        """A tool's account in a profile as last known, without starting anything: the last check here, else the
        user's statement in the package's records."""
        check = (self.state.get("accounts") or {}).get(f"{profile}|{provider}")
        if isinstance(check, Mapping):
            when_text = str(check.get("time"))[:16].replace("T", " ")
            return f"{self.state_words(check, language)} · {TEXT['last_checked'][language].format(time=when_text)}"
        stated = [r for r in self.accounts(profile).paid_setting_records() if r.get("provider") == provider]
        if stated:
            last = max(stated, key=lambda r: str(r.get("time")))
            return TEXT["last_statement"][language].format(
                who=printable(last.get("account") or "an account"), date=str(last.get("time"))[:10],
                stale="" if last.get("current") else TEXT["stale"][language])
        return TEXT["nothing_known"][language]

    def remember(self, profile: str, provider: str, info: Mapping[str, Any],
                 save: bool = True) -> tuple[Any, dict[str, Any]]:
        """A check kept in the chat's state, shown afterwards as last known; the check it replaced, and the new."""
        accounts = self.state.setdefault("accounts", {})
        before = accounts.get(f"{profile}|{provider}")
        entry = {"time": now(), "state": info.get("text"), "kind": info.get("state"), "account": info.get("email"),
                 "plan": info.get("plan"), "mode": info.get("mode"), "key": info.get("key"), "paid": info.get("paid"),
                 "why": info.get("why")}
        accounts[f"{profile}|{provider}"] = entry
        if save:
            self.save()
        return before, entry

    def account_change(self, before: Any, entry: Mapping[str, Any]) -> str | None:
        """A line when a check finds another account than the last one known (or the same account on another plan);
        a sign-in or a sign-out shows in the state itself."""
        if not isinstance(before, Mapping):
            return None
        language = self.language
        if before.get("kind") is None:                         # kept by an earlier version: its address only
            old = before.get("account")
            if old and entry.get("account") and old != entry.get("account"):
                return TEXT["changed"][language].format(old=printable(old), new=printable(entry["account"]))
            return None
        old, new = fingerprint(before), fingerprint(entry)
        known = (old["account"] or old["key"]) and (new["account"] or new["key"])
        if known and (old["mode"], old["account"], old["key"]) != (new["mode"], new["account"], new["key"]):
            return TEXT["changed"][language].format(old=self.who(before, language), new=self.who(entry, language))
        if known and old["plan"] and new["plan"] and old["plan"] != new["plan"]:
            return TEXT["plan_changed"][language].format(old=printable(old["plan"]), new=printable(new["plan"]))
        return None

    def change_notes(self, before: Any, entry: Mapping[str, Any], profile: str, provider: str) -> list[str]:
        """After a check: the change of account, and each model chosen here for another account (`/models` checks
        it again for this one)."""
        language = self.language
        change = self.account_change(before, entry)
        notes = [f"{change} ({printable(provider)} · {printable(profile)})"] if change else []
        for role, pick in self.picks_on(profile, provider):
            made = pick.get("account")
            if isinstance(made, Mapping) and made != fingerprint(entry):
                notes.append(TEXT["recheck"][language].format(
                    role=TEXT["role_" + role][language], model=printable(pick.get("model")),
                    old=self.who(made, language), tool=printable(provider), profile=printable(profile)))
        return notes

    def picks_on(self, profile: str, provider: str) -> list[tuple[str, dict[str, Any]]]:
        """The models chosen here (`/models`) on this tool and profile, by role, while each is still the choice: the
        chat's, and the writer's and reviewer's while the project's record still names them."""
        found: list[tuple[str, dict[str, Any]]] = []
        chat = self.state.get("chat")
        if isinstance(chat, dict) and (chat.get("profile"), chat.get("provider")) == (profile, provider):
            found.append(("chat", chat))
        roles = (self.project() or {}).get("roles") or {}
        for name, pick in (self.state.get("picked") or {}).items():
            role = roles.get(name) or {}
            if isinstance(pick, dict) and (pick.get("profile"), pick.get("provider")) == (profile, provider) and (
                    role.get("profile"), role.get("provider"), role.get("model")) == (
                    pick.get("profile"), pick.get("provider"), pick.get("model")):
                found.append((name, pick))
        return found

    # --- the models ---------------------------------------------------------------------------------------------------
    def choose_item(self, title: str, items: Sequence[Item], start: int = 0,
                    words: Sequence[Sequence[str]] = ()) -> int | None:
        """One choice from a menu: with the keys in a Windows console (↑↓, Enter, Esc), else a numbered list answered
        with a line (a number, or one of an item's `words`; nothing goes back). None: back, nothing chosen."""
        language = self.language
        if self.console is not None:
            return local_console.pick(self.console, self.out, title, items, TEXT["menu_hint"][language], start)
        self.say(title)
        for number, item in enumerate(items, 1):
            text = item.text if item.enabled else f"({item.text})"
            self.say(f"  {number:>3}  {'✓' if item.chosen else ' '} {text}" + (f"  — {item.note}" if item.note else ""))
        self.say(f"  {TEXT['line_hint'][language]}")
        answer = (self.read(TEXT["number"][language]) or "").strip()
        if not answer:
            return None
        index = int(answer) - 1 if answer.isdigit() else next(
            (n for n, names in enumerate(words) if fold(answer) in names), -1)
        if not 0 <= index < len(items):
            self.say(TEXT["no_number"][language].format(value=printable(answer)))
            return None
        if not items[index].enabled and not items[index].opens:     # a passive line that opens: its help
            self.say(TEXT["cannot_choose"][language].format(item=printable(items[index].text),
                                                            why=printable(items[index].note)))
            return None
        return index

    def models_view(self, argument: str = "") -> None:
        """`/models`: "All models" first, then each tool the package offers, once, then each ACP agent, and last "Sign
        in to a provider…" (the shared sign-in, as /connect); `/models <tool>[@profile]` opens that tool's screen at
        once. A tool's screen: its signed-in profiles (none to choose when there is one), then
        that account's models; "All models": every model of every signed-in account, with its tool, the account asked
        when the model is in more than one. Each model with its cost for that account and whether the account's
        access to it is verified, then the role it is chosen for (chat, writer, reviewer; a role it cannot take says
        why), and the result in one line. Accounts are checked with the tools' own status commands and lists read
        with their own list commands, several at a time: no model is called."""
        language = self.language
        parsed = parse_models(argument)
        if parsed is None:
            self.say(TEXT["models_usage"][language])
            return
        tool, profile, refresh = parsed
        lookup = Lookup(self, refresh)
        if tool is not None:
            if not self.tool_screen(lookup, tool, profile):
                self.say(TEXT["nothing_changed"][language])
            return
        start = 0
        while True:
            # Looked for again each time the menu is shown (a Re-check may have found a program meanwhile); a tool or
            # agent with no program is a passive line whose Enter opens its setup help (local_setup).
            tools = [(name, row) for name, row in self.registry(self.chat_choice()["profile"]).items()
                     if row.get("offered") is True]
            used = {provider for _, provider in self.roles_by_pair()}
            # Last: each ACP agent, a session of an official CLI the user drives directly (local_antigravity), never
            # one of the task flow's roles, with the command its detection found (the one its session starts).
            agents = local_antigravity.menu_items(self)
            # Last: the shared sign-in (local_sign_in; the owner's request of 2026-11-27), as /connect.
            items = [Item(TEXT["all_models"][language]),
                     *(Item(printable(row.get("title") or name), chosen=name in used) if row.get("installed")
                       is not False else Item(printable(row.get("title") or name), enabled=False, opens=True,
                                              note=local_setup.TEXT["passive"][language]) for name, row in tools),
                     *(item for _, item, _ in agents),
                     Item(TEXT["sign_in_item"][language], note=TEXT["sign_in_item_note"][language])]
            index = self.choose_item(self.models_title(), items, start)
            if index is None:
                self.say(TEXT["nothing_changed"][language])
                return
            start = index
            if index == len(items) - 1:
                if self.sign_in_menu():
                    return
                continue
            if index >= len(items) - 1 - len(agents):
                key, _, command = agents[index - (len(items) - 1 - len(agents))]
                if local_antigravity.run(self, key, command):
                    return
                continue
            if self.all_models(lookup) if index == 0 else self.tool_screen(lookup, tools[index - 1][0], None):
                return

    def connect(self, argument: str = "") -> None:
        """`/connect [tool][@profile]`: the shared sign-in (local_sign_in; the owner's request of 2026-11-27), the same
        operation as /models' last item: with no tool, the providers to choose from; then that provider's official
        sign-in (a package tool's for the profile named, else the chat's; an ACP agent's with its own account), checked
        again, and its models at once. Nothing here calls a model."""
        language = self.language
        parsed = parse_connect(argument)
        if parsed is None:
            self.say(TEXT["connect_usage"][language])
            return
        tool, profile = parsed
        if not (self.sign_in_menu() if tool is None else self.sign_in_to(tool, profile)):
            self.say(TEXT["nothing_changed"][language])

    def sign_in_menu(self) -> bool:
        """"Sign in: which provider?": every provider /models shows (the package's tools it offers, then the ACP
        agents), each with what is known of it (nothing is started to show them); the one chosen is signed in
        (sign_in_to). True once that ended in a model chosen or a session held; False on Back."""
        language = self.language
        profile = self.chat_choice()["profile"]
        rows = [(name, row) for name, row in self.registry(profile).items() if row.get("offered") is True]
        agents = local_antigravity.menu_items(self)
        keys = [name for name, _ in rows] + [key for key, _, _ in agents]
        items = [Item(printable(row.get("title") or name), note=self.sign_in_note(profile, name, row))
                 for name, row in rows] + [Item(item.text, note=item.note) for _, item, _ in agents]
        start = 0
        while True:
            index = self.choose_item(TEXT["sign_in_which"][language], items, start)
            if index is None:
                return False
            start = index
            if self.sign_in_to(keys[index], None):
                return True

    def sign_in_note(self, profile: str, name: str, row: Mapping[str, Any]) -> str:
        """A package tool in the provider list of Sign in: not installed, blocked, or its account as last known."""
        language = self.language
        if row.get("blocked") or row.get("installed") is False:
            return (self.tool_state(name, row) if row.get("blocked") else local_setup.TEXT["passive"][language])
        entry = (self.state.get("accounts") or {}).get(f"{profile}|{name}")
        return self.state_words(entry, language) if isinstance(entry, Mapping) else TEXT["not_checked"][language]

    def sign_in_to(self, key: str, profile: str | None) -> bool:
        """Sign in to one provider: an ACP agent's own sign-in, then its session, its models first
        (local_antigravity.run); a package tool's through local-ai-accounts' connect for `profile` (else the chat's),
        then that profile's models (tool_screen). An unknown name, or a profile named for an ACP agent (it signs in
        with its own account), is said, and nothing is started."""
        language = self.language
        if key in local_antigravity.AGENTS:
            agent = local_antigravity.AGENTS[key]
            if profile is not None:
                self.say(TEXT["connect_agent_profile"][language].format(title=agent.title, key=key))
                return False
            return local_antigravity.run(self, key, local_antigravity.COMMANDS[key](self.env, self.dir), sign_in=True)
        registry = self.registry(profile or self.chat_choice()["profile"])
        if key not in registry:
            names = [name for name, row in registry.items() if row.get("offered") is True] + \
                list(local_antigravity.AGENTS)
            self.say(TEXT["provider_unknown"][language].format(name=printable(key),
                                                               names=", ".join(printable(n) for n in names)))
            return False
        return self.tool_screen(Lookup(self, False), key, profile, sign_in=True)

    def models_title(self) -> str:
        """The menu's title, with the models chosen now."""
        return f"{TEXT['models_title'][self.language]} — {self.roles_summary()}"

    def roles_summary(self) -> str:
        """The models chosen now, for the chat, the writer and the reviewer, on one line (the writer and reviewer
        chosen before the folder's first task too); a role with none says what to do (the owner's word of
        2026-11-26: "Choose a chat model → /models", never "None / its default model")."""
        language = self.language
        roles = (self.project() or {}).get("roles") or self.pending_roles()
        chosen = [("chat", self.chat_choice()), *((name, roles.get(name) or {}) for name in ("coder", "reviewer"))]
        return " · ".join((f"{TEXT['role_' + name + '_item'][language]}: {self.title_of(str(role.get('provider')))} / "
                           f"{printable(role.get('model') or TEXT['its_default'][language])}" +
                           (f" ({TEXT['effort_short'][language].format(level=printable(effort_of(role)))})"
                            if effort_of(role) else "")) if has_model(role) else
                          TEXT["choose_chat"][language] if name == "chat" else
                          f"{TEXT['role_' + name + '_item'][language]}: {TEXT['not_chosen'][language]}"
                          for name, role in chosen)

    def title_of(self, provider: str) -> str:
        row = self.registry(self.chat_choice()["profile"]).get(provider) or {}
        return printable(row.get("title") or provider)

    def tool_screen(self, lookup: Lookup, tool: str, profile: str | None, sign_in: bool = False) -> bool:
        """A tool's signed-in profiles (one is opened at once), then its models; True when a model was chosen. A tool
        not ready opens its connection menu (local_setup; the owner's requests of 2026-11-26 and 11-27) for the
        profile named, else the chat's: not installed, found but not started, not signed in, its sign-in state
        unreadable, or blocked; Re-check and Sign in are done here. Sign in (chosen there, or `sign_in`: /connect,
        /models' "Sign in to a provider…") is the shared one (local_sign_in) through local-ai-accounts' connect for
        that profile; then that profile is checked again and, signed in, its models open at once."""
        language = self.language
        home = profile or self.chat_choice()["profile"]
        registry = self.registry(home)
        row = registry.get(tool)
        if row is None:
            self.say(TEXT["tool_unknown"][language].format(tool=printable(tool),
                                                           names=", ".join(printable(n) for n in registry)))
            return False
        if row.get("offered") is not True:
            self.say(TEXT["tool_not_offered"][language].format(
                tool=printable(tool), why=printable(row.get("not_offered") or row.get("blocked") or "not offered")))
            return False
        title = printable(row.get("title") or tool)
        while True:
            if row.get("blocked"):
                state = local_setup.State(local_setup.BLOCKED, why=printable(row["blocked"]))
            elif row.get("installed") is False:
                state = local_setup.State(local_setup.NOT_FOUND)
            elif sign_in:
                sign_in = False
                self.package_sign_in_step(tool, home)
                row = self.recheck_tool(lookup, tool, home)
                if row is None:
                    return False
                if lookup.signed_in([tool], [home])[tool]:                 # that profile's models, at once
                    return self.model_screen(lookup, tool, home, profile is not None)
                self.say(TEXT["no_account"][language].format(title=title, why=lookup.why_none(tool, home)))
                state = self.account_problem(lookup, tool, home, row)
            else:
                profiles = lookup.signed_in([tool], [profile] if profile else None)[tool]
                if profiles:
                    break
                self.say(TEXT["no_account"][language].format(title=title, why=lookup.why_none(tool, profile)))
                state = self.account_problem(lookup, tool, home, row)
            step = local_setup.show(self, self.tool_facts(row, home), state)
            if step == local_setup.OPEN_SIGN_IN:
                sign_in = True
                continue
            if step != local_setup.RECHECK:
                return False
            row = self.recheck_tool(lookup, tool, home)
            if row is None:
                return False
        start = 0
        while True:
            if len(profiles) == 1:
                chosen = profiles[0]
            else:
                used = {pair for pair in self.roles_by_pair()}
                items = [Item(self.account_label(lookup.entries[(name, tool)], name), chosen=(name, tool) in used)
                         for name in profiles]
                index = self.choose_item(TEXT["accounts_of"][language].format(title=title), items, start)
                if index is None:
                    return False
                start, chosen = index, profiles[index]
            if self.model_screen(lookup, tool, chosen, len(profiles) > 1):
                return True
            if len(profiles) == 1:
                return False

    def account_problem(self, lookup: Lookup, tool: str, profile: str, row: Mapping[str, Any]) -> local_setup.State:
        """Why a tool has no signed-in account in `profile`, for its setup help, from the check just made (else the
        last one kept): a sign-in needed, not installed, found but not started, its sign-in state unreadable (the
        status query failed, or not checked), blocked; with the file the package found (0.4.9's `program`)."""
        language = self.language
        entry = lookup.entries.get((profile, tool)) or (self.state.get("accounts") or {}).get(f"{profile}|{tool}")
        entry = entry if isinstance(entry, Mapping) else {}
        kind = entry.get("kind")
        path = printable(row.get("program") or TEXT["no_program_path"][language])
        why = printable(entry.get("why") or TEXT["not_checked"][language])
        if kind == "not signed in":
            return local_setup.State(local_setup.NEEDS_SIGN_IN, path, TEXT["signed_out"][language])
        if kind == "not found":
            return local_setup.State(local_setup.NOT_FOUND)
        if kind == "not started":
            return local_setup.State(local_setup.NOT_STARTED, path, why)
        if kind == "blocked":
            return local_setup.State(local_setup.BLOCKED, why=why)
        return local_setup.State(local_setup.UNKNOWN, path, why)

    def tool_facts(self, row: Mapping[str, Any], profile: str) -> local_setup.Facts:
        """What the package's own definition of a tool says of its setup (local-ai-accounts 0.4.9's providers()
        `setup`: its official page, Windows command, programs and the arguments of its sign-in), for its connection
        menu (its Documentation opens that page); an older package gives none, and its sign-in is still its own
        `connect`, for the profile said beside it."""
        setup = row.get("setup") if isinstance(row.get("setup"), Mapping) else {}
        command, programs = sign_in_command(setup, str(row.get("provider")))
        page, windows = setup.get("page"), setup.get("windows")
        page = printable(page) if isinstance(page, str) and page else None
        return local_setup.Facts(printable(row.get("title") or row.get("provider")), page,
                                 printable(windows) if isinstance(windows, str) and windows else None, programs,
                                 local_setup.text(self.language, "through_package", profile=printable(profile)),
                                 command, docs=page)

    def package_sign_in_step(self, tool: str, profile: str) -> int | None:
        """Sign in to a package tool for `profile` (PACKAGE_SIGN_IN), noted by its command and exit code alone: nothing
        it prints is kept."""
        self.note("flow", f"{tool}: its official sign-in chosen for profile {profile} (local-ai-accounts' connect)")
        code = PACKAGE_SIGN_IN(self, profile, tool)
        ended = "it did not run or end" if code is None else f"exit code {code}"
        self.note("flow", f"{tool}: the sign-in ended ({ended})")
        return code

    def recheck_tool(self, lookup: Lookup, tool: str, profile: str) -> Mapping[str, Any] | None:
        """Re-check of a package tool: the chat's PATH takes a new terminal's folders it lacks, the package's registry
        is read again (where it finds the tool: no process is started) and every profile's account is checked again
        (no model call); the one sentence when the tool is found only in those folders."""
        self.say(local_setup.TEXT["checking"][self.language])
        local_setup.take_new_path(self)
        row = self.registry(profile).get(tool)
        if row is None:
            return None
        programs = (row.get("setup") or {}).get("programs") if isinstance(row.get("setup"), Mapping) else None
        line = local_setup.new_terminal(self, row.get("program"), str((programs or [tool])[0]))
        if line:
            self.say(line)
        lookup.again.add(tool)
        for pair in [pair for pair in lookup.entries if pair[1] == tool]:
            del lookup.entries[pair]
            lookup.views.pop(pair, None)
        return row

    def account_label(self, entry: Mapping[str, Any], profile: str) -> str:
        """A signed-in account as a menu shows it: its profile, the masked account and the plan as reported."""
        return f"{printable(profile)} · {self.state_words(entry, self.language)}"

    def model_screen(self, lookup: Lookup, tool: str, profile: str, several: bool) -> bool:
        """One account's models, each with its cost for that account and whether its access is verified (✓: chosen
        now for a role); then the role. True when a model was chosen."""
        language = self.language
        view = lookup.views_for([(profile, tool)])[(profile, tool)]
        if view is None:
            return False
        self.say(*view["lines"])
        view["lines"] = []                                     # said once
        rows = view["rows"]
        if not rows:
            self.say(TEXT["no_models"][language])
            return False
        marks = self.chosen_here(profile, tool)
        items = [Item(printable(row["id"]) + (f" {TEXT['default_mark'][language]}" if row.get("default") else ""),
                      note=f"{billing_label(row, language)} · {TEXT['access_' + access(row, view['own'])][language]}" +
                      (f" ← {', '.join(TEXT['role_' + role][language] for role in marks[str(row['id'])])}"
                       if marks.get(str(row["id"])) else ""), chosen=str(row["id"]) in marks) for row in rows]
        title = f"{self.title_of(tool)} · {self.account_label(lookup.entries[(profile, tool)], profile)}"
        start = 0
        while True:
            index = self.choose_item(title, items, start)
            if index is None:
                return False
            start = index
            if self.role_screen(tool, profile, rows[index], view, several):
                return True

    def all_models(self, lookup: Lookup) -> bool:
        """Every model of every signed-in account, each once with its tool ("Sonnet · Claude Code"); the account asked
        when the model is in more than one; then the role. True when a model was chosen."""
        language = self.language
        registry = self.registry(self.chat_choice()["profile"])
        tools = [name for name, row in registry.items() if row.get("offered") is True and not row.get("blocked")
                 and row.get("installed") is not False]
        accounts = lookup.signed_in(tools, None)
        pairs = [(profile, tool) for tool in tools for profile in accounts[tool]]
        if not pairs:
            self.say(TEXT["no_account_at_all"][language].format(
                why="; ".join(f"{self.title_of(tool)}: {lookup.why_none(tool, None)}" for tool in tools)))
            return False
        views = lookup.views_for(pairs)
        for pair in pairs:
            if views[pair] is not None:
                self.say(*views[pair]["lines"])
                views[pair]["lines"] = []
        found: dict[tuple[str, str], list[tuple[str, Mapping[str, Any], dict[str, Any]]]] = {}
        for profile, tool in pairs:
            view = views[(profile, tool)]
            for row in (view or {}).get("rows") or []:
                found.setdefault((tool, str(row["id"])), []).append((profile, row, view))
        if not found:
            self.say(TEXT["no_models"][language])
            return False
        entries = list(found.items())
        items = []
        for (tool, model), where in entries:
            notes = {f"{billing_label(row, language)} · {TEXT['access_' + access(row, view['own'])][language]}"
                     for _, row, view in where}
            chosen = [role for profile, _, _ in where for role in self.chosen_here(profile, tool).get(model, [])]
            note = notes.pop() if len(notes) == 1 else TEXT["cost_varies"][language]
            if chosen:
                note += f" ← {', '.join(TEXT['role_' + role][language] for role in dict.fromkeys(chosen))}"
            items.append(Item(f"{printable(model)} · {self.title_of(tool)}", note=note, chosen=bool(chosen)))
        start = 0
        while True:
            index = self.choose_item(f"{TEXT['all_models'][language]} — {self.roles_summary()}", items, start)
            if index is None:
                return False
            start = index
            (tool, model), where = entries[index]
            if len(where) == 1:
                profile, row, view = where[0]
                if self.role_screen(tool, profile, row, view, False):
                    return True
                continue
            accounts_items = [Item(self.account_label(lookup.entries[(profile, tool)], profile),
                                   note=f"{billing_label(row, language)} · "
                                        f"{TEXT['access_' + access(row, view['own'])][language]}",
                                   chosen=model in self.chosen_here(profile, tool)) for profile, row, view in where]
            title = TEXT["accounts_of"][language].format(title=f"{printable(model)} · {self.title_of(tool)}")
            pick = 0
            while True:
                pick = self.choose_item(title, accounts_items, pick)
                if pick is None:
                    break
                profile, row, view = where[pick]
                if self.role_screen(tool, profile, row, view, True):
                    return True

    def role_screen(self, tool: str, profile: str, row: Mapping[str, Any], view: Mapping[str, Any],
                    several: bool) -> bool:
        """The role a model is chosen for: the chat, the writer or the reviewer (✓: the role holds it now; one that
        cannot take it says why); then its effort (effort_screen: Esc there comes back here). The choice is kept and
        said in one line. True when chosen."""
        language = self.language
        model = str(row["id"])
        roles = ("chat", "coder", "reviewer")
        current = {"chat": self.chat_choice(), **(((self.project() or {}).get("roles")) or {})}
        items = []
        for role in roles:
            why = self.role_refusal(role, tool, profile, row)
            holds = current.get(role) or {}
            note = why or (TEXT["permission_note"][language] if role == "chat" and tool in self.shell_tools(profile)
                           else "")
            items.append(Item(TEXT[f"role_{role}_item"][language], enabled=why is None, note=note,
                              chosen=(str(holds.get("profile") or "default"), holds.get("provider"),
                                      holds.get("model")) == (profile, tool, model)))
        words = [[word for word, name in ROLE_WORDS.items() if name == role] for role in roles]
        title = TEXT["roles_for"][language].format(model=printable(model), title=self.title_of(tool))
        start = 0
        while True:
            index = self.choose_item(title, items, start, words=words)
            if index is None:
                return False
            start = index
            chosen, effort = self.effort_screen(roles[index], tool, profile, row)
            if not chosen:
                continue                                   # Esc at the effort: the roles again, nothing changed
            levels = self.effort_levels(row)
            pick = {"profile": profile, "provider": tool, "model": model, "time": now(),
                    "account": dict(view["current"]), "billing": row.get("billing"), "access": access(row, view["own"]),
                    "effort": effort, **({"efforts": list(levels)} if levels else {})}
            if roles[index] == "chat":
                self.set_chat(pick, several)
                return True
            return self.set_role_pick(roles[index], pick, several)

    def effort_levels(self, row: Mapping[str, Any]) -> list[str] | None:
        """The effort levels a model row lists, as the package gives them (local-ai-accounts 0.4.6, `models --json`'s
        efforts): None when the package takes no effort or does not know them, [] when the model takes none."""
        levels = row.get("efforts")
        if not takes_effort(self.api) or not isinstance(levels, list):
            return None
        return [str(level) for level in levels if isinstance(level, str) and EFFORT.match(level)]

    def effort_screen(self, role: str, tool: str, profile: str, row: Mapping[str, Any],
                      again: bool = False) -> tuple[bool, str | None]:
        """The effort (thinking level) for this model in this role (the owner's requests of 2026-11-21 and 2026-11-24):
        Default, the tool's own (nothing is given; its value when the tool reports one), then each level the model
        really takes, as the package says for its exact version or as the tool's own list reports it (Codex: its
        model/list; Claude Code: Claude's model documentation for a full model name, none for an alias, whose version
        is not known before a call), then max when the model does not take it, shown and never chosen (a requested max
        is never lowered to another level). ✓: the one kept for this role, profile and model. A model whose levels are
        not verified, or that takes none, gets Default alone ("Default · effort support not verified"). An earlier
        choice it no longer takes is said. `again`: an old choice chosen again before a question (one item when the
        package takes no effort at all). (True, the level or None) once chosen; (False, None) on Esc."""
        language = self.language
        title, model = self.title_of(tool), str(row["id"])
        heading = TEXT["effort_title"][language].format(model=printable(model), title=title,
                                                        role=TEXT[f"role_{role}_item"][language])
        if not takes_effort(self.api):
            if again:
                return self.default_alone(heading, "effort_default_old", TEXT["effort_old_basis"][language])
            if "efforts" in row:                        # the package's list speaks of efforts; its interface does not
                self.say(TEXT["effort_old_package"][language].format(tool=title))
            return True, None
        levels = self.effort_levels(row)
        why = printable(row.get("efforts_basis") or TEXT["effort_no_basis"][language])
        found, kept = self.kept_effort(role, profile, tool, model)
        if found and kept and not again and (levels is None or kept not in levels):
            self.say(TEXT["effort_kept_invalid"][language].format(role=TEXT["role_" + role][language],
                                                                  level=printable(kept), model=printable(model)))
        if not levels:
            return self.default_alone(heading, "effort_default_unverified" if levels is None else
                                      "effort_default_none", why)
        default = row.get("default_effort")
        notes = row.get("effort_notes") if isinstance(row.get("effort_notes"), Mapping) else {}
        items = [Item(TEXT["effort_default"][language],
                      note=(TEXT["effort_default_tool"][language].format(tool=title, level=printable(default))
                            if isinstance(default, str) and default else
                            TEXT["effort_default_own"][language].format(tool=title)),
                      chosen=found and kept is None)]
        items += [Item(printable(level), note=printable(notes.get(level) or ""), chosen=found and kept == level)
                  for level in levels]
        if "max" not in levels:
            items.append(Item("max", enabled=False, note=TEXT["effort_max_missing"][language].format(
                model=printable(model), top=printable(highest(levels)))))
        start = next((number for number, item in enumerate(items) if item.chosen), 0)
        index = self.choose_item(heading, items, start)
        if index is None or not 0 <= index <= len(levels):
            return False, None
        return True, None if index == 0 else levels[index - 1]

    def default_alone(self, heading: str, item: str, why: str) -> tuple[bool, str | None]:
        """The effort step when no level can be chosen: Default alone, with why (the menu still asks, so that a
        changed choice is the user's own). (True, None) once chosen; (False, None) on Esc."""
        index = self.choose_item(heading, [Item(TEXT[item][self.language], note=why)])
        return (True, None) if index == 0 else (False, None)

    def levels_now(self, profile: str, provider: str, model: str | None) -> tuple[list[str] | None, str | None, str]:
        """The effort levels the package takes now for this model, as ask() checks them (LocalAccounts.efforts,
        local-ai-accounts 0.4.6; nothing is started and no model is asked): the levels (None: not known), the tool's
        own default when it says, and what they rest on."""
        if not takes_effort(self.api):
            return None, None, TEXT["effort_old_basis"][self.language]
        try:
            found = self.accounts(profile).efforts(provider, model)
        except Exception as exc:  # noqa: BLE001 - unreadable levels are not known: no level is given
            return None, None, printable(f"its levels could not be read ({type(exc).__name__}: {exc})")
        found = found if isinstance(found, Mapping) else {}
        levels, default = found.get("efforts"), found.get("default_effort")
        return ([str(level) for level in levels] if isinstance(levels, list) else None,
                default if isinstance(default, str) else None, printable(found.get("basis") or ""))

    def effort_holds(self, chat: Mapping[str, Any]) -> bool:
        """Whether the chat's kept effort can still be given to its model, as the package says now (nothing started,
        no model asked). When it cannot (an alias whose version is not known, a level the model does not take, an
        older package), it is said and chosen again on the effort screen: True once chosen (kept for the next questions
        too); False on Esc, when nothing is sent and the old choice stays, so that the next question asks again. A
        kept max is never lowered by itself."""
        profile, provider, model, effort = chat["profile"], chat["provider"], chat.get("model"), chat.get("effort")
        levels, default, basis = self.levels_now(profile, provider, model)
        if levels is not None and effort in levels:
            return True
        language = self.language
        shown = printable(model) if model else TEXT["tool_default_model"][language].format(tool=self.title_of(provider))
        self.say(TEXT["effort_stale"][language].format(level=printable(effort), model=shown,
                                                       why=basis or TEXT["effort_no_basis"][language]))
        row = {"id": model or "", "efforts": levels, "default_effort": default, "efforts_basis": basis}
        chosen, new = self.effort_screen("chat", provider, profile, row, again=True)
        if not chosen:
            self.say(TEXT["not_asked"][language])
            self.note("flow", f"not asked: the chat's effort {effort} for {choice_text(chat)} can no longer be given "
                              f"({basis}), and no other was chosen")
            return False
        pick = {**self.state["chat"], "effort": new, "time": now()}
        pick.pop("efforts", None)
        if levels:
            pick["efforts"] = list(levels)
        self.state["chat"] = pick
        self.state.setdefault("efforts", {})[f"chat|{profile}|{provider}|{pick.get('model')}"] = {
            "effort": new, "time": pick["time"]}
        self.save()
        self.note("flow", f"chat effort chosen again: {choice_text(pick)}{effort_suffix(pick)} (was {effort}, which "
                          f"can no longer be given: {basis})")
        self.say(TEXT["effort_chosen_again"][language].format(
            model=shown, level=printable(new) if new else TEXT["effort_default"][language]))
        return True

    def not_taken(self, profile: str, provider: str, level: str, reported: Any) -> tuple[list[str], str] | None:
        """When the model a tool reports as having answered is an exact version whose levels are known and do not
        include the level given: those levels and what they rest on (its first words); else None."""
        if not isinstance(reported, str) or not reported.strip():
            return None
        levels, _, basis = self.levels_now(profile, provider, reported.strip())
        if levels is None or level in levels:
            return None
        return levels, basis.split(" (")[0]

    def kept_effort(self, role: str, profile: str, tool: str, model: str) -> tuple[bool, str | None]:
        """The effort kept for this role, profile, tool and model in this project (the last one chosen in /models),
        else the role's own while it holds this model: (True, the level or None for Default); (False, None) when none
        is kept."""
        found = (self.state.get("efforts") or {}).get(f"{role}|{profile}|{tool}|{model}")
        if isinstance(found, Mapping):
            return True, effort_of(found)
        holds = (self.chat_choice() if role == "chat" else
                 ((self.project() or {}).get("roles") or {}).get(role) or {})
        held = (str(holds.get("profile") or "default"), holds.get("provider"), holds.get("model"))
        if held == (profile, tool, model):
            return True, effort_of(holds)
        return False, None

    def remember_effort(self, role: str, pick: Mapping[str, Any]) -> None:
        """The effort chosen in /models, kept for this project by role, profile, tool and model (when its levels were
        known): the next /models ticks it."""
        if pick.get("efforts"):
            self.state.setdefault("efforts", {})[
                f"{role}|{pick['profile']}|{pick['provider']}|{pick['model']}"] = {"effort": effort_of(pick),
                                                                                  "time": pick.get("time")}

    def role_refusal(self, role: str, tool: str, profile: str, row: Mapping[str, Any]) -> str | None:
        """Why this model cannot take this role, or None: a priced model or one whose cost is not known never; a tool
        that cannot answer a model-only turn (Codex) is the chat's only; and the task flow's own checks
        (local_projects.choice_problems, as `project set-role` runs them)."""
        language = self.language
        if row.get("billing") == "paid":
            return TEXT["billing_paid"][language]
        if row.get("billing") not in ("free", "included"):
            return TEXT["billing_unknown"][language]
        if role == "chat":
            return None
        if tool not in self.task_tools() or tool in self.shell_tools(profile):
            return TEXT["chat_only"][language]
        problems = choice_problems(Choice(tool, str(row["id"])), list(self.registry(profile).values()),
                                   self.api.CONTRACT)
        return printable(problems[0]) if problems else None

    def chosen_here(self, profile: str, provider: str) -> dict[str, list[str]]:
        """Which roles each model of this tool and profile holds now: the writer, the reviewer, the chat."""
        found: dict[str, list[str]] = {}
        roles = (self.project() or {}).get("roles") or self.pending_roles()
        for name in ("coder", "reviewer"):
            role = roles.get(name) or {}
            if role.get("model") and (str(role.get("profile") or "default"), role.get("provider")) == (profile,
                                                                                                       provider):
                found.setdefault(str(role["model"]), []).append(name)
        chat = self.chat_choice()
        if (chat["profile"], chat["provider"]) == (profile, provider) and chat.get("model"):
            found.setdefault(str(chat["model"]), []).append("chat")
        return found

    def result_line(self, role: str, pick: Mapping[str, Any], several: bool) -> str:
        """The choice in one line: "Chat model → Claude Code / opus" (and the profile when the tool has several)."""
        language = self.language
        line = TEXT[f"result_{role}"][language].format(title=self.title_of(str(pick["provider"])),
                                                       model=printable(pick["model"]))
        if effort_of(pick):
            line += TEXT["result_effort"][language].format(level=printable(effort_of(pick)))
        elif pick.get("efforts"):                  # its levels were offered, and Default was chosen
            line += TEXT["result_effort_default"][language]
        return line + (TEXT["profile_suffix"][language].format(profile=printable(pick["profile"])) if several else "")

    def set_chat(self, pick: dict[str, Any], several: bool = False) -> None:
        """The chat's model in this project, from its next question, with its effort; the earlier one is kept in the
        chat's state."""
        earlier = self.state.get("chat")
        if isinstance(earlier, dict):
            self.state.setdefault("chat_earlier", []).append(earlier)
        self.state["chat"] = pick
        self.remember_effort("chat", pick)
        self.save()
        self.note("flow", f"chat model chosen: {choice_text(pick)}{effort_suffix(pick)} (profile {pick['profile']})")
        self.say(self.result_line("chat", pick, several))

    def set_role_pick(self, role: str, pick: dict[str, Any], several: bool = False) -> bool:
        """The project's writer or reviewer, with its effort (Default: none), through the task flow's own `project
        set-role` (its checks: the effort too, against the package's levels for the model). In a folder that is no
        project yet, kept in the chat's state for the first task, which makes the project with it."""
        if self.project() is None:
            self.state.setdefault("pending_roles", {})[role] = pick
            self.state.setdefault("picked", {})[role] = pick
            self.remember_effort(role, pick)
            self.save()
            self.note("flow", f"{ROLE_NAMES[role]} chosen for the first task: {choice_text(pick)}{effort_suffix(pick)} "
                              f"(profile {pick['profile']})")
            self.say(self.result_line(role, pick, several) + TEXT["kept_for_task"][self.language])
            return True
        code, _, err = self.tasks("project", "set-role", "--dir", str(self.dir), "--role", role, "--use",
                                  choice_text(pick), "--profile", pick["profile"],
                                  "--effort", effort_of(pick) or DEFAULT_EFFORT, "--why", CHOSEN_WHY)
        if code != local_tasks.OK:
            self.problems(err)
            self.say(TEXT["nothing_changed"][self.language])
            return False
        self.state.setdefault("picked", {})[role] = pick
        self.remember_effort(role, pick)
        self.save()
        chosen = ((self.project() or {}).get("roles") or {}).get(role) or {}
        self.note("flow", f"{ROLE_NAMES[role]} chosen: {choice_text(chosen)}{effort_suffix(chosen)} (profile "
                          f"{chosen.get('profile')})")
        self.say(self.result_line(role, {**pick, "provider": chosen.get("provider"), "model": chosen.get("model"),
                                         "profile": chosen.get("profile"), "effort": effort_of(chosen)}, several))
        return True

    def recheck(self, profile: str, tool: str, rows: Sequence[Mapping[str, Any]], own: bool,
                current: Mapping[str, Any]) -> list[str]:
        """The models chosen here on this tool and profile, checked again for the account signed in now: one no
        longer in the account's own list is said to be so; one chosen for another account is said as it is for this
        one, and kept as checked for it. The lines to say."""
        language = self.language
        lines = []
        for role, pick in self.picks_on(profile, tool):
            found = next((row for row in rows if str(row["id"]) == pick.get("model")), None)
            words = {"role": TEXT["role_" + role][language], "model": printable(pick.get("model"))}
            if found is None:
                if own:
                    lines.append(TEXT["pick_missing"][language].format(**words))
                continue
            levels = self.effort_levels(found)
            if effort_of(pick) and levels is None:                     # not verified: refused, never lowered
                lines.append(TEXT["effort_pick_unverified"][language].format(
                    level=printable(effort_of(pick)), why=printable(found.get("efforts_basis") or
                                                                    TEXT["effort_no_basis"][language]), **words))
            elif effort_of(pick) and levels is not None and effort_of(pick) not in levels:   # never lowered by itself
                lines.append(TEXT["effort_pick_missing"][language].format(
                    level=printable(effort_of(pick)), levels=", ".join(map(printable, levels)) or "—", **words))
            if pick.get("account") != current:
                lines.append(TEXT["pick_line"][language].format(
                    billing=billing_label(found, language), access=TEXT["access_" + access(found, own)][language],
                    **words))
                pick.update(account=dict(current), billing=found.get("billing"), access=access(found, own),
                            checked=now())
        return lines

    # --- the commands' own words, each a method COMMANDS names --------------------------------------------------------
    def go_on(self, _: str = "") -> None:
        """`continue`: the task goes on from where it stopped; after a change of writer or reviewer (/select), said
        first: the new model's first request carries the task's handover brief (local_handover)."""
        record = self.task_record()
        for role in ("coder", "reviewer"):
            if record is not None and record.get("status") not in FINAL and local_handover.pending(record, role):
                self.say(TEXT["handover_goes"][self.language].format(role=TEXT[f"role_{role}"][self.language]))
        self.on_task("continue")

    def task_record(self) -> dict[str, Any] | None:
        """The current task's record (task.json), or None."""
        task = self.state.get("task")
        if not task:
            return None
        try:
            record = read_json(Projects(self.home).runs(self.key) / str(task) / "task.json")
        except (ProjectError, OSError, ValueError):
            return None
        return record if isinstance(record, dict) else None

    def select_role(self, text: str = "") -> None:
        """`/select writer|reviewer <provider:model>[@profile]` (the owner's request of 2026-11-27): this task's writer
        or reviewer from its next call, through the task flow's own `task select` (its checks; the project's choice
        stays). `continue` then hands the task over: the new model's first request carries the task's brief, made from
        its record (local_handover); a pause waiting for the owner stays waiting; nothing is sent here."""
        language = self.language
        task = self.state.get("task")
        if not task:
            self.say(TEXT["no_task"][language])
            return
        words = text.split()
        role = ROLE_WORDS.get(fold(words[0])) if words else None
        if role not in ("coder", "reviewer") or len(words) != 2:
            self.say(TEXT["select_usage"][language])
            return
        spec, _, profile = words[1].partition("@")
        code, _, err = self.tasks("task", "select", "--dir", str(self.dir), "--task", str(task), "--role", role,
                                  "--use", spec, *(["--profile", profile] if profile else []), "--why",
                                  "chosen in the chat (/select)")
        if code not in (local_tasks.OK, local_tasks.WAITING, local_tasks.PAUSED, local_tasks.NOT_COMPLETED):
            self.problems(err)
            self.say(TEXT["nothing_changed"][language])
            return
        chosen = ((self.task_record() or {}).get("roles") or {}).get(role) or {}
        shown = choice_text(chosen) if chosen else spec
        self.note("flow", f"task {task}: {ROLE_NAMES[role]} selected: {shown} (profile {chosen.get('profile')})")
        self.say(TEXT["select_done"][language].format(role=TEXT[f"role_{role}"][language], choice=printable(shown),
                                                      profile=printable(chosen.get("profile") or profile or "?")),
                 TEXT["select_handover"][language])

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
        self.say(TEXT["no_proposal"][self.language])

    @staticmethod
    def leave(_: str = "") -> bool:
        return False

    # --- what a message does ----------------------------------------------------------------------------------------
    def review(self, argument: str = "") -> None:
        local_chat_details.review(self, argument)

    def given_as(self, provider: str, level: str) -> str | None:
        """How a level is given to the tool, as the package's contract names it ("--effort max"); None when it names
        none."""
        given = ((self.api.CONTRACT.get("effort") or {}).get("given") or {}).get(provider)
        return printable(str(given).replace("<level>", level)) if given else None

    def effort_lines(self, chat: Mapping[str, Any], answer: Any, provider: str) -> list[str]:
        """Under an answer given with an effort (the owner's request of 2026-11-24): the level chosen, the one given to
        the tool (as the package's contract names its setting) and the one the provider verified, each apart (no tool
        here reports the provider's check), and the tool's own record of it when it names one; then, said apart, a
        record that names another level, and an answering version whose known levels do not take the one given."""
        language = self.language
        level, named = str(answer.effort), getattr(answer, "effort_reported", None)
        title = self.title_of(provider)
        line = TEXT["effort_three"][language].format(chosen=printable(chat.get("effort") or level), tool=title,
                                                     how=self.given_as(provider, level) or
                                                     TEXT["effort_setting"][language])
        if named:
            line += TEXT["effort_own_record"][language].format(tool=title, named=printable(named))
        lines = [line]
        if named and named != level:
            lines.append(TEXT["effort_differs"][language].format(level=printable(level), tool=title,
                                                                 named=printable(named)))
        reported = getattr(answer, "reported_model", None)
        gap = self.not_taken(chat["profile"], provider, level, reported)
        if gap is not None:
            levels, basis = gap
            takes = (TEXT["takes_only"][language].format(levels=", ".join(map(printable, levels))) if levels else
                     TEXT["takes_none"][language])
            lines.append(TEXT["effort_not_taken"][language].format(level=printable(level), reported=printable(reported),
                                                                   takes=takes, basis=printable(basis)))
        return lines

    def allow_question(self, title: str) -> bool:
        language = self.language
        self.say(TEXT["permission"][language].format(title=printable(title)))
        if fold((self.read(TEXT["permission_prompt"][language]) or "").strip()) in YES:
            return True
        self.say(TEXT["not_asked"][language])
        return False

    def waiting(self, label: str) -> local_wait.Waiting:
        """A message's waiting line (local_wait), started now: drawn where the chat writes to a terminal; its time is
        measured everywhere."""
        return local_wait.Waiting(self.out, label, self.language, self.animate, self.width()).start()

    def model_footer(self, chat: Mapping[str, Any], title: str, answer: Any) -> str:
        """Under an answer: the model selected, and the one the tool reports as having answered (Claude Code names the
        version an alias went to only there), or that it reported none."""
        language = self.language
        selected = (printable(chat["model"]) if chat.get("model") else
                    TEXT["tool_default_model"][language].format(tool=title))
        reported = getattr(answer, "reported_model", None)
        if reported:
            return TEXT["answer_model"][language].format(selected=selected, tool=title, reported=printable(reported))
        return TEXT["answer_model_none"][language].format(selected=selected, tool=title)

    def question_counts(self, profile: str, answer: Any) -> tuple[dict[str, int | None], int | None, int | None]:
        """What every call of one question used, as the tools reported it: its tokens (input, output, thinking, cache
        read and write, total), its model requests and its calls (a handoff's summary, retries and fallbacks
        included). From the package's records of the question's turn (local-ai-accounts 0.4.7: Answer.turn); with an
        older package, the answering call's own counts when it was the question's only call. A count any call did not
        report leaves its sum unknown (None)."""
        turn = getattr(answer, "turn", None)
        calls: list[Any] = []
        if isinstance(turn, str) and turn:
            try:
                calls = [call.get("usage") for call in self.accounts(profile).task_usage(self.dir, [CHAT])["calls"]
                         if call.get("turn") == turn]
            except Exception:  # noqa: BLE001 - a view: unreadable records leave the counts unknown
                calls = []
        if not calls and getattr(answer, "calls", None) == 1 and getattr(answer, "mode", None) != "handoff":
            calls = [answer.usage]
        if not calls:
            made = getattr(answer, "calls", None)
            return dict.fromkeys(USAGE_KEYS), None, made if local_wait.is_count(made) else None
        return usage_sums(calls, REPORTED_KEYS), usage_sums(calls, ("model_requests",))["model_requests"], len(calls)

    def ask(self, question: str) -> None:
        """A question to the chat's model (chat_choice), through the door. A tool that runs shell commands it chooses
        is asked only after the user says yes for this question (the door's own flag, passed for it alone). From the
        send, the waiting line (local_wait) stands until the answer is on the screen; the time from the send to then,
        with what every call of the question used, goes once into the answer's turn record (`/usage details`). Ctrl+C
        keeps the question as cut, with no time; nothing is ever sent again by itself."""
        chat = self.chat_choice()
        if not has_model(chat):                                    # a folder with no chat model and no writer
            self.say(TEXT["no_chat_model"][self.language])
            self.note("flow", "not asked: no model is chosen for this folder's chat (/models)")
            return
        if chat.get("effort") and not self.effort_holds(chat):    # a kept effort the model no longer takes
            return
        chat = self.chat_choice()
        profile, provider, model, effort = chat["profile"], chat["provider"], chat.get("model"), chat.get("effort")
        flags: list[str] = []
        if provider in self.shell_tools(profile):
            title = self.registry(profile).get(provider, {}).get("title") or provider
            if not self.allow_question(title):
                self.note("flow", f"not asked: {provider} needs your word for each question, and it was not given")
                return
            flags = [CODEX_FLAG]
        title = self.title_of(provider)
        kept = {"by": printable(choice_text(chat)) if chat["own"] else None, "selected": choice_text(chat),
                "effort_chosen": effort or "default"}
        waiting = self.waiting(printable(model) if model else
                               TEXT["tool_default_model"][self.language].format(tool=title))
        try:
            code, output, answer = self.door("ask", "--dir", str(self.dir), "--task", CHAT, "--provider", provider,
                                             *(["--model", model] if model else []),
                                             *(["--effort", effort] if effort else []), *flags, question + ASK_NOTE,
                                             profile=profile)
        except KeyboardInterrupt:
            waiting.stop()
            self.note("answer", CUT_NOTE, outcome="cut", **kept)
            raise
        if answer is None:                         # refused before asking (the door's rules) or an error
            waiting.stop()
            self.problems(output)
            self.note("answer", f"(not asked: exit code {code})", outcome="refused", **kept)
            return
        if answer.status in ("answered", "repeated"):
            text = str(answer.text or "")
            waiting.pause()                        # the line cleared: the answer, then its time
            self.say(printable(text))
            elapsed = waiting.stop()
            given = getattr(answer, "effort", None) if answer.status == "answered" else None
            usage, requests, calls = self.question_counts(profile, answer)
            self.say(self.model_footer(chat, title, answer),
                     *(self.effort_lines(chat, answer, provider) if given else []),
                     "  " + local_wait.took_text(self.language, elapsed, usage["output"], requests), "")
            self.note("answer", text, outcome=answer.status, elapsed_s=round(elapsed, 3),
                      reported_model=getattr(answer, "reported_model", None), usage=usage,
                      model_requests=requests, calls=calls, turn=getattr(answer, "turn", None), effort=given,
                      effort_given_as=self.given_as(provider, given) if given else None,
                      effort_reported=getattr(answer, "effort_reported", None) if given else None, **kept)
            found = PROPOSAL.findall(text)
            if found:
                self.proposal = found[-1]
                self.say(TEXT["propose"][self.language].format(text=printable(self.proposal)))
            return
        waiting.stop()
        self.say(TEXT["q_not_answered"][self.language].format(status=answer.status,
                                                              message=printable(answer.message)))
        if answer.status in ("failed", "refused"):     # the provider's own words above, what they mean here under them
            self.say(TEXT[f"qm_{answer.status}"][self.language])
        self.note("answer", f"(not answered: {answer.status}: {answer.message})", outcome=answer.status, **kept)
        settle = [op for op in self.accounts(profile).unsettled(self.dir, CHAT)]
        if answer.status == "uncertain" or settle:
            self.say(TEXT["q_uncertain"][self.language], *(f"    {printable(op.get('settle'))}" for op in settle))

    def start(self, statement: str) -> None:
        if not statement:
            self.say(TEXT["task_empty"][self.language])
            return
        status = self.task_status()
        if status is not None and status not in FINAL:
            self.say(TEXT["task_busy"][self.language].format(task=self.state["task"], status=status))
            return
        if self.project() is None and not self.set_up_for_task():    # the first task: git, the writer, the reviewer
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
            self.say(TEXT["no_task"][self.language])
            return
        _, out, err = self.tasks("task", command, "--dir", str(self.dir), "--task", task)
        self.outcome(out, err)

    def status(self, argument: str = "") -> None:
        """Show a task summary or its recorded timeline."""
        if argument:
            local_chat_details.status(self)
            return
        task = self.state.get("task")
        if not task:
            self.say(TEXT["no_task"][self.language])
            return
        _, out, err = self.tasks("task", "status", "--dir", str(self.dir), "--task", task)
        self.say(*[line for line in out.splitlines() if not CLI_ONLY.match(line)])
        self.outcome(out, err, cut=False)                      # the calls cut short are in the lines above

    def show(self, *command: str) -> None:
        """A command whose output is the point (the result, the settings, the task list): shown as it is."""
        argv = [*command, "--dir", str(self.dir)]
        if command == ("task", "result"):
            if not self.state.get("task"):
                self.say(TEXT["no_task"][self.language])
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
            self.say(TEXT["no_pause"][self.language])
            return
        _, out, err = self.tasks("task", answer, "--dir", str(self.dir), "--task", task, "--pause", pause[1],
                                 *(["--note", why] if why else []))
        self.note("flow", f"{answer} pause {pause[1]}" + (f": {why}" if why else ""))
        self.outcome(out, err)

    def usage(self, argument: str = "") -> None:
        """What the chat's messages and its current task used, from the records alone (the transcript's turn records
        and the package's call records): no model is called and no count moves; unknown stays unknown. Plain: a short
        summary by tool and model; `details`: each message once, everything about it under it, and what holds for
        several written once (the owner's request of 2026-11-24). Every label in /language's language."""
        if argument:
            local_chat_details.details(self)
            return
        local_chat_details.summary(self)

    def set_role(self, role: str, text: str) -> None:
        spec, _, profile = text.partition("@")
        if not spec.strip():
            self.say(TEXT["role_usage"][self.language].format(name=ROLE_NAMES[role]))
            return
        code, _, err = self.tasks("project", "set-role", "--dir", str(self.dir), "--role", role, "--use", spec.strip(),
                                  *(["--profile", profile.strip()] if profile.strip() else []), "--why",
                                  "set in the chat")
        if code == local_tasks.OK:
            chosen = (self.project() or {}).get("roles", {}).get(role) or {}
            self.say(TEXT["role_set"][self.language].format(role=TEXT[f"role_{role}"][self.language],
                                                            choice=choice_text(chosen), profile=chosen.get("profile")))
        self.problems(err)


class Lookup:
    """What one /models looks up: each account checked at most once in it and each model list read at most once,
    several at a time (the tools' own status and list commands: no model call)."""

    def __init__(self, chat: Chat, refresh: bool) -> None:
        self.chat, self.refresh = chat, refresh
        self.entries: dict[tuple[str, str], dict[str, Any]] = {}
        self.views: dict[tuple[str, str], dict[str, Any] | None] = {}
        self.again: set[str] = set()              # tools to check in every profile again (after a Re-check)

    def signed_in(self, tools: Sequence[str], only: Sequence[str] | None) -> dict[str, list[str]]:
        """Each tool's signed-in profiles among `only` (else every profile shown), checked now: those last known signed
        in, never checked, or failing last time, and those this project uses; a profile last known not signed in, or
        blocked, is not started again unless asked (refresh) or named."""
        chat = self.chat
        profiles = list(only) if only else chat.profiles()
        roles = chat.roles_by_pair()
        known = chat.state.get("accounts") or {}
        pairs = []
        for tool in tools:
            for profile in profiles:
                entry = known.get(f"{profile}|{tool}")
                settled = isinstance(entry, Mapping) and entry.get("kind") in SETTLED_STATES
                if self.refresh or only or not settled or (profile, tool) in roles or tool in self.again:
                    pairs.append((profile, tool))
        missing = [pair for pair in pairs if pair not in self.entries]
        for pair, (before, entry) in chat.check_many(missing).items():
            self.entries[pair] = entry
            change = chat.account_change(before, entry)
            if change:
                chat.say(f"{change} ({printable(pair[1])} · {printable(pair[0])})")
        return {tool: [profile for profile in profiles
                       if (self.entries.get((profile, tool)) or {}).get("kind") in USABLE_STATES] for tool in tools}

    def why_none(self, tool: str, only: str | None) -> str:
        """Why a tool has no signed-in account: what each profile was found in, each result said once."""
        chat, language = self.chat, self.chat.language
        groups: dict[str, list[str]] = {}
        for profile in ([only] if only else chat.profiles()):
            entry = self.entries.get((profile, tool)) or (chat.state.get("accounts") or {}).get(f"{profile}|{tool}")
            text = chat.state_words(entry, language) if isinstance(entry, Mapping) else TEXT["not_checked"][language]
            groups.setdefault(text, []).append(printable(profile))
        return "; ".join(f"{text}: {', '.join(names)}" for text, names in groups.items()) + \
            f" ({TEXT['refresh_hint'][language].format(tool=printable(tool))})"

    def views_for(self, pairs: Sequence[tuple[str, str]]) -> dict[tuple[str, str], dict[str, Any] | None]:
        """Each signed-in account's model list, read again (the tool's own list command) when it was read for another
        account than the one signed in now, or with refresh; several at a time. A view: its rows, whether the list is
        the account's own, the account it is for, and the lines to say about it once (read again for this account,
        the list's changes, the choices made for another account checked again)."""
        chat = self.chat
        lists = chat.state.setdefault("lists", {})
        missing = [pair for pair in dict.fromkeys(pairs) if pair not in self.views]
        plans = []
        for profile, tool in missing:
            current = fingerprint(self.entries[(profile, tool)])
            record = lists.get(f"{profile}|{tool}")
            read = self.refresh or not isinstance(record, Mapping) or record.get("account") != current
            plans.append((profile, tool, current, record, read))
        if len(missing) > 1:
            chat.say(TEXT["reading_lists"][chat.language].format(count=len(missing)))
        if plans:
            with ThreadPoolExecutor(max_workers=min(8, len(plans))) as pool:
                answers = list(pool.map(lambda plan: MODELS_QUERY(chat, plan[0], plan[1], plan[4]), plans))
            for (profile, tool, current, record, read), (_, data) in zip(plans, answers):
                if not read and isinstance(data, Mapping) and data.get("read_at") != (record or {}).get("read_at"):
                    _, data = MODELS_QUERY(chat, profile, tool, True)   # read again elsewhere: for whom is not known
                    read = True
                self.views[(profile, tool)] = self.view(profile, tool, current, record, read, data)
            chat.save()
        return {pair: self.views.get(pair) for pair in pairs}

    def view(self, profile: str, tool: str, current: Mapping[str, Any], record: Any, read: bool,
             data: Any) -> dict[str, Any] | None:
        chat, language = self.chat, self.chat.language
        where = f"{chat.title_of(tool)} · {printable(profile)}"
        if not isinstance(data, Mapping) or not isinstance(data.get("models"), list):
            why = data.get("error") if isinstance(data, Mapping) else None
            chat.say(f"{where}: {TEXT['no_list'][language].format(why=printable(why or 'no answer')).strip()}")
            return None
        if read:
            chat.state.setdefault("lists", {})[f"{profile}|{tool}"] = {"account": dict(current),
                                                                      "read_at": data.get("read_at"), "time": now()}
        rows = [row for row in data["models"] if isinstance(row, Mapping) and row.get("id")]
        own = bool(rows) and all(row.get("availability") == "listed" and row.get("price") is None for row in rows)
        lines = [f"{where}: {printable(line)}" for line in data.get("notes") or []]
        old = record.get("account") if isinstance(record, Mapping) else None
        if read and isinstance(old, Mapping) and old != current and (old.get("account") or old.get("key")):
            lines.append(f"{where}: {TEXT['read_again'][language].format(old=chat.who(old, language)).strip()}")
        lines += chat.recheck(profile, tool, rows, own, current)
        return {"rows": rows, "own": own, "current": dict(current), "lines": lines}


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
