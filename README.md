[English](README.md) | [Türkçe](README.tr.md) | [Русский](README.ru.md)

# agent-platform-local 0.2.0rc6 (beta)

## Quick start

1. Unzip `agent-platform-local-0.2.0rc6.zip` anywhere (Downloads is fine).
2. In the unzipped folder, double-click **`Install.cmd`** and choose your language. Windows may ask whether to run
   the file: choose *Run*. It needs **Python 3.14** and the internet once; if Python is missing, it says how to get it.
3. In any folder: Explorer → right-click → **Open in Terminal**, then type:

   ```text
   PowerShell> ap chat
   you> /models
   ```

   Choose a provider → **Sign in** (the provider's own sign-in) → a model → **Chat**. Your first question typed at
   `you>` is the first real model request; nothing is sent before it.

In this guide `PowerShell>` is what you type in the terminal, `you>` what you type in the chat, and `grok>`,
`antigravity>`, `qoder>` … what you type in a provider's own direct chat. Commands, file names and model ids are
typed exactly as shown.

## What it is

`ap` is a chat in your terminal that works with **your own** AI accounts through each provider's official command
line program (CLI): Claude Code, Codex, OpenCode, Antigravity, Grok Build, Kimi Code, Qoder, Qwen Code, Cursor and
MiniMax Code. Ask questions about the folder you are in, or start a **task**: a writer model changes a copy of your
project, the tests run in a Docker sandbox, a reviewer model checks the change, and you take the result in yourself.
It never uses a paid route by itself and never writes your project folder. This is a beta: its author tested it on one
Windows 11 computer; you are among the first to try it.

## How do I install it?

| Needed | For | How |
|---|---|---|
| Windows 10 or 11 | everything | tested on Windows 11 only |
| Python 3.14 | install, and running `ap` (it stays installed) | `winget install Python.Python.3.14`, or python.org (64-bit; tick "Add python.exe to PATH") |
| Internet, once | the install (pip downloads the pinned packages from PyPI) | — |
| The CLI of each provider you want | talking to that provider | `/models` → the provider → *Setup help* shows its official install command |
| Git | tasks (`/task`) only | `winget install Git.Git` |
| Docker Desktop, running | tasks (`/task`) only: the tests run in its sandbox | docker.com, then start it |

**Only chatting:** run `Install.cmd`, install the CLI of one provider, done. **Tasks too:** also Git and Docker
Desktop, a project folder that is a git repository with at least one commit, and Claude Code or OpenCode as writer
and reviewer (the other providers chat only).

`Install.cmd` copies the release to `%LOCALAPPDATA%\agent-platform-local\app\0.2.0rc6`, makes its own Python
environment there, installs the pinned packages and local-ai-accounts 0.4.10 from the zip, runs the install's own
check, and writes the `ap` command (a launcher in `%LOCALAPPDATA%\agent-platform-local\bin`, added to your user PATH).
No administrator rights, no provider account, no model call. After it the unzipped folder is no longer needed. Step by
step, updating and removing: [INSTALL.md](INSTALL.md).

## How do I get the first answer?

From an empty folder, with Claude Code as the example (any provider of the table below works the same way):

```text
PowerShell> mkdir "$HOME\ap-try"; cd "$HOME\ap-try"
PowerShell> ap chat
you> /models
```

1. Choose **Claude Code**. Not installed yet? Its row says so: press Enter → *Setup help* → *Copy the install
   command*; run it in a second terminal (`PowerShell> irm https://claude.ai/install.ps1 | iex`), then choose
   *Re-check*.
2. Choose **Sign in**: Claude Code's own sign-in starts and opens your browser (its address also stays on the screen
   to copy). Sign in with your Claude account; the chat checks again and shows that account's models.
3. Claude Code, OpenCode Zen: once per account, your paid-usage statement. `you> /statement` shows the two commands;
   check the setting it names on the provider's site (for Claude: Settings → Usage, extra usage off), then run the
   second command in PowerShell. Without it nothing is asked on that account.
4. Choose a model (for example `opus`), then **Chat**, then an effort level if the model lists levels (*Default*
   always works).
5. Ask:

   ```text
   you> What is in this folder?
   ```

   **This line sends the first real model request.** Under the answer: the model that answered, the tokens and the
   time.

Direct chat providers (Antigravity, Grok Build, Kimi, Qoder, Qwen, Cursor, MiniMax) are chosen the same way. For all
of them but Antigravity the chat asks once per session, before the first message, whether extra credits could be spent
on that account (only *yes* goes on; check the provider's own usage page first). Then the prompt changes to the
provider's own (`grok>` …).

## What do the chat, the writer and the reviewer do?

One example, in a project that is a git repository with a commit (Git and Docker Desktop installed and running):

```text
PowerShell> cd C:\work\calc-example
PowerShell> ap chat
you> /models            → Claude Code → sonnet → Writer;  then /models → OpenCode → a free model → Reviewer
you> What does add() do?
   (an answer; nothing is changed)
you> /task Make add() return the sum; the tests must pass.
  · task t20261127-1530-ab12: preparing a copy of your last commit
  · writing the change (claude:sonnet)…
  · running the tests…
  · tests passed
  · reviewing (opencode:opencode/…)…
  · review: approved
→ completed. "result" shows the change and how to take it in; "usage" what it used.
you> /result
```

- **Chat** answers questions and changes nothing.
- **Writer** makes the change in a copy of your last commit (never in your folder), with the platform's own tools;
  a step that needs your approval stops the task: `you> /approve` (optionally `/approve only calc.py`) or
  `you> /reject why`.
- **Tests** run in the Docker sandbox; **Reviewer** judges the change and the test result. A task is *completed* only
  when the last tests passed and the last review approved, on the same state.
- **`/result`** lists the changed files and prints the git commands that bring the change into your folder; you run
  them yourself.
- **`/review codex [instruction]`** asks Codex for an opinion on the tested change, by hand; Codex never writes or
  reviews a task.

In a **direct chat** (Antigravity, Grok Build, Kimi, Qoder, Qwen, Cursor, MiniMax) the provider's own CLI does the
work: only what you type goes to it, its answers and permission questions show in the chat, and you decide each
permission. There is no task, writer or reviewer there. `/models` typed there opens the local menu (nothing is sent);
`/end` returns to `you>`.

## Which provider supports what?

The items of `/models`, in its order. *Real* = a real answer was received in the author's tests (2026-11); *fake CLI
only* = tested only with a stand-in program; *plan/quota block* = the real request was refused or answered only with a
plan notice on the tested account (another account or plan may differ).

| `/models` item | CLI | Sign-in | Roles | Checked |
|---|---|---|---|---|
| Codex | `codex` | `codex login` (browser) | chat (asks your permission for each question); `/review codex` | real (chat) |
| Claude Code | `claude` | `claude auth login --claudeai` (browser) | chat, writer, reviewer | real (all three) |
| OpenCode | `opencode` | none for its free models; `opencode providers login` (its own screen) | chat, writer, reviewer | real (chat); as reviewer its free models' limit stopped the calls (quota block) |
| Antigravity chat | `agy` | `agy acp --login` (Google; its own screen) | direct chat | real |
| Grok Build | `grok` | grok.com sign-in at its first run (its own screen) | direct chat | real |
| Kimi Code | `kimi` | `/login` inside `kimi` | direct chat | fake CLI only |
| Qoder Global | `qoder` | `qoder login` (browser) | direct chat | plan/quota block (HTTP 403 with a pricing page) |
| Qoder CN | `qodercn` | `qodercn login` (browser) | direct chat | fake CLI only |
| Qwen Code | `qwen` | `/auth` inside `qwen` | direct chat | fake CLI only |
| Cursor | `cursor-agent` | `cursor-agent login` | direct chat | plan block ("Upgrade your plan to continue") |
| MiniMax Code | `mcode` | `mcode login` | direct chat | fake CLI only |

**Qoder Global and Qoder CN** are two separate services with their own programs (`qoder`, `qodercn`), accounts and
sessions; nothing is shared between them. When Qoder's list is empty here, the chat says exactly what it could read
and that Qoder's own model screen shows the models, plan and credits: in a new terminal `PowerShell> qoder`, then
`/model` in Qoder's screen, `/exit` to leave (what it shows holds for that account only). **Codex** only answers chat
questions, each after your permission, and gives an opinion with `/review codex`; it never writes or reviews a task.
The last item, *Sign in to a provider…* (also `/connect`), runs any provider's own sign-in.

## How do I read the usage?

`/usage` is a short summary; `/usage details` shows each message once. From the records, with no model call:

```text
you> /usage details
  #12  2026-11-27 15:30  chat · claude:sonnet → claude-sonnet-5
    tokens: input 8,151 · output 24 · cache read 6,275 · cache write 1,200 · model requests 1 · calls 1
    took 12.5 s · end-to-end output tokens/s = 24 / 12.5 s = 1.9
    effort: chosen Default · given nothing (the tool's own setting)
  #14  2026-11-27 15:32  Antigravity chat · Gemini 4 Neon
    tokens: input 9,572 · output 31 · thinking 28 · cache read 0 · total 9,603
```

- `claude:sonnet → claude-sonnet-5`: the model you chose → the model that answered, as the tool reported it.
- *effort*: what you chose and what was given to the tool; no tool here reports back what the model did with it.
- *took*: from the moment you sent the message to the whole answer on the screen; *tokens/s* = output tokens / those
  seconds. *model requests*: one message may make several.
- *input / output / cache read / cache write*: as the provider reported them. **`0` is a real zero the provider
  reported; "not reported" means it said nothing**: an unknown is never shown as 0. A plan block or a refusal counts
  no answer and leaves its tokens and cost unknown.

## How do I continue?

- **The same folder:** `ap chat` there again opens its chat where it was (the last answer is shown); a task never
  moves on by itself.
- **A subfolder** has its own chat: `C:\work\proje` and `C:\work\proje\test` are two chats.
- **Local history:** `/history` lists the messages, `/history 3` shows one whole.
- **The provider's session:** the header says whether the provider's own session goes on, or only the local history
  was restored (the provider does not see the earlier messages then). A direct chat never sends old messages by
  itself.
- **Another model takes a task over:** when a task stopped (a used-up quota, for example):

  ```text
  → paused: You've hit your session limit
    meaning: the provider did not complete this call (its own words above); once its quota is back, or with another model (/select), say continue
  you> /select writer opencode:opencode/<a free model>
  → in this task the writer is now opencode:opencode/<a free model> (profile default) from its next call; …
  you> /continue
  → handover: the new writer's first request carries this task's brief (made from its record; no extra model call)
  ```

  The brief holds the goal, your approvals in full (a pause still waiting stays waiting), the work and the change so
  far, the tests, the reviewer's open findings, why it stopped and the next step. `/select reviewer …` does the same
  for the reviewer. A call whose outcome is not known is never sent again: settle it first (`/settle`).

## How do I find the commands, and what if something goes wrong?

Type `/` on an empty `you>` line: a list opens under the cursor. Keep typing to search (`/mo` → `/models`), ↑ ↓ to
move, Enter to run, Tab to complete, Esc (or Backspace over the `/`) to close. `/help` prints them all.

| Purpose | Commands |
|---|---|
| Models and accounts | `/models`, `/connect`, `/accounts`, `/language` |
| Messages | a plain line asks; `/history`, `/usage`, `/quit` |
| Tasks | `/task`, `/status`, `/approve`, `/reject`, `/continue`, `/select`, `/result`, `/tasks`, `/settings`, `/writer`, `/reviewer`, `/review codex` |
| Shown as a terminal command | `/statement`, `/settle`, `/disconnect`, `/limits`, `/alternatives`, `/environment`, `/tests`, `/try-tests`, `/check`, `/setup` |

| Problem | What to do |
|---|---|
| `ap` is not recognized | Open a **new** terminal after the install. In VS Code, close and reopen VS Code. |
| An older version opens | `PowerShell> ap help` shows what runs; run the new `Install.cmd` again. |
| The provider's CLI is missing | `/models` → its row → Enter → *Setup help* (official command and page) → *Re-check*. |
| "sign-in needed" | `/connect <tool>` or `/models` → the provider → *Sign in*. |
| The model list is empty | The chat says what it could read; Qoder: see its own `/model` screen (above). |
| Quota used up / plan block | The provider's own words are shown with their meaning; wait, or choose another model (`/models`, in a task `/select`). Nothing is resent. |
| A task cannot start | Git missing or the folder has no commit (the chat says which); Docker Desktop not running; `/try-tests` runs the tests once, with no model. |

**Update:** download the new zip and run its `Install.cmd`; chats, projects and sign-ins are kept. **Remove:**
`Uninstall.cmd` (in the unzipped folder, or in `%LOCALAPPDATA%\agent-platform-local\app\0.2.0rc6`); it asks before
deleting any record. Details: [INSTALL.md](INSTALL.md).
