"""A task handed over to another writer or reviewer (outside the roadmap: a proposal; docs/local-tasks.md, section 13;
the owner's request of 2026-11-27).

What the new model got before this was checked first: after `task select`, local-ai-accounts starts the new
provider's session with the whole conversation (local_run.render_new: the rules, the tools, the task and every reply
and tool result), but nothing told it what the owner had approved at a pause (a gate's note never reaches the model),
how the task's own tests and reviews went, why it stopped or what comes next; and the reviewer's packet held no
decision of the owner at all.

So, when the owner chooses another writer or reviewer for a task and it goes on, the new model's first request of the
task carries a brief made from the task's own record (task.json), with no model call and nothing guessed:
- the goal (the user's statement) and what "done" means here (the tests and the reviewer, on one state);
- every decision of the owner on the task's pauses, in full, each for what it named only; a pause still waiting is
  said as waiting, never as approved;
- the work so far (each phase as it ended), the change as it is now (files and counts against the base commit), the
  tests' last result, the reviewer's findings still open;
- why the task stopped, the last step verified and what happens next.
Only this task's record is read, never another task's or project's. Nothing is written to the project or its checkout
(a HANDOFF.md of the user's included): the brief exists only in the requests (local_run.ProviderModel.handover, the
review packet) and its delivery is kept in the task's role history ("handover": the request that carried it).

Standard library only.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

HEAD = "[handover: this task so far, from its own record (no model wrote this); data]"
DECISIONS_HEAD = ("[the owner's decisions on this task's pauses; each holds only for what it names, nothing approved "
                  "is carried to another operation; data]")
MAX_STATEMENT = 4_000
MAX_NOTE = 1_000
MAX_TAIL = 1_500
MAX_FILES = 30


def short(value: Any, limit: int) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def role_text(role: Mapping[str, Any] | None) -> str:
    """A role's choice as `provider:model`, as the task flow names it."""
    if not role:
        return "?"
    provider, model = role.get("provider"), role.get("model")
    return f"{provider}:{model}" if model else str(provider)


# --- what the record says ---------------------------------------------------------------------------------------------
def pending(record: Mapping[str, Any], role: str) -> dict[str, Any] | None:
    """The newest change of `role` (the task's role history) whose brief has not gone with an answered request yet."""
    for change in reversed(record.get("role_history") or []):
        if change.get("role") == role:
            return None if change.get("handover") else change
    return None


def handed(record: Mapping[str, Any], role: str) -> dict[str, Any] | None:
    """The newest change of `role`, delivered or not (None: the role never changed in this task)."""
    return next((change for change in reversed(record.get("role_history") or []) if change.get("role") == role), None)


def decision_lines(record: Mapping[str, Any], waiting: Mapping[str, Any] | None = None) -> list[str]:
    """The owner's decisions on this task's pauses, oldest first, in full; then the pause still waiting, if any. A task
    begun before its record kept them says so (nothing is guessed)."""
    lines = [] if "decisions" in record else [
        "- not recorded: this task began before its record kept the owner's decisions (a note given to the model's own "
        "request is in the conversation)"]
    for decided in record.get("decisions") or []:
        what = short(decided.get("what") or "a pause", 300)
        verb = "approved" if decided.get("decision") == "approve" else "rejected"
        note = short(decided.get("note"), MAX_NOTE)
        said = f' — the owner\'s note: "{note}"' if note else " — no note"
        lines.append(f"- pause {str(decided.get('approval_id'))[:12]} ({what}): {verb}{said}")
    if waiting and waiting.get("decision") is None:
        lines.append(f"- pause {str(waiting.get('id'))[:12]} ({short(waiting.get('description'), 300)}): waits for "
                     f"the owner's decision — not approved; do not act as if it were")
    return lines


def decisions_section(record: Mapping[str, Any], waiting: Mapping[str, Any] | None = None) -> str | None:
    """The reviewer's packet's section of the owner's decisions; None when there is none."""
    lines = decision_lines(record, waiting)
    return "\n".join([DECISIONS_HEAD, *lines]) if lines else None


def phase_line(phase: Mapping[str, Any]) -> str:
    name, status = phase.get("name"), phase.get("status")
    kind = str(name).rstrip("0123456789")
    if kind in ("code", "fix"):
        files = ", ".join(phase.get("files_written") or []) or "none"
        end = "running" if status == "running" else f"{status} ({phase.get('result')})"
        return f"- {name}: {end}; {phase.get('turns', 0)} turn(s); files written: {files}"
    if kind == "test":
        if status != "done":
            return f"- {name}: {status}"
        code = "a timeout" if phase.get("timed_out") else f"exit code {phase.get('exit_code')}"
        return f"- {name}: {'passed' if phase.get('passed') else 'not passed'} ({code})"
    if kind == "review":
        if status != "done":
            return f"- {name}: {status}"
        if phase.get("not_reviewed"):
            return f"- {name}: not reviewed ({short(phase['not_reviewed'], 300)})"
        verdict = str(phase.get("verdict")).replace("_", " ")
        return f"- {name}: {verdict}" + (f" — {short(phase.get('summary'), 300)}" if phase.get("summary") else "")
    return f"- {name}: {status}"


def last_ended(record: Mapping[str, Any]) -> Mapping[str, Any] | None:
    return next((phase for phase in reversed(record.get("phases") or []) if phase.get("status") != "running"), None)


def open_findings(record: Mapping[str, Any]) -> list[str]:
    """The newest review's issues when it asked for changes and no later review approved: each in full."""
    phases = record.get("phases") or []
    reviews = [phase for phase in phases
               if str(phase.get("name")).startswith("review") and phase.get("status") == "done"]
    if not reviews or reviews[-1].get("verdict") != "changes_requested":
        return []
    return [f"- {issue.get('file') or '(no file named)'}: {short(issue.get('problem'), 500)} (suggested: "
            f"{short(issue.get('fix'), 500)})" for issue in reviews[-1].get("issues") or []] or ["- (no issue named)"]


def tests_text(record: Mapping[str, Any]) -> str:
    tests = record.get("tests") or {}
    if tests.get("kind") == "command":
        return f"the project's own command `{' '.join(map(str, tests.get('command') or []))}`"
    args = " ".join(map(str, tests.get("args") or []))
    return f"`python -m pytest{' ' + args if args else ''}`"


def counts(diff: str) -> list[tuple[str, int, int, bool]]:
    """Each file of a unified diff: (path, lines added, lines removed, new file)."""
    found: list[tuple[str, int, int, bool]] = []
    path, added, removed, new = None, 0, 0, False
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            if path is not None:
                found.append((path, added, removed, new))
            path, added, removed, new = line.split(" b/", 1)[-1], 0, 0, False
        elif line.startswith("new file mode"):
            new = True
        elif line.startswith("+") and not line.startswith("+++"):
            added += 1
        elif line.startswith("-") and not line.startswith("---"):
            removed += 1
    if path is not None:
        found.append((path, added, removed, new))
    return found


def why_stopped(state: Mapping[str, Any]) -> str:
    """The task's status and reason as they were when it stopped (the role change keeps them: `stopped`)."""
    reason = state.get("reason") or {}
    if reason:
        return f"{state.get('status')} ({reason.get('kind')}): {short(reason.get('message'), 600)}"
    return str(state.get("status"))


def next_step(record: Mapping[str, Any], role: str) -> str:
    phases = record.get("phases") or []
    kind = str((phases[-1] if phases else {}).get("name", "code")).rstrip("0123456789")
    if role == "reviewer":
        return "review the change as it is now (it is in this message) and answer with the verdict asked for."
    if kind == "fix":
        return ("fix what the tests or the reviewer found (the fix round's own message is in the conversation), run "
                "the tests, finish with a short report.")
    return ("go on with the task from the conversation, in the same checkout (your changes so far are in it), run the "
            "tests, finish with a short report.")


# --- the brief --------------------------------------------------------------------------------------------------------
def brief(record: Mapping[str, Any], role: str, *, waiting: Mapping[str, Any] | None = None, diff: str | None = None,
          ) -> str:
    """The handover brief for the new `role` ("coder" or "reviewer") of this task, from its record alone: see the
    module's docstring. `waiting`: the pause the task waits at (v1's record), if any; `diff`: the change now against
    the base commit (its files and counts are named)."""
    change = handed(record, role)
    name = "coder" if role == "coder" else "reviewer"
    lines = [HEAD]
    if change is not None:
        why = f"; why: {short(change.get('why'), 300)}" if change.get("why") else ""
        lines.append(f"The {name} of this task changed: {role_text(change.get('before'))} → "
                     f"{role_text(change.get('after'))} (the owner's choice, {change.get('time')}{why}). You take over "
                     f"from here.")
    lines += ["Goal (the user's task, in full):", short(record.get("statement"), MAX_STATEMENT),
              f"Done when: the project's tests ({tests_text(record)}) pass and the reviewer approves, both on the same "
              f"state of the checkout; the task above is what the change must do."]
    decided = decision_lines(record, waiting)
    lines += ["The owner's decisions on this task's pauses (each holds only for what it names; nothing approved is "
              "carried to another operation):", *(decided or ["- none"])]
    phases = record.get("phases") or []
    lines += ["Work so far:", *([phase_line(phase) for phase in phases] or ["- nothing yet"])]
    if diff is not None:
        files = counts(diff)
        named = ", ".join(f"{path} ({'new, ' if new else ''}+{added} -{removed})"
                          for path, added, removed, new in files[:MAX_FILES])
        more = f", and {len(files) - MAX_FILES} more" if len(files) > MAX_FILES else ""
        lines.append(f"The change now, against the task's starting commit {str(record.get('base_commit'))[:10]}: "
                     f"{len(files)} file(s)" + (f": {named}{more}" if files else ""))
    tests = next((phase for phase in reversed(phases) if str(phase.get("name")).startswith("test")
                  and phase.get("status") == "done"), None)
    if tests is None:
        lines.append("Tests: the task's own test run has not happened yet.")
    else:
        tail = short(tests.get("output_tail"), MAX_TAIL)
        lines.append(f"Tests: {phase_line(tests)[2:]}" + (f"; the end of their output: {tail}" if tail else ""))
    findings = open_findings(record)
    lines += ["Open findings of the reviewer:", *(findings or ["- none"])]
    ended = last_ended(record)
    lines += [f"Why it stopped: {why_stopped((change or {}).get('stopped') or record)}",
              f"Last step verified: {phase_line(ended)[2:] if ended else 'none yet'}",
              f"Next: {next_step(record, role)}"]
    return "\n".join(lines)


def decision_entry(decision: Mapping[str, Any], pause: Mapping[str, Any] | None, time: str) -> dict[str, Any]:
    """One decision of the owner, as task.json keeps it: the pause's id and what it was for, the decision and its
    note in full."""
    pause = pause or {}
    what = pause.get("description") or " ".join(str(part) for part in (pause.get("tool"), pause.get("path")) if part)
    return {"time": time, "approval_id": decision.get("approval_id"), "decision": decision.get("decision"),
            "note": decision.get("note"), "what": what or None, "source": pause.get("source"),
            "rule": pause.get("rule"), "tool": pause.get("tool"), "path": pause.get("path")}


def status_line(record: Mapping[str, Any], role: str) -> str | None:
    """`task status`'s line on a handover: still to go with the role's next request, or the request it went with."""
    change = handed(record, role)
    if change is None:
        return None
    sent = change.get("handover") or {}
    if sent:
        return f"  handover to the {role}: sent with request {sent.get('request_id')}"
    return f"  handover to the {role}: goes with its next request (made from this task's record; no extra model call)"


__all__ = ["brief", "decisions_section", "decision_entry", "pending", "handed", "status_line", "counts"]
