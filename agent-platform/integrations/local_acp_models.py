"""Model choice in the chat's ACP sessions, the same for every agent (outside the roadmap: a proposal;
docs/local-tasks.md, section 11; the owner's request of 2026-11-26). local_antigravity's sessions use it; what each
agent offers is its own definition (local_antigravity.Agent: `list_models`, `model_flag`).

- **Where the models come from, in this order.** The session's own ACP list: its model option, else `models`, else
  the version's `_meta.modelState` (a list the session sends just after it opened, as Qoder's does once its catalog is
  read, is waited for a moment). With none, the agent's official CLI list (`qoder --list-models`, `qodercn
  --list-models`), run with the same file its detection found and read here (read_listing). With neither, what the
  session answers with is said. No model name is written anywhere: each is the tool's own.
- **How a choice reaches the tool.** A model the session lists is set through ACP (session/set_config_option, else
  the older session/set_model) in the same session. One only the CLI lists is given with the CLI's own start flag
  (`--model`) only when the installed version's own help names it: the CLI is started again with it (a new session:
  said before, and the user's word asked when messages were sent), and the choice is taken only when the session then
  reports it as its model (same). Else it is said, and no other model is chosen for the user: Auto is never switched
  to by itself.
- **Three states, shown apart** (Choice, state_lines): listed (by the session, by the CLI's own list, or by none),
  passed to the tool (set and reported back, given at start and reported back, sent and not reported back, nothing to
  pass, or nothing passed), and a real request (not sent yet, accepted, not accepted).
- **A refused request is shown once** (refusal). Qoder sends its error as an "[Error] ..." text and then as the error
  answer: the session holds such a text back and shows one block: the HTTP status (Qoder gives it as the error's
  code, and in its words: "failed (403)"), the provider's own words, the pricing page it names (pricingUrl) and its
  reason only when it reports one ("not reported" otherwise: nothing is guessed about a plan or a quota). Nothing is
  sent again.
- **A plan notice is no answer** (plan_notice; the owner's request of 2026-11-27). Cursor answered the owner's "hi"
  with nothing but "Upgrade your plan to continue" as a normal turn (stop reason end_turn, no token counts). A reply
  that is one of its agent's own notices (Agent.plan_notices, as a real session gave it) and nothing else, letter case,
  spaces and a closing full stop aside, is a plan block: its words kept as they came, their meaning and the next step
  said in the user's language, no answer counted, tokens and cost "not reported", nothing sent again. A reply that
  says more (one that quotes the notice to explain it) is an answer.
- **What is known of a model is four things, shown apart** (state_lines): whether a catalog lists it (the session's,
  the CLI's, or none), what this account may use (no agent here reports it over ACP: "not reported", with where the
  provider's own screen shows it when the agent has one, Agent.model_screen), whether the ACP session took the choice,
  and how a real request with it went. What one account's screen shows is never said of another.

Standard library only.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from integrations.local_accounts import printable

# A value that may reach a command line through a launcher (npm's .cmd, Qoder's cmd.exe → PowerShell dispatcher), as
# one argument (quoted when it holds a space): letters of any script, digits, spaces and . _ : / @ + - only, nothing
# cmd.exe or PowerShell reads (no quote, & | < > ^ % ! ( ) ; , = $ `); any other is listed but not given.
SAFE = re.compile(r"^\w(?:[\w.:/@+-]| (?! ))*$")
SAFE_LONGEST = 128


def safe_value(value: str) -> bool:
    """Whether `value` may be given on a CLI's command line (SAFE, at most SAFE_LONGEST characters)."""
    return len(value) <= SAFE_LONGEST and SAFE.match(value) is not None
# A list's header line (Qoder CLI 1.1.99 prints "MODEL" first), and its words for a line that is no model.
HEADERS = {"model", "models", "name", "id", "available models", "available models:"}
NOT_MODELS = ("warning:", "error:", "note:", "tip:", "hint:")
CUSTOM = re.compile(r"^(?P<name>.*\S)\s+\((?P<key>[^()]+)\)$")       # "<name> (<id>)": a Custom model, by its id
MARK = re.compile(r"\s*\((?:default|current)\)$", re.I)
STATUS = re.compile(r"\((\d{3})\)|\b(?:HTTP|status)[ :]+(\d{3})\b", re.I)
PRICING = ("pricingurl", "pricing_url")
REASONS = ("reason", "message", "detail", "error_description", "msg")
URL = re.compile(r"^https?://[^\s\"'<>]{1,300}$")
ERROR_MARK = "[Error]"                                              # how Qoder's text says a turn failed
PLAN = "plan"                                                       # Choice.request after a plan block

TEXT: dict[str, dict[str, str]] = {
    # Where the models come from.
    "list_waiting": {"en": "waiting for {program}'s model list for this session (up to {seconds} s; no model call)…",
                     "tr": "{program} programının bu oturum için model listesi bekleniyor (en çok {seconds} sn; model "
                           "çağrısı yok)…",
                     "ru": "ожидание списка моделей {program} для этой сессии (до {seconds} с; без вызова модели)…"},
    "cli_listing": {"en": "this session reports no model list; reading {command}, the CLI's own list (no model call)…",
                    "tr": "bu oturum model listesi bildirmiyor; CLI'ın kendi listesi okunuyor: {command} (model "
                          "çağrısı yok)…",
                    "ru": "эта сессия не сообщает список моделей; читается собственный список CLI: {command} (без "
                          "вызова модели)…"},
    "cli_list_failed": {"en": "! {command} gave no list: {why}", "tr": "! {command} liste vermedi: {why}",
                        "ru": "! {command} не дал списка: {why}"},
    "cli_listed_none": {"en": "{command} lists no model: {said}", "tr": "{command} hiç model listelemiyor: {said}",
                        "ru": "{command} не перечисляет ни одной модели: {said}"},
    "exit_said": {"en": "exit code {code} — {said}", "tr": "çıkış kodu {code} — {said}",
                  "ru": "код выхода {code} — {said}"},
    "nothing_said": {"en": "it printed nothing", "tr": "hiçbir şey yazmadı", "ru": "ничего не напечатал"},
    "models_title_cli": {"en": "{agent_name} · {agent}: which model? (the list of {command})",
                         "tr": "{agent_name} · {agent}: hangi model? ({command} listesi)",
                         "ru": "{agent_name} · {agent}: какая модель? (список {command})"},
    "custom_id": {"en": "given by its id: {value}", "tr": "kimliğiyle verilir: {value}",
                  "ru": "передаётся по id: {value}"},
    "unsafe": {"en": "its name cannot be given on a command line safely", "tr": "adı komut satırına güvenle verilemez",
               "ru": "её имя нельзя безопасно передать в командной строке"},
    "no_model_list": {"en": "{program} lists no model for this session; its own current model, as it reports it: "
                            "{current}",
                      "tr": "{program} bu oturum için model listelemiyor; kendi şu anki modeli, bildirdiğine göre: "
                            "{current}",
                      "ru": "{program} не перечисляет моделей для этой сессии; его текущая модель, по его данным: "
                            "{current}"},
    "models_title_own": {"en": "{agent_name} · {agent}: which model? ({program} lists none: only its current model)",
                         "tr": "{agent_name} · {agent}: hangi model? ({program} liste vermiyor: yalnız şu anki "
                               "modeli)",
                         "ru": "{agent_name} · {agent}: какая модель? ({program} не даёт списка: только текущая "
                               "модель)"},
    "own_model": {"en": "{program}'s own current model, as it reports it",
                  "tr": "{program} programının kendi şu anki modeli, bildirdiğine göre",
                  "ru": "собственная текущая модель {program}, по его данным"},
    # With no list anywhere: what could be read, and where the agent's own model screen is (Agent.model_screen).
    "read_head": {"en": "what could be read here (no model call):", "tr": "burada okunabilenler (model çağrısı yok):",
                  "ru": "что удалось прочитать здесь (без вызова модели):"},
    "read_acp": {"en": "  the ACP session: no model list; its current model, as it reports it: {current}",
                 "tr": "  ACP oturumu: model listesi yok; bildirdiği şu anki model: {current}",
                 "ru": "  сессия ACP: списка моделей нет; её текущая модель, по её данным: {current}"},
    "read_cli_none": {"en": "no model listed (exit code 0){said}", "tr": "hiç model listelenmedi (çıkış kodu 0){said}",
                      "ru": "моделей не перечислено (код выхода 0){said}"},
    "read_cli_failed": {"en": "gave no list ({why})", "tr": "liste vermedi ({why})", "ru": "списка не дал ({why})"},
    "read_account": {"en": "  this account's plan and credits: not reported by {program} (unknown)",
                     "tr": "  bu hesabın planı ve kredisi: {program} bildirmiyor (bilinmiyor)",
                     "ru": "  тариф и кредиты этого аккаунта: {program} не сообщает (неизвестно)"},
    "screen_head": {"en": "{agent_name}'s own model screen shows the models, plan and credits of the account signed in "
                          "there:",
                    "tr": "{agent_name} programının kendi model ekranı, orada giriş yapılmış hesabın modellerini, "
                          "planını ve kredisini gösterir:",
                    "ru": "Собственный экран моделей {agent_name} показывает модели, тариф и кредиты аккаунта, "
                          "вошедшего там:"},
    "screen_open": {"en": "  1. open a new PowerShell window and type: {program}",
                    "tr": "  1. yeni bir PowerShell penceresi açın ve yazın: {program}",
                    "ru": "  1. откройте новое окно PowerShell и введите: {program}"},
    "screen_model": {"en": "  2. in the screen {program} opens there, type: {screen}",
                     "tr": "  2. {program} programının orada açtığı ekranda yazın: {screen}",
                     "ru": "  2. на экране, который там откроет {program}, введите: {screen}"},
    "screen_leave": {"en": "  3. to leave {program}'s screen, type: {leave}",
                     "tr": "  3. {program} ekranından çıkmak için yazın: {leave}",
                     "ru": "  3. чтобы выйти с экрана {program}, введите: {leave}"},
    "screen_note": {"en": "  This chat cannot read that screen; what it shows holds for that account only, never for "
                          "another. {screen} typed here, at {prompt}, opens this chat's own menu.",
                    "tr": "  Bu sohbet o ekranı okuyamaz; orada görünen yalnız o hesap içindir, başka hiçbir hesap "
                          "için değil. Burada, {prompt} satırında yazılan {screen} bu sohbetin kendi menüsünü açar.",
                    "ru": "  Этот чат не может прочитать тот экран; то, что он показывает, относится только к тому "
                          "аккаунту, не к другому. {screen}, введённый здесь, в строке {prompt}, открывает "
                          "собственное меню этого чата."},
    # How a choice reaches the tool.
    "cannot_pass": {"en": "! {name} cannot be passed to {program}: this session does not list it, and {why}; nothing "
                          "was started again",
                    "tr": "! {name} {program} programına iletilemez: bu oturum onu listelemiyor ve {why}; hiçbir şey "
                          "yeniden başlatılmadı",
                    "ru": "! {name} нельзя передать {program}: эта сессия её не перечисляет, и {why}; ничего не "
                          "перезапускалось"},
    "no_flag": {"en": "{program} has no start flag for a model here", "tr": "{program} için burada model bayrağı yok",
                "ru": "у {program} здесь нет флага запуска для модели"},
    "help_lacks": {"en": "the installed {program}'s help ({command}) does not name {flag}",
                   "tr": "kurulu {program} sürümünün yardımı ({command}) {flag} bayrağını anmıyor",
                   "ru": "справка установленного {program} ({command}) не называет {flag}"},
    "model_restarting": {"en": "starting {program} again with {flag} {value} (the CLI's own start flag)…",
                         "tr": "{program} {flag} {value} ile yeniden başlatılıyor (CLI'ın kendi başlangıç bayrağı)…",
                         "ru": "повторный запуск {program} с {flag} {value} (собственный флаг запуска CLI)…"},
    "flag_not_taken": {"en": "! {program}, started with {flag} {value}, reports {current} as the session's model: not "
                             "taken; no other model is chosen for you",
                       "tr": "! {flag} {value} ile başlatılan {program} oturumun modeli olarak {current} bildiriyor: "
                             "alınmadı; sizin yerinize başka model seçilmez",
                       "ru": "! {program}, запущенный с {flag} {value}, сообщает {current} как модель сессии: не "
                             "принято; другая модель за вас не выбирается"},
    "unchosen_closed": {"en": "nothing was sent: the session would answer with a model you did not choose ({current}); "
                              "it is closed",
                        "tr": "hiçbir şey gönderilmedi: oturum seçmediğiniz bir modelle ({current}) yanıtlayacaktı; "
                              "kapatıldı",
                        "ru": "ничего не отправлено: сессия отвечала бы моделью, которую вы не выбирали ({current}); "
                              "она закрыта"},
    "new_session_word": {"en": "this needs a new {agent_name} session: {program} is started again with {flags}; its "
                               "earlier {count} message(s) stay in this chat's local history only, and {program} will "
                               "not see them. Start the new session? (yes / no)",
                         "tr": "bunun için yeni bir {agent_name} oturumu gerekiyor: {program} {flags} ile yeniden "
                               "başlatılır; önceki {count} mesajı yalnız bu sohbetin yerel geçmişinde kalır ve "
                               "{program} bunları görmez. Yeni oturum başlatılsın mı? (evet / hayır)",
                         "ru": "для этого нужна новая сессия {agent_name}: {program} перезапускается с {flags}; "
                               "прежние сообщения ({count}) остаются только в локальной истории чата, и {program} их "
                               "не увидит. Начать новую сессию? (да / нет)"},
    "flags_default": {"en": "its own effort setting (no {flag})", "tr": "kendi effort ayarı ({flag} olmadan)",
                      "ru": "собственной настройкой effort (без {flag})"},
    # The four things known of a model, shown apart.
    "state_now": {"en": "now: {name}", "tr": "şu an: {name}", "ru": "сейчас: {name}"},
    "state_listed": {"en": "  in a catalog: {how}", "tr": "  katalogda: {how}", "ru": "  в каталоге: {how}"},
    "state_account": {"en": "  allowed on this account: {how}", "tr": "  bu hesapta kullanım hakkı: {how}",
                      "ru": "  доступна на этом аккаунте: {how}"},
    "account_unknown": {"en": "not reported by {program} (unknown)", "tr": "{program} bildirmiyor (bilinmiyor)",
                        "ru": "{program} не сообщает (неизвестно)"},
    "account_screen": {"en": "not reported by {program} (unknown); {program}'s own {screen} screen shows it for the "
                             "account signed in there",
                       "tr": "{program} bildirmiyor (bilinmiyor); orada giriş yapılmış hesap için {program} "
                             "programının kendi {screen} ekranı gösterir",
                       "ru": "{program} не сообщает (неизвестно); собственный экран {screen} программы {program} "
                             "показывает это для аккаунта, вошедшего там"},
    "state_passed": {"en": "  the choice in the ACP session: {how}", "tr": "  ACP oturumundaki seçim: {how}",
                     "ru": "  выбор в сессии ACP: {how}"},
    "state_request": {"en": "  real request: {how}", "tr": "  gerçek istek: {how}", "ru": "  настоящий запрос: {how}"},
    "listed_acp": {"en": "yes — in the list this ACP session reports",
                   "tr": "evet — bu ACP oturumunun bildirdiği listede",
                   "ru": "да — в списке, который сообщает эта сессия ACP"},
    "listed_cli": {"en": "yes — by {command} (the CLI's own list; this session reported none)",
                   "tr": "evet — {command} ile (CLI'ın kendi listesi; bu oturum liste bildirmedi)",
                   "ru": "да — через {command} (собственный список CLI; эта сессия списка не сообщила)"},
    "listed_none": {"en": "no list — {program} reports it as the session's current model",
                    "tr": "liste yok — {program} bunu oturumun şu anki modeli olarak bildiriyor",
                    "ru": "списка нет — {program} сообщает её как текущую модель сессии"},
    "passed_config": {"en": "yes — {given}; {program} reports it back as the session's model",
                      "tr": "evet — {given}; {program} bunu oturumun modeli olarak geri bildiriyor",
                      "ru": "да — {given}; {program} сообщает её как модель сессии"},
    "passed_sent": {"en": "sent — {given}; not refused, but {program} does not report it back",
                    "tr": "gönderildi — {given}; reddedilmedi ama {program} geri bildirmiyor",
                    "ru": "отправлено — {given}; не отклонено, но {program} не сообщает её обратно"},
    "passed_flag": {"en": "yes — at start, {given}; {program} reports it back as the session's model",
                    "tr": "evet — başlarken, {given}; {program} bunu oturumun modeli olarak geri bildiriyor",
                    "ru": "да — при запуске, {given}; {program} сообщает её как модель сессии"},
    "passed_current": {"en": "nothing to pass — {program} already reports it as the session's model",
                       "tr": "iletilecek bir şey yok — {program} zaten oturumun modeli olarak bildiriyor",
                       "ru": "передавать нечего — {program} уже сообщает её как модель сессии"},
    "passed_own": {"en": "nothing passed — {program}'s own current model",
                   "tr": "hiçbir şey iletilmedi — {program} programının kendi şu anki modeli",
                   "ru": "ничего не передано — собственная текущая модель {program}"},
    "request_none": {"en": "not sent yet", "tr": "henüz gönderilmedi", "ru": "ещё не отправлен"},
    "request_ok": {"en": "accepted — {program} answered", "tr": "kabul edildi — {program} yanıtladı",
                   "ru": "принят — {program} ответил"},
    "request_no": {"en": "not accepted — {program} refused it", "tr": "kabul edilmedi — {program} reddetti",
                   "ru": "не принят — {program} отклонил его"},
    "request_plan": {"en": "not accepted — plan block: {program} asked for a plan upgrade",
                     "tr": "kabul edilmedi — plan engeli: {program} planın yükseltilmesini istedi",
                     "ru": "не принят — ограничение тарифа: {program} попросил повысить тариф"},
    "request_line": {"en": "  real request with {name}: {how}", "tr": "  {name} ile gerçek istek: {how}",
                     "ru": "  настоящий запрос с {name}: {how}"},
    # A refused request, shown once.
    "refused": {"en": "! {agent_name} did not accept the request with {model}: HTTP {status} — {said}",
                "tr": "! {agent_name}, {model} ile gönderilen isteği kabul etmedi: HTTP {status} — {said}",
                "ru": "! {agent_name} не принял запрос с {model}: HTTP {status} — {said}"},
    "refused_code": {"en": "  error code, as {program} reports it: {code}",
                     "tr": "  hata kodu, {program} programının bildirdiği: {code}",
                     "ru": "  код ошибки, как сообщает {program}: {code}"},
    "refused_pricing": {"en": "  pricing page {program} named: {url}",
                        "tr": "  {program} programının verdiği fiyat sayfası: {url}",
                        "ru": "  страница цен, которую назвал {program}: {url}"},
    "refused_reason": {"en": "  reason, as {program} reports it: {reason}",
                       "tr": "  neden ({program} programının bildirdiği): {reason}",
                       "ru": "  причина, как её сообщает {program}: {reason}"},
    "refused_no_reason": {"en": "  reason: not reported by {program}", "tr": "  neden: {program} bildirmedi",
                          "ru": "  причина: {program} не сообщил"},
    "refused_after": {"en": "  nothing is sent again and no other model is chosen for you; /models chooses another",
                      "tr": "  hiçbir şey yeniden gönderilmez ve sizin yerinize başka model seçilmez; başkasını "
                            "/models ile seçebilirsiniz",
                      "ru": "  ничего не отправляется повторно, и другая модель за вас не выбирается; другую "
                            "выберите через /models"},
    # A plan notice instead of an answer, shown once: the provider's words first, then what they mean here.
    "plan_block": {"en": "! plan block — {agent_name} did not answer with {model}: its whole reply was \"{said}\"",
                   "tr": "! plan engeli — {agent_name}, {model} ile yanıt vermedi: yanıtın tamamı \"{said}\" idi",
                   "ru": "! ограничение тарифа — {agent_name} не ответил с {model}: весь его ответ был \"{said}\""},
    "plan_meaning": {"en": "  meaning: {agent_name} asks for a plan upgrade before it answers this request on this "
                           "account; this is no answer",
                     "tr": "  anlamı: {agent_name} bu hesapta bu isteği yanıtlamadan önce planın yükseltilmesini "
                           "istiyor; bu bir yanıt değil",
                     "ru": "  значение: {agent_name} просит повысить тариф, прежде чем ответить на этот запрос для "
                           "этого аккаунта; это не ответ"},
    "plan_unknown": {"en": "  tokens and cost: not reported by {program} (unknown)",
                     "tr": "  token ve maliyet: {program} bildirmedi (bilinmiyor)",
                     "ru": "  токены и стоимость: {program} не сообщил (неизвестно)"},
    "plan_after": {"en": "  nothing is sent again; /models chooses another model, or check your {agent_name} plan on "
                         "its own site",
                   "tr": "  hiçbir şey yeniden gönderilmez; /models ile başka bir model seçebilir ya da {agent_name} "
                         "planınıza kendi sitesinde bakabilirsiniz",
                   "ru": "  ничего не отправляется повторно; выберите другую модель через /models или проверьте "
                         "тариф {agent_name} на его сайте"},
}


def short(value: Any, limit: int = 200) -> str:
    found = " ".join(printable(value).split())
    return found if len(found) <= limit else found[:limit - 1] + "…"


# --- the CLI's own list -----------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Row:
    """A model the CLI lists: the value its start flag takes (a Custom model's id, else its name), its name as listed,
    and whether that value may reach a command line (SAFE)."""
    value: str
    name: str
    safe: bool


@dataclass(frozen=True)
class Listing:
    """What the CLI's list gave: its models (only when it ended with exit code 0), its exit code (None: it did not run
    or end) and, when it listed none, what it said instead, short."""
    rows: tuple[Row, ...]
    code: int | None
    said: str


def json_rows(text: str) -> list[tuple[str, str]] | None:
    """A list printed as JSON (a list, or {"models": [...]}): each a name, or a mapping's id and name."""
    try:
        found = json.loads(text)
    except ValueError:
        return None
    if isinstance(found, Mapping):
        found = found.get("models")
    if not isinstance(found, list):
        return None
    rows = []
    for item in found:
        if isinstance(item, str):
            rows.append((item, item))
        elif isinstance(item, Mapping):
            value = next((item[key] for key in ("modelId", "id", "key", "value") if isinstance(item.get(key), str)),
                         None)
            name = next((item[key] for key in ("displayName", "name") if isinstance(item.get(key), str)), value)
            if value:
                rows.append((value, str(name)))
    return rows


def read_listing(code: int | None, stdout: str, stderr: str) -> Listing:
    """An agent's CLI list (`qoder --list-models`), read: JSON when it prints JSON, else one model a line (Qoder CLI
    1.1.99: "MODEL", then each Default or New model by its name, a Custom one as "<name> (<its id>)"; its `--model`
    takes "model name" for the first and "modelID" for the second, in its own help). A header, a warning and markers
    are no model; a "(default)" mark is left out. Only a list that ended with exit code 0 counts."""
    found: list[tuple[str, str]] = []
    if code == 0:
        parsed = json_rows(stdout.strip()) if stdout.strip()[:1] in ("[", "{") else None
        if parsed is not None:
            found = parsed
        else:
            for raw in stdout.splitlines():
                line = MARK.sub("", raw.strip().lstrip("*•●▸>✓").strip())
                if not line or line.casefold() in HEADERS or line.casefold().startswith(NOT_MODELS):
                    continue
                match = CUSTOM.match(line)
                found.append((match["key"].strip(), match["name"]) if match else (line, line))
    rows: list[Row] = []
    for value, name in found:
        if value and value not in [row.value for row in rows]:
            rows.append(Row(value, name, safe_value(value)))
    said = "" if rows else short(" ".join(part.strip() for part in (stderr, stdout) if part.strip()))
    return Listing(tuple(rows), code, said)


# --- whether two names are one model ----------------------------------------------------------------------------------
def plain(text: str) -> str:
    """A model's name or id as it is compared: letter case, a "models/" path and a "(default)" mark aside."""
    return MARK.sub("", str(text).strip()).casefold().rsplit("/", 1)[-1]


def same(value: str, name: str, reported: tuple[str, str] | None) -> bool:
    """Whether the model the session reports (its id and name) is the one chosen (its value and name)."""
    if reported is None:
        return False
    return bool({plain(value), plain(name)} & {plain(reported[0]), plain(reported[1])})


# --- what is known of a model -----------------------------------------------------------------------------------------
@dataclass
class Choice:
    """The model in effect and what is known of it: `listed` ("acp", "cli", or None: no list held it), `passed` (how it
    reached the tool: "config" set and reported back, "set_model" sent and not reported back, "flag" given at start and
    reported back, "current" nothing to pass, "own" nothing passed), `given` (the method or flag, as recorded) and
    `request` (None: no real request yet; True: one was answered; False: one was refused; PLAN: a plan block)."""
    value: str
    name: str
    listed: str | None
    passed: str
    given: str | None = None
    request: bool | str | None = None


def state_lines(say: Callable[..., str], choice: Choice, command: str, screen: str | None = None) -> list[str]:
    """The four things known, one line each, in the user's language (`say`: the session's own lines, with its names):
    a catalog, this account (`screen`: the agent's own model screen, when it has one), the ACP session, a real
    request."""
    listed = {"acp": "listed_acp", "cli": "listed_cli"}.get(str(choice.listed), "listed_none")
    passed = {"config": "passed_config", "set_model": "passed_sent", "flag": "passed_flag",
              "current": "passed_current"}.get(choice.passed, "passed_own")
    request = ("request_none" if choice.request is None else "request_plan" if choice.request == PLAN else
               "request_ok" if choice.request else "request_no")
    account = say("account_screen", screen=screen) if screen else say("account_unknown")
    return [say("state_listed", how=say(listed, command=command)), say("state_account", how=account),
            say("state_passed", how=say(passed, given=printable(choice.given or ""))),
            say("state_request", how=say(request))]


# --- a plan notice ----------------------------------------------------------------------------------------------------
def plan_notice(notices: tuple[str, ...], text: str) -> str | None:
    """The agent's own notice (one of `notices`) when the whole reply `text` is that notice and nothing else (letter
    case, spaces and a closing full stop aside); None for any other reply, one that quotes it included."""
    said = " ".join(text.split()).rstrip(".").strip().casefold()
    return next((notice for notice in notices if said and said == " ".join(notice.split()).rstrip(".").casefold()),
                None)


# --- a refused request ------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Refusal:
    """A refused request as the provider reported it: its HTTP status (None: none reported), its own words without the
    JSON they carry, the pricing page it named and its reason (None: none reported); the error's own code, apart (it
    need not be the HTTP status: Qoder answered the owner's real request of 2026-11-26 with 500 for "failed (403)")."""
    status: int | None
    said: str
    pricing: str | None
    reason: str | None
    code: int | None = None


def embedded(text: str) -> list[Mapping[str, Any]]:
    """The JSON objects written into a provider's words (Qoder: `... failed (403): {"pricingUrl":"..."}`)."""
    found: list[Mapping[str, Any]] = []
    decoder, at = json.JSONDecoder(), text.find("{")
    while at != -1:
        try:
            value, end = decoder.raw_decode(text, at)
        except ValueError:
            at = text.find("{", at + 1)
            continue
        if isinstance(value, Mapping):
            found.append(value)
        at = text.find("{", end)
    return found


def field(found: Any, names: tuple[str, ...]) -> Any:
    """The first value under one of `names` (letter case aside) in a mapping, or in any mapping or list in it."""
    if isinstance(found, Mapping):
        for key, value in found.items():
            if str(key).casefold() in names:
                return value
        found = list(found.values())
    for item in found if isinstance(found, list) else []:
        if isinstance(item, (Mapping, list)):
            value = field(item, names)
            if value is not None:
                return value
    return None


def is_status(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 400 <= value <= 599


def refusal(code: Any, message: str, data: Any = None, held: str = "") -> Refusal:
    """A refused request: the HTTP status its words or data name ("failed (403)"), else the error's code when it is
    one, the error's own code kept apart; the words without their JSON; pricingUrl in its data or that JSON (an
    http(s) address only); and a reason only when one is reported there (else None: nothing is guessed)."""
    words = (message or held.removeprefix(ERROR_MARK)).strip()
    places = [data, *embedded(words), *embedded(held)]
    match = STATUS.search(words)
    number = int(match[1] or match[2]) if match else field(data, ("status", "statuscode", "httpstatus"))
    status = number if is_status(number) else code if is_status(code) else None
    pricing = next((value for value in (field(place, PRICING) for place in places)
                    if isinstance(value, str) and URL.match(value.strip())), None)
    reason = next((value for value in (field(place, REASONS) for place in places[1:] + places[:1])
                   if isinstance(value, str) and value.strip() and value.strip() != words), None)
    cut = words.find("{")
    said = words[:cut].rstrip(" :") if cut != -1 and embedded(words[cut:]) else words
    return Refusal(status, short(said, 300), pricing.strip() if pricing else None,
                   short(reason, 300) if reason else None,
                   code if isinstance(code, int) and not isinstance(code, bool) else None)
