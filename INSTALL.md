# agent-platform local tasks: installing it

A release candidate for trying, not a finished product. You choose which AI writes the code and which reviews it,
with **your own** accounts; agent-platform runs the coding with its own tools, approval gate and Docker sandbox on a
copy of your project, then the tests, the review and a few fixes, and shows what every call used. It never uses a
paid route by itself, and it never writes your project folder: you take the result in yourself.

## What you need

- Windows 10 or 11 (tested on Windows 11 only), **Python 3.14** (the only version tested), Git.
- **Docker Desktop**, running: the project's tests run only in its sandbox, never on your computer.
- At least one of **Claude Code** (a Claude subscription) or **OpenCode** (its free models need no account),
  installed by you from their official sites. Codex is not used for writing or reviewing (see "Limits").

## Install

From the unzipped folder, in PowerShell:

```powershell
cd agent-platform
py -3.14 -m venv .venv
.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-local.txt (Get-Item ..\packages\local_ai_accounts-*.whl).FullName
.venv\Scripts\python.exe integrations\local_tasks.py check
.venv\Scripts\python.exe integrations\local_accounts.py providers
```

One pip command installs the pinned packages and local-ai-accounts together; pip finds them all before it installs
any, so a package it cannot find leaves nothing installed. **Go on only when `check` ends with `ready`.** It checks the pinned packages, local-ai-accounts and that the task
flow's modules load, and calls no model; until the install is whole, every `local_tasks.py` command refuses to start
and names what is missing. The last command lists the tools it found, without calling any model.

If pip stops with `Could not find a version that satisfies the requirement <name>==<version> (from versions: none)`,
it could not read that package's page on PyPI at that moment (a connection, a proxy or PyPI itself), so nothing was
installed: run the same pip command again (adding `-v` shows pip's reason).

## Your accounts (once)

Sign-ins and your own statement about paid usage go through local-ai-accounts' command line; nothing else ever makes
them for you. A statement is your word that you checked one setting of one account, in that provider's own settings
page; the tool cannot read that setting, so without your statement it calls nothing on that account. `confirm`
without `--i-checked` only shows the exact sentence you would be stating.

**Claude Code** (a Claude subscription):

```powershell
.venv\Scripts\python.exe -m local_ai_accounts --provider claude connect       # Claude Code's own sign-in, in the browser
.venv\Scripts\python.exe -m local_ai_accounts --provider claude confirm       # shows the sentence; states nothing
# In claude.ai, Settings > Usage: check that usage credits (extra usage) are off for this account. Only if they are:
.venv\Scripts\python.exe -m local_ai_accounts --provider claude confirm --i-checked
```

**OpenCode**, one of two ways:

- *No sign-in, free models only:* nothing to sign in to and nothing to state; with no credential stored, nothing can be
  billed, and only models OpenCode's catalog prices at 0 are ever asked:
  ```powershell
  .venv\Scripts\python.exe -m local_ai_accounts --provider opencode models --refresh   # pick one marked "billing free"
  ```
  The free models can run out ("Free usage limit reached"): the task then pauses and says so.
- *An OpenCode Zen account:*
  ```powershell
  .venv\Scripts\python.exe -m local_ai_accounts --provider opencode connect     # OpenCode's own screen: choose OpenCode Zen
  .venv\Scripts\python.exe -m local_ai_accounts --provider opencode confirm     # shows the sentence; states nothing
  # On opencode.ai (Zen and Go): check that the balance is 0, auto-recharge is off and Go's Extra Usage is off. Only then:
  .venv\Scripts\python.exe -m local_ai_accounts --provider opencode confirm --i-checked
  .venv\Scripts\python.exe -m local_ai_accounts --provider opencode models --refresh
  ```
  A priced model is never used, signed in or not.

A statement holds for that account only; another account, or a changed sentence, needs its own. Paid usage the tool
sees during a turn stops the next one until you check and state again. `... --provider <tool> confirm --revoke`
withdraws a statement.

## The example task

```powershell
Copy-Item -Recurse ..\example\project C:\work\calc-example
git -C C:\work\calc-example init
git -C C:\work\calc-example add .
git -C C:\work\calc-example commit -m start
.venv\Scripts\python.exe integrations\local_tasks.py project init --dir C:\work\calc-example `
    --coder claude:sonnet --reviewer opencode:opencode/<a model `models --provider opencode` lists as free>
.venv\Scripts\python.exe integrations\local_tasks.py task run --dir C:\work\calc-example (Get-Content ..\example\TASK.md -Raw)
.venv\Scripts\python.exe integrations\local_tasks.py task usage --dir C:\work\calc-example --task <the id it printed>
```

`task run` prints where the task stands and what to do next: approve or reject a pause, settle a call that was cut
short, or `task continue`. When it says **completed**, the change is in the task's own copy, not in your project:

```powershell
.venv\Scripts\python.exe integrations\local_tasks.py task result --dir C:\work\calc-example --task <the id>
```

It lists the files the change touches (new ones too) and prints the git commands, for you to run in your project:
`git fetch` of the task's branch and `git diff` to look at it (they change nothing), then, with your working tree clean,
`git merge --squash FETCH_HEAD`, which brings the change in staged but not committed: run your tests and commit it
yourself. A patch file is printed as well (`git apply --3way`). A task that is not completed says so first.

## Talk to it (the chat)

Instead of a command for each step, open one session that stays open:

```powershell
.venv\Scripts\python.exe integrations\local_chat.py --dir C:\work\calc-example
```

Ask in plain words: the writer answers and changes nothing; you see only its answer. Say `task: <what to change>` to
start a change: it is made in a copy of your last commit, then tested and reviewed, with one short line per step; an
approval it needs, a stop (a used-up quota, for one) or an error is shown in full. Then `approve` or `reject: why`;
`status`, `continue`, `usage` (what the questions and the task used, from the records: no model is asked), `result`,
`history` (the messages by number; `history 3` shows one whole), `help` and `quit`. Turkish words work too, with or
without Turkish letters: `durum`, `devam`, `kullanım`, `sonuç`, `geçmiş`, `yardım`, `çık`. Everything is kept when you
close it; opening it again shows the last answer whole and where the task stands, and moves nothing on by itself.

Type `/` and Enter for the menu: everything the chat does, and everything about accounts and settings, each with a
line on what it does; what runs only in a terminal (signing in, your paid-usage statement, Lite's test command and
environment, alternative models, limits) is shown with its full command. Every word works after `/` too
(`/kullanım`, `/geçmiş 3`); an unknown `/word` is never sent to the model. The chat's first lines name the writer and
the reviewer with their account as last known (the e-mail address masked). `/hesaplar` shows each tool's sign-in by
profile, as last known; `/hesaplar yenile` asks the tools this project uses now, with their own status commands (no
model call).

**Shorter, from any terminal: `ap chat`.** Once, from this folder:

```powershell
.venv\Scripts\python.exe integrations\ap.py setup
```

It checks this install first (as `check` does), refuses if your computer already has another `ap` (it replaces
nothing; `--name` chooses another name), writes a small launcher into `%LOCALAPPDATA%\agent-platform-local\bin` and
adds that folder to your user PATH. Then, in a **new** terminal window, with no environment to activate. **In VS Code**
its terminals keep the PATH VS Code started with, new ones too: close VS Code and open it again first, or, in a
terminal already open, read the PATH again:
`$env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")`.

```powershell
cd C:\work\calc-example
ap chat
ap chat --dir "C:\work\calc-example"
```

`ap chat` in a project's folder (or one inside it) opens that project; from anywhere else, name it with `--dir`.
`ap setup --remove` takes it all back. The long command above keeps working.

## Your project's own test command (Lite)

Projects not tested with pytest name their own command, the folder it runs from and a Docker image that is already
on this computer, which you approve (it is never pulled or built for you):

```powershell
.venv\Scripts\python.exe integrations\local_tasks.py project set-tests --dir C:\work\myapp --command "npm test -- --run" --test-cwd web
.venv\Scripts\python.exe integrations\local_tasks.py project set-environment --dir C:\work\myapp --image node:22-slim
.venv\Scripts\python.exe integrations\local_tasks.py project try-tests --dir C:\work\myapp
```

`try-tests` runs them once, with no model, and says passed, failed or not run. Tests pass only when the command ran
and ended with exit code 0; an image or a program that is missing stops the task with the reason.

## Limits of this candidate

- Only Claude Code and OpenCode write or review. **Codex never does**: it acts through tools it chooses, and one of
  them (`apply_patch`) cannot be turned off, so no turn of it can be shown to use no tool. Its model-only trial
  (`--codex-trial` on `project set-role`) is **locked** in this candidate: it is refused, with the reason, until a
  working Windows sandbox is shown to block file changes under its settings.
- Python projects run pytest by default; others run their own command in an image you approve (above), which is
  never set up for you. A task starts from your last commit; uncommitted changes are not in it.
- Nothing here was verified with a real account by its author's friends yet: you are the first to try it.

## Where your data is, and removing it

- `%LOCALAPPDATA%\agent-platform-local`: your projects' choices, the tasks' copies and the chats (they hold your code
  and what was said about it); `bin` there holds `ap`'s launcher (run `ap setup --remove` first: it also takes the
  folder out of your user PATH).
- `%LOCALAPPDATA%\local-ai-accounts`: your sign-ins, conversations and usage records, per profile.
- Delete the unzipped folder and those two folders to remove everything. Docker images it built are labelled
  `agent-platform.sandbox.runtime=1`.
