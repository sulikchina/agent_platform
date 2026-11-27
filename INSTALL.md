[English](INSTALL.md) | [Türkçe](INSTALL.tr.md) | [Русский](INSTALL.ru.md)

# Installing agent-platform-local 0.2.0rc6

The short version is in the [README](README.md). This page has every step, what each one needs, what to do when a
step stops, updating from an earlier beta, and removing it. `PowerShell>` marks what you type in a terminal.

## Before you start

| Needed | For which step | Check | Get it |
|---|---|---|---|
| Windows 10 or 11 | all | — | tested on Windows 11 only |
| Python 3.14 | the install, and every run of `ap` (keep it installed) | `PowerShell> py -3.14 --version` | `PowerShell> winget install Python.Python.3.14`, or python.org (64-bit; tick "Add python.exe to PATH") |
| Internet, once | the install: pip downloads the pinned packages from PyPI | — | a proxy must let pip through |
| A provider's CLI | chatting with that provider | `/models` shows it as installed | `/models` → its row → *Setup help* gives the official command and page |
| Git | tasks only | `PowerShell> git --version` | `PowerShell> winget install Git.Git` |
| Docker Desktop, running | tasks only (their tests run in its sandbox) | `PowerShell> docker version` shows a Server | docker.com |

## Install

1. Unzip the zip anywhere. Do not run anything from inside the zip itself.
2. Double-click **`Install.cmd`** (or `PowerShell> .\Install.cmd` in that folder). If Windows asks whether to run it,
   choose *Run*.
3. Choose the language: `1` English, `2` Türkçe, `3` Русский. It is kept for `ap` and every chat; `/language` changes
   it later.
4. The install says each step:
   - `[1/5]` finds Python 3.14;
   - `[2/5]` copies the release to `%LOCALAPPDATA%\agent-platform-local\app\0.2.0rc6`;
   - `[3/5]` makes its own Python environment there and installs the pinned packages and the zip's
     local-ai-accounts 0.4.10 (1–3 minutes);
   - `[4/5]` runs the install's own check (no model, account or Docker);
   - `[5/5]` writes the `ap` command: a launcher in `%LOCALAPPDATA%\agent-platform-local\bin`, and that folder at the
     end of your user PATH (nothing else in it changes).
5. Open a **new** terminal (one opened before the install does not know `ap`; in VS Code, close and reopen VS Code),
   then check what runs:

   ```text
   PowerShell> ap help
   ```

   Its last lines name the release (`agent-platform-local 0.2.0rc6`), the Python and the code it runs (under
   `%LOCALAPPDATA%\agent-platform-local\app\0.2.0rc6`) and `local-ai-accounts 0.4.10 installed in this Python`.

No administrator rights are used; no provider CLI, account or model is touched. The unzipped folder is not needed
after the install.

### Where things are

| Folder | What |
|---|---|
| `%LOCALAPPDATA%\agent-platform-local\app\0.2.0rc6` | the installed release and its Python environment |
| `%LOCALAPPDATA%\agent-platform-local\bin` | the `ap` launcher (on your user PATH) |
| `%LOCALAPPDATA%\agent-platform-local` (the rest) | your chats, projects' choices, tasks' copies, `settings.json` (the language) |
| `%LOCALAPPDATA%\local-ai-accounts` | local-ai-accounts' profiles: sign-in records, conversations, usage |

### When a step stops

| It says | Do |
|---|---|
| Python 3.14 was not found | Install it (table above), open a new terminal, run `Install.cmd` again. |
| … is in use | An `ap chat` of this release is open: close every ap window, run `Install.cmd` again. |
| pip could not install the packages | The internet, a proxy or PyPI did not answer; run `Install.cmd` again (pip's own message is above it). |
| the check did not say ready | Run `Install.cmd` again; if it repeats, send those lines to whoever gave you the zip. |
| another `ap` exists | Another program, alias or function is called `ap`; setup never replaces it. Remove or rename it, or name this one differently: `PowerShell> & "$env:LOCALAPPDATA\agent-platform-local\app\0.2.0rc6\venv\Scripts\python.exe" "$env:LOCALAPPDATA\agent-platform-local\app\0.2.0rc6\agent-platform\integrations\ap.py" setup --name apx` |
| LAI_PACKAGE is set for your user | A developer's setting: with it, `ap` loads that folder's local-ai-accounts. Remove it as the message shows, then open a new terminal. |

## From an earlier beta (0.2.0rc4, 0.2.0rc5)

Run the new `Install.cmd`. It replaces the earlier `ap` launcher (the line "the earlier ap ran …" names what it ran)
and keeps your chats, projects, language and local-ai-accounts profiles and sign-ins as they are. The earlier unzipped
folder is no longer used; delete it when you like. In a new terminal, `ap help` must name 0.2.0rc6 and
local-ai-accounts 0.4.10. A folder path with spaces (yours or your user name's) is fine.

## Accounts

- **Sign-ins** are each provider's own: `/connect <tool>`, or `/models` → the provider → *Sign in*. A browser sign-in
  opens its address (it also stays on the screen to copy); a sign-in that is the CLI's own screen opens in this
  terminal. Nothing reads your tokens; the sign-in address is never kept in the chat's records.
- **Paid-usage statement** (Claude Code, OpenCode Zen), once per account: `you> /statement` shows its two commands for
  this install. Check the setting it names on the provider's site (Claude: Settings → Usage, extra usage off; OpenCode
  Zen: balance 0, auto-recharge off), then run the second command (`… confirm --i-checked`). Until then nothing is
  asked on that account. `… confirm --revoke` takes it back.
- **OpenCode's free models** need no sign-in and no statement; only models its catalog prices at 0 are asked.
- **Codex** answers chat questions only, each after your permission in the chat.
- **Direct chats** (Antigravity, Grok Build, Kimi, Qoder, Qwen, Cursor, MiniMax): all but Antigravity ask, once per
  session, whether extra credits could be spent; only *yes* goes on.

## Tasks

- The project folder must be a git repository's top folder with at least one commit (`git init`, `git add .`,
  `git commit -m start`); a task works on a copy of the last commit, never on your folder.
- Docker Desktop must be running: the tests run only in its sandbox. Python projects run pytest; another test command
  goes through `/tests`, `/environment` and `/try-tests` (each shows its terminal command).
- Writer and reviewer: Claude Code or OpenCode (`/models` → a model → *Writer* / *Reviewer*, or the first `/task` asks).
- The zip's `example` folder holds a small project and a task to try (`example\TASK.md`).

## Update

Download the new zip and run its `Install.cmd`: the new release goes to its own `app` folder, `ap` points to it, and
your records stay. Running the same release's `Install.cmd` again repairs that install.

## Remove

Run **`Uninstall.cmd`** (in the unzipped folder, or in `%LOCALAPPDATA%\agent-platform-local\app\0.2.0rc6`). It takes
the `ap` launcher and its PATH entry away, deletes the installed releases, and asks before deleting any record: first
agent-platform's (chats, projects, tasks' copies), then local-ai-accounts' (its profiles' sign-ins and usage). The
default is to keep them. The provider CLIs and their own sign-ins are theirs and are not touched; remove them with
their own uninstallers.

By hand: `PowerShell> ap setup --remove`, then delete `%LOCALAPPDATA%\agent-platform-local\app`.
