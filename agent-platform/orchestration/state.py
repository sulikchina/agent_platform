"""The typed graph state of v1 (roadmap Stage 3, "typed graph state"; docs/stage3-plan.md §4.2).

The checkpointer serializes this state after every node, so every value is JSON-safe: plain dicts, lists, strings
and numbers, never SDK objects. Fields with a reducer (`operator.add`) are appended to, also by `update_state`; the
others are replaced. What each field guarantees after a crash: docs/recovery-semantics.md.

Written in step 1 (2026-10-12); v1's graph (orchestration/v1/graph.py) uses it since step 2 (2026-10-13).
"""

from __future__ import annotations

import operator
from typing import Annotated, Any, Literal, NotRequired, TypedDict

# v0's statuses (orchestration/v0/agent.py) without "interrupted", which only v0's harness crash produced, plus one
# that only a resume can reach (docs/recovery-semantics.md §8).
Status = Literal["running", "finished", "approval_requested", "ended_without_finish", "refusal", "max_tokens",
                 "budget_turns", "budget_cost", "budget_time", "api_error", "recovery_conflict"]
ApprovalSource = Literal["gate", "model", "reconcile", "spec"]   # spec: R6, the spec gate (Stage 5)
Decision = Literal["approve", "reject"]


class Approval(TypedDict):
    """A pause for a human, and the answer once it comes. Recorded apart from `answer` (decision D4)."""
    id: str                     # the pause's approval_id; a decision must carry it (docs/recovery-semantics.md §5)
    source: ApprovalSource      # gate: a rule matched the call; model: request_human_approval; reconcile: a pending
                                # external side effect that cannot be looked up
    rule: str | None            # R1, R2 or R4 (orchestration/v1/approval_policy.yaml); None for reconcile
    description: str            # what matched and why, for the human; never copied into `answer`
    call_id: str                # the model's tool_use id: traces only, never part of a key
    tool: str
    path: str | None            # write_file: the normalized path
    key: str | None             # the operation key the decision is bound to (side effects only)
    decision: Decision | None   # None while waiting
    note: str | None
    spec_sha256: NotRequired[str]       # spec (R6) only: the three spec files' hash when the pause was made
    spec_paths: NotRequired[list[str]]  # spec (R6) only: the three files the owner approves


class AgentState(TypedDict, total=False):
    # ids (the thread id is "<run_id>:<task_id>", in the config)
    run_id: str
    task_id: str
    model: str                              # the thread's model, for its whole life (the Haiku 5.5 trial); a thread
                                            # started before it was stored ran on claude-haiku-4-5
    skills: list[dict[str, str]] | None     # the thread's skill set, each {name, version, sha256}, for its whole life:
                                            # its run's snapshot serves it (Stage 4, docs/stage4-plan.md §4.6); None,
                                            # or absent in a thread started before Stage 4: it runs without skills
    feature: str | None                     # feature mode (Stage 5, docs/stage5-plan.md §4.4): the feature the thread
                                            # builds, for its whole life; absent or None: no feature mode
    spec_approval: dict[str, Any] | None    # R6's approval: the files' sha256, its pause id, the call it answered and
                                            # the owner's note, until the note reaches that call's result
    gate_approval: dict[str, Any] | None    # in feature mode, a `gate` rule's approval (key, rule, pause id), kept
                                            # apart from R6's so that neither answer approves the other's rule
    # the conversation exactly as sent to the API: one dict per message, content blocks as dicts
    messages: Annotated[list[dict[str, Any]], operator.add]
    stop_reasons: Annotated[list[str], operator.add]    # one per assistant message, for v0's transcript
    pending_calls: list[dict[str, Any]]     # tool_use blocks of the last reply not handled yet, in order; the call
                                            # being handled stays first until it is executed or answered
    tool_results: list[dict[str, Any]]      # tool_result blocks collected for the next user message
    # budgets: usage and cost come from the ledger's model_calls table, so a call billed before a crash counts
    turns: int
    active_seconds: float                   # time spent working; waiting for a human is not counted
    # approvals
    approval: Approval | None
    # side effects
    file_hashes: dict[str, str]             # sha256 of each file written in this timeline, by normalized path
    op_seq: int                             # side effects decided in this timeline
    branch: str                             # "main", then a new id after each time travel
    # the run record, as v0's RunResult and the harness record it
    tool_calls: Annotated[list[dict[str, Any]], operator.add]
    files_written: Annotated[list[str], operator.add]
    status: Status
    answer: str
    refusal: dict[str, Any] | None          # a refusal's stop_details (type, category, explanation): which classifier
                                            # refused (the Haiku 5.5 trial, docs/haiku-5-5-plan.md §3.2)
