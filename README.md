**English** | [Türkçe](README.tr.md) | [Русский](README.ru.md)

# agent-platform-local 0.2.0rc5: coding with AI, on your own accounts (release candidate)

A release candidate for trying with friends, not a finished product. You choose which AI writes the code and which
reviews it, with **your own** subscriptions. agent-platform runs the coding with its own tools, approval gate and
Docker sandbox on a copy of your project, then the tests, the review and a bounded number of fixes, and shows what
every call used. It never uses a paid route by itself and never writes your project folder: you take the result in
yourself. This candidate is agent-platform **0.2.0rc5** with local-ai-accounts **0.4.4** (the part that talks to the AI tools; it comes as a wheel in `packages/`, so nothing outside this repository is needed).

## How it works

- **Providers.** The AI tools' own command-line programs, signed in with your accounts (local-ai-accounts drives
  them): **Claude Code** (a Claude subscription) and **OpenCode** (its free models need no account; an OpenCode Zen
  account works too) write and review. **Codex is not used for writing or reviewing** (see "Known limits"). Grok,
  Qoder, Cursor and Antigravity are not offered.
- **A question** (plain words in the chat) goes to the writer, which reads your project with its own read-only tools
  and answers. It changes nothing.
- **A task** (`task: <what to change>`) works on a copy of your project's last commit: the writer proposes each step
  (read a file, write a file, run the tests); agent-platform runs it on the copy under its approval rules and runs the
  tests in a Docker sandbox; then the reviewer reviews the change and a bounded number of fix rounds follow. A step
  the approval rules hold back pauses the task until you approve or reject it. Limits (defaults): 60 model requests,
  120 minutes, 40 coding turns, 25 fix turns, 2 review rounds (`project set-limits`).
- **Your project folder is never written.** When a task is completed, `result` lists the files the change touches and
  prints the git commands that bring it into your project; you run them yourself.

## Supported in this candidate

- Windows 10 or 11 (tested on Windows 11 only), **Python 3.14** (the only version tested), Git, **Docker Desktop**
  running.
- **Python projects tested with pytest**: the verified case.
- **Lite**: a project's own test command, run in a Docker image already on your computer that you approve (never
  pulled or built for you). Checked offline and with `python -m unittest` only: **no real project in another language
  (npm, TypeScript, ...) has been verified.**

## Download and install

1. Get this repository into a short folder. With Git:
   ```powershell
   git clone https://github.com/sulikchina/agent_platform.git C:\apl
   cd C:\apl\agent-platform
   ```
   Without Git: on the repository's page choose **Code > Download ZIP**, then:
   ```powershell
   Expand-Archive $HOME\Downloads\agent_platform-main.zip C:\
   cd C:\agent_platform-main\agent-platform
   ```
   These are the files of the checked release zip `agent-platform-local-0.2.0rc5.zip` (SHA256 `b1829ecc7ab6025d3efa31d06b9ed9af6e728e37989dd7747f5ef61e6174411e`);
   `MANIFEST.json` lists each file's SHA256.
2. Install, in PowerShell, from that `agent-platform` folder:
   ```powershell
   py -3.14 -m venv .venv
   .venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-local.txt (Get-Item ..\packages\local_ai_accounts-*.whl).FullName
   .venv\Scripts\python.exe integrations\local_tasks.py check
   .venv\Scripts\python.exe integrations\local_accounts.py providers
   ```
   **Go on only when `check` ends with `ready`.** It checks the pinned packages, local-ai-accounts and the task flow's
   modules, and calls no model; until the install is whole every `local_tasks.py` command refuses and names what is
   missing. `providers` lists the tools it found, without calling any model. local-ai-accounts is installed from
   `packages\` in this repository; only the pinned packages come from PyPI.
3. The short command `ap`, once, from the same folder:
   ```powershell
   .venv\Scripts\python.exe integrations\ap.py setup
   ```
   It checks the install first, refuses if your computer already has another `ap` (`--name` chooses another name),
   writes a small launcher into `%LOCALAPPDATA%\agent-platform-local\bin` and adds that folder to your user PATH.
   `ap setup --remove` takes it all back. Then open a **new** terminal (VS Code: close and reopen it; see "Install
   problems").

## Your accounts and paid-usage settings (once, each person their own)

Everyone signs in with their own accounts on their own computer; nothing is shared. Sign-ins and your statement about
paid usage go only through these commands (from the `agent-platform` folder). A statement is your word that you
checked one setting of one account in that provider's own settings; the tool cannot read that setting, so without your
statement it calls nothing on that account. `confirm` without `--i-checked` only shows the sentence you would state.

```powershell
# Claude Code (a Claude subscription)
.venv\Scripts\python.exe -m local_ai_accounts --provider claude connect
.venv\Scripts\python.exe -m local_ai_accounts --provider claude confirm
# In claude.ai, Settings > Usage: check that usage credits (extra usage) are off for this account. Only if they are:
.venv\Scripts\python.exe -m local_ai_accounts --provider claude confirm --i-checked

# OpenCode with no sign-in (free models only): pick a model marked "billing free"
.venv\Scripts\python.exe -m local_ai_accounts --provider opencode models --refresh
```

An OpenCode Zen account, the free models' limits and withdrawing a statement (`confirm --revoke`) are in
[INSTALL.md](INSTALL.md). A priced model is never used; paid usage seen during a call stops the
next one until you check and state again.

## Choosing the writer and the reviewer

- The chat asks when it opens a project that has no record yet: `writer (provider:model)` and
  `reviewer (provider:model)`, each with its profile (`default` if you just press Enter).
- Or in a terminal: `project init --dir <folder> --coder claude:sonnet --reviewer opencode:opencode/<a free model>`.
- Later, in the chat: `writer: provider:model[@profile]` or `reviewer: provider:model[@profile]`; in a terminal:
  `project set-role --dir <folder> --role coder|reviewer --use PROVIDER[:MODEL]`, or `task select` for a running task.
  Every earlier choice is kept in the history. Alternatives (`--alt`) are used only after a used-up quota or a missing
  model, each checked again.

## Using it: the chat

```powershell
cd C:\work\calc-example
ap chat
```

(`ap chat --dir "C:\work\calc-example"` from anywhere; without `ap`:
`.venv\Scripts\python.exe integrations\local_chat.py --dir C:\work\calc-example`.)

- **Question or task:** plain words are a question (nothing changes); `task: <what to change>` starts a task, one at a
  time, with one short line per step; an approval it needs, a stop (a used-up quota, for one) or an error is shown in
  full.
- **Words:** `approve`, `reject: why`, `status`, `continue`, `usage`, `result`, `history` (`history 3` shows one
  message whole), `help`, `quit`; Turkish words work too: `durum`, `devam`, `kullanım`, `sonuç`, `geçmiş`, `yardım`,
  `çık`.
- **`/` and Enter** opens the menu: everything the chat does, and every account and settings action with a line on
  what it does; what runs only in a terminal (signing in, your paid-usage statement, Lite, alternatives, limits) is
  shown with its full command. Every word works after `/` too (`/kullanım`, `/geçmiş 3`); an unknown `/word` is never
  sent to the model. `/hesaplar` shows each tool's sign-in as last known; `/hesaplar yenile` asks the tools now (their
  own status commands, no model call).
- Closing keeps everything; opening again shows the last answer whole and where the task stands, and moves nothing on
  by itself. The same steps exist as terminal commands (`task run`, `task approve|reject`, `task continue`,
  `task status`, `task usage`, `task result`): [INSTALL.md](INSTALL.md).

## Taking a change into your project

A task starts from your project's **last commit** (uncommitted changes are not in it) and works only on its own copy.
`result` lists the files the change touches and prints the git commands: `git fetch` of the task's branch and
`git diff` to look at it (they change nothing), then, with your working tree clean, `git merge --squash FETCH_HEAD`,
which brings the change in staged but not committed: run your tests and commit it yourself. A patch file is printed
as well (`git apply --3way`).

## What the numbers mean

`usage` (chat) and `task usage` show what the calls used, by role:

- **Tokens**, as each tool reported them, kept apart: input, cache read, cache write, output, reasoning.
- **Quota**: the plan's usage windows as the tool reported them (percent used); never converted into tokens, and no
  remaining quota is estimated ("estimates: none").
- **Cost**: only a figure a tool itself reported (its own estimate, not a bill); usually none on a subscription.
- **Unknown is never zero:** a count a tool did not report is shown as not reported, and every sum says over how many
  calls it runs.
- **Local totals** cover only the calls made through this install's profile; the same account's use in the tool's own
  app, on the web or on another computer is not in them.

## Data and security boundaries

- **Every model call sends data to that provider.** A question sends what the writer reads of your project; a task
  sends its conversation, which holds the code it works on. Use it only for projects you may send to that provider
  under your account's terms.
- **Questions** run the tool's own program on your computer, in your project folder, with its own read-only rules
  (Claude Code: Read, Glob, Grep; OpenCode: its read-only agent, bash denied). They write nothing and run no command,
  but they are not in agent-platform's sandbox.
- **Tasks**: the tool runs none of its own tools, in a private empty folder (not your project); agent-platform's own
  tools act on the copy under the approval rules; your project's code (its tests) runs only in the Docker sandbox,
  never directly on your computer.
- Answers are untrusted text; no key is passed to a tool; a call that could be billed beyond your plan is refused.

## Known limits

- **Codex** is not used for writing or reviewing: one of its tools cannot be turned off, so no turn of it can be shown
  to use no tool. Its model-only trial (`--codex-trial`) is locked in this candidate and refused with the reason. The
  terminal's question command (`local_accounts.py`) asks Codex only with `--allow-codex-commands`, per question.
- Windows only (11 tested), Python 3.14 only, Docker Desktop required; Linux and macOS were not checked.
- Verified: Python projects with pytest. Lite: no real project in another language verified; test images are never
  set up for you.
- A task starts from the last commit; uncommitted changes are not in it.
- Not tried by friends yet. 0.2.0rc5 itself has not been run with a real model; earlier candidates of the same flow
  completed a real task with Claude Code.

## Install problems

- pip stops with `Could not find a version that satisfies the requirement <name>==<version> (from versions: none)`:
  it could not read that package's page on PyPI at that moment; nothing was installed. Run the same pip command
  again (`-v` shows pip's reason).
- A pip error about a path that is too long: use a shorter folder (as `C:\apl` above).
- `check` does not end with `ready`: it names what is missing; fix that first.
- `ap` is not recognized: open a new terminal. In VS Code, close and reopen it, or read the PATH again in the open
  terminal:
  `$env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")`
- `ap setup` refuses because another `ap` exists: choose another name,
  `.venv\Scripts\python.exe integrations\ap.py setup --name <another name>`.
- Docker Desktop not running: start it; a task stops before its first model call when Docker cannot be reached.
- OpenCode's free models can run out ("Free usage limit reached"): the task pauses and says so; choose another model
  and `continue`.

## A first try for a friend (about 15 minutes)

1. Install as above until `check` says `ready`; run `ap setup` and open a new terminal.
2. Connect Claude Code and make the statement (or use OpenCode's free models only).
3. Make the example project (from the `agent-platform` folder):
   ```powershell
   Copy-Item -Recurse ..\example\project C:\work\calc-example
   git -C C:\work\calc-example init
   git -C C:\work\calc-example add .
   git -C C:\work\calc-example commit -m start
   ```
4. `cd C:\work\calc-example`, then `ap chat`. When asked, writer `claude:sonnet`, reviewer `claude:sonnet` (or an
   OpenCode model listed as free).
5. Ask a question, for example `What does test_calc.py test?`
6. Type `task: ` followed by the text of `example\TASK.md`; answer `approve` or `reject: why` when it asks; then
   `usage` and `result`, and run the git commands it prints in `C:\work\calc-example`.
7. Send back what happened: any error in full, and the lines `usage` printed.

## More detail

- [INSTALL.md](INSTALL.md): the release's guide (OpenCode Zen, the terminal commands, Lite, removing everything).
- `MANIFEST.json`: the release, its versions and each file's SHA256.
