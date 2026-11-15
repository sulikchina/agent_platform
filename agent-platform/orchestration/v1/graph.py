"""v1 (Stage 3): v0's agent loop as a LangGraph graph (docs/stage3-plan.md §4; docs/recovery-semantics.md §10).

Seven nodes over orchestration/state.py, checkpointed after each one to <run_dir>/checkpoints.sqlite with
durability="sync":

    START → guard → call_model → next_call → execute_call → next_call → ... → deliver_results → guard
                                     └─ notify → approval (interrupt) → execute_call or next_call

guard, next_call and deliver_results are pure, and so is approval apart from its interrupt(); call_model and
execute_call act, one call per step, and notify tells the notifier. Every edge after a node is a conditional edge
that reads the state, never the node's return value, so a fork made with update_state(as_node=...) continues where
its checkpoint did (time travel).

v1 imports v0's system prompt, tools, Workspace, argument check and budgets, and through orchestration/model_profiles.py
v0's request settings and prices for its model, so the two agents cannot drift apart (tests/test_v0_v1_parity.py). On
another model of the profiles (the Haiku 5.5 trial, docs/haiku-5-5-plan.md) v1 sends that model's request and prices
each request on its own card.
"""

from __future__ import annotations

import dataclasses
import hashlib
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import closing, contextmanager
from dataclasses import KW_ONLY, dataclass, field
from pathlib import Path
from typing import Any
from uuid import uuid4

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from agent import PRICE_PER_MTOK, Budget, RunResult, _add_usage, _as_dict, _check_args, _execute
from model_profiles import DEFAULT_MODEL, LEGACY_MODEL, profile_for
from side_effect_ledger import Ledger, operation_key, payload_hash
from state import AgentState
from v1.approval import Rule, approval_id, load_policy, match, normalize, spec_rule
from v1.checkpoints import CHECKPOINTS, ThreadBusy, open_checkpointer, thread_lock
from v1.prompt import SYSTEM_PROMPT, TOOLS
from v1.skills import SKILL_TOOLS, Skill, catalog_text, load_snapshot, run_skill_tool
from v1.spec_gate import Feature, spec_files_sha256
from v1.worktree_check import differences, file_sha256
from workspace import SKIP_DIRS, Workspace, WorkspaceError

__all__ = ["Agent", "ExtraTool", "Feature", "FeatureTimeTravelRefused", "Notifier", "Result", "StaleDecision",
           "ThreadBusy", "TimeTravelRefused", "history", "resume", "start", "time_travel"]

NODES = ("guard", "call_model", "next_call", "notify", "approval", "execute_call", "deliver_results")
# LangGraph's limit on steps per call. The budgets end a run long before it; it only stops a loop.
RECURSION_LIMIT = 10_000
TOOL_ERRORS = (WorkspaceError, KeyError, ValueError, OSError)       # what v0 turns into an error result
SKILL_SCHEMAS = {schema["name"]: schema for schema in SKILL_TOOLS}  # load_skill and read_skill_file (Stage 4)


@dataclass
class ExtraTool:
    """A tool beyond v0's (the lab's mock issue tracker), run as a side effect. run(key, input) gets the operation
    key, as an idempotency key; lookup(key), if given, finds what was already done under that key."""
    schema: dict[str, Any]
    run: Callable[[str, dict[str, Any]], str]
    lookup: Callable[[str], str | None] | None = None


@dataclass
class Notifier:
    """Told once before each approval pause, keyed by the pause's approval_id. Stage 3 configures none."""
    run: Callable[[str, dict[str, Any]], str]
    lookup: Callable[[str], str | None] | None = None


@dataclass
class Agent:
    client: Any                 # anthropic.Anthropic() or a fake with messages.create(**kwargs), as in v0
    ws: Workspace               # v0's Workspace; ws.sandbox.read_only must be True
    budget: Budget
    run_dir: Path               # checkpoints.sqlite and the thread locks: git-ignored, it holds the product's code
    run_id: str
    task_id: str
    _: KW_ONLY
    model: str = DEFAULT_MODEL  # a model of orchestration/model_profiles.py
    extra_tools: Sequence[ExtraTool] = ()
    notifier: Notifier | None = None
    fault: Callable[[str, str], None] | None = None     # fault(point, name): a crash hook (recovery-semantics §10)
    # The run's snapshot of the skill packages (v1.skills.make_snapshot; docs/stage4-plan.md §4.4): their catalog ends
    # the system prompt and the two skill tools serve them. None: no skills, and the reference runs' request.
    skills: Sequence[Skill] | None = None
    # Feature mode (Stage 5, docs/stage5-plan.md §4.4): the feature the thread builds. None is Stage 4's v1, and the
    # feature-mode rules (R5, R6) do nothing.
    feature: Feature | None = None

    @property
    def thread_id(self) -> str:
        return f"{self.run_id}:{self.task_id}"


@dataclass
class Result(RunResult):
    """v0's RunResult (its fields first, so asdict() keeps v0's names) and what v1 adds."""
    thread_id: str = ""
    approval: dict[str, Any] | None = None      # the pending or last approval, with its id (decision D4)
    possibly_billed: int = 0                    # model requests with no recorded reply: their cost is unknown
    files_written: list[str] = field(default_factory=list)
    refusal: dict[str, Any] | None = None       # a refusal's stop_details: type, category, explanation
    skills: list[dict[str, str]] | None = None  # the thread's skill set (Stage 4), or None: it ran without skills
    skills_catalog_sha256: str | None = None    # the sha256 of the catalog as sent in the system prompt
    feature: str | None = None                  # the thread's feature (Stage 5), or None: no feature mode


class StaleDecision(Exception):
    """A decision that answers no waiting pause: without its approval_id, with another pause's id, or when nothing
    waits. Nothing ran and nothing was written (recovery-semantics §5)."""


class FeatureTimeTravelRefused(Exception):
    """Time travel is not available to a feature thread (docs/stage5-plan.md §4.4): its copied constitution and an
    earlier thread's writes are paths no checkpoint expects, so the worktree check would always refuse. Nothing ran."""


class TimeTravelRefused(Exception):
    """The worktree differs from what the checkpoint expects. Nothing ran (recovery-semantics §6)."""

    def __init__(self, differences: list[str]) -> None:
        super().__init__("time travel refused: " + "; ".join(differences))
        self.differences = differences


@dataclass
class _Correlated:
    """The workspace's sandbox, with the call's correlation id added to every run (recovery-semantics §10)."""
    sandbox: Any
    correlation_id: str

    def run(self, argv: list[str], **options: Any) -> Any:
        return self.sandbox.run(argv, **options, correlation_id=self.correlation_id)


def _transcript(values: dict[str, Any]) -> list[dict[str, Any]]:
    """v0's transcript: the messages, with each assistant message's stop_reason put back."""
    stop_reasons = iter(values.get("stop_reasons", []))
    return [dict(message, stop_reason=next(stop_reasons)) if message["role"] == "assistant" else message
            for message in values.get("messages", [])]


def _turn_text(state: AgentState) -> str:
    """The model's text in the turn whose calls are pending (the last message), as v0 computes its answer."""
    return "".join(b["text"] for b in state["messages"][-1]["content"] if b.get("type") == "text").strip()


def _record(state: AgentState, call: dict[str, Any]) -> dict[str, Any]:
    """A call as v0 records it in tool_calls (without is_error until it runs or is refused)."""
    return {"turn": state["turns"], "name": call["name"], "input": call["input"]}


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class _Run:
    """One call of start, resume or time_travel (or a read by history, with no ledger): the agent, the ledger, the
    rules, the compiled graph, and the mark from which this process counts active time."""

    def __init__(self, agent: Agent, ledger: Ledger | None, rules: list[Rule]) -> None:
        self.agent, self.ledger, self.rules = agent, ledger, rules
        self.profile = profile_for(agent.model)     # an unknown model fails here, before anything runs
        self.thread_id = agent.thread_id
        self.tools = {tool.schema["name"]: tool for tool in agent.extra_tools}
        self.config: dict[str, Any] = {"configurable": {"thread_id": self.thread_id},
                                       "recursion_limit": RECURSION_LIMIT}
        self.mark = time.monotonic()
        self.graph: Any = None
        self.offer(None)
        self.use_feature(None)

    def offer(self, skills: Sequence[Skill] | None) -> None:
        """The thread's skills, as its run's snapshot holds them: their catalog ends v0's system prompt, and the two
        skill tools come after v0's six (docs/stage4-plan.md §4.4). Without skills, v0's prompt and tools."""
        self.skills = {skill.name: skill for skill in skills} if skills else None
        self.system = SYSTEM_PROMPT + "\n" + catalog_text(list(self.skills.values())) if self.skills else SYSTEM_PROMPT
        self.schemas = TOOLS + (SKILL_TOOLS if self.skills else []) + [tool.schema for tool in self.agent.extra_tools]

    def use_feature(self, feature: Feature | None) -> None:
        """The thread's feature: R5 and R6 act only with one (docs/stage5-plan.md §4.4)."""
        self.feature = feature
        self.spec_gate = spec_rule(self.rules) if feature is not None else None

    def compile(self, saver: SqliteSaver) -> None:
        graph = StateGraph(AgentState)
        for name in NODES:
            graph.add_node(name, getattr(self, name))
        graph.add_edge(START, "guard")
        graph.add_conditional_edges("guard", self.after_guard, ["call_model", END])
        graph.add_conditional_edges("call_model", self.after_call_model, ["next_call", END])
        graph.add_conditional_edges("next_call", self.after_next_call,
                                    ["deliver_results", "notify", "execute_call", END])
        graph.add_edge("notify", "approval")
        graph.add_conditional_edges("approval", self.after_approval, ["execute_call", "next_call"])
        graph.add_conditional_edges("execute_call", self.after_execute_call, ["next_call", END])
        graph.add_edge("deliver_results", "guard")
        self.graph = graph.compile(checkpointer=saver)

    # helpers

    def fault(self, point: str, name: str) -> None:
        if self.agent.fault is not None:
            self.agent.fault(point, name)

    def tick(self, state: AgentState) -> float:
        """active_seconds with the time since the mark, which moves on. Every node adds its time, so a crash loses at
        most one node's, and the time between processes (waiting for a human) is never counted."""
        now = time.monotonic()
        seconds = state["active_seconds"] + (now - self.mark)
        self.mark = now
        return seconds

    def refusal(self, call: dict[str, Any]) -> WorkspaceError | None:
        """v0's argument check (an extra tool's own), and for a write its path: the error result v0 would give, or
        None. Refused calls never pause and never reach the ledger (recovery-semantics §2)."""
        try:
            self.check_args(call)
            if call["name"] == "write_file":
                self.write_target(call)
        except WorkspaceError as exc:
            return exc
        return None

    def check_args(self, call: dict[str, Any]) -> None:
        name, args = call["name"], call["input"]
        tool = self.tools.get(name)
        skill_tool = SKILL_SCHEMAS.get(name) if self.skills else None
        if tool is None and skill_tool is None:
            _check_args(name, args)
            return
        schema = (tool.schema if tool is not None else skill_tool)["input_schema"]  # v0's messages, its own parameters
        allowed, required = set(schema.get("properties", {})), set(schema.get("required", []))
        unknown = sorted(set(args) - allowed)
        if unknown:
            raise WorkspaceError(f"unknown parameter(s) for {name}: {', '.join(unknown)}; "
                                 f"allowed: {', '.join(sorted(allowed)) or 'none'}")
        missing = sorted(required - set(args))
        if missing:
            raise WorkspaceError(f"missing required parameter(s) for {name}: {', '.join(missing)}")

    def write_target(self, call: dict[str, Any]) -> str:
        """The normalized path of a write (approval.normalize), or WorkspaceError. It also applies the rule v0's
        Workspace.write_file applies before writing, with v0's message, so such a write is refused before the
        ledger as well (recovery-semantics §2), and its path never reaches a ledger row."""
        path = call["input"]["path"]
        normalized = normalize(self.agent.ws, path)
        parts = normalized.split("/")
        if any(part in SKIP_DIRS for part in parts) or parts[-1].startswith(".env"):
            raise WorkspaceError(f"writing here is not allowed: {path}")
        return normalized

    def write_key(self, state: AgentState, call: dict[str, Any]) -> tuple[str, str, dict[str, Any], str]:
        """A write's normalized path, content hash, payload and key. The key holds the branch and the write's place
        in the sequence, all from the checkpointed state, and never the model's call id (recovery-semantics §3)."""
        path = self.write_target(call)
        digest = _sha256(call["input"]["content"].encode("utf-8"))  # v0 writes UTF-8 with "\n", untranslated
        payload = {"branch": state["branch"], "op_seq": state["op_seq"] + 1, "path": path, "sha256": digest}
        return path, digest, payload, operation_key(self.thread_id, self.agent.task_id, "execute_call", "write_file",
                                                    payload)

    def external_key(self, call: dict[str, Any]) -> str:
        """An external side effect's key: its input, with no branch, so the same content is done at most once per
        task, in any branch (recovery-semantics §3)."""
        return operation_key(self.thread_id, self.agent.task_id, "execute_call", call["name"], call["input"])

    def spec_sha256(self) -> str:
        """The feature's three spec files, hashed as they are now (v1 never parses them)."""
        return spec_files_sha256(self.agent.ws.root.resolve() / self.feature.folder)

    def spec_reason(self, state: AgentState, call: dict[str, Any]) -> tuple[str, Rule, str | None, str | None] | None:
        """R6, in feature mode: a write outside the feature's folder, or the finish, waits while the three spec files
        differ from their approved version. Its approval lives only in spec_approval (docs/stage5-plan.md §4.4)."""
        if self.spec_gate is None:
            return None
        if call["name"] == "finish":
            path, key = None, None
        elif call["name"] == "write_file":
            path, _, _, key = self.write_key(state, call)
            if self.feature.holds(path):
                return None
        else:
            return None
        approved = state.get("spec_approval")
        if approved is not None and approved["sha256"] == self.spec_sha256():
            return None
        return ("spec", self.spec_gate, key, path)

    def gate_approved(self, state: AgentState, key: str, rule: Rule) -> bool:
        """A `gate` rule's approval of this write: in feature mode its own record, for this key and rule, so that R6's
        answer never approves it; without feature mode the last approval's key, as in Stage 3."""
        if self.feature is None:
            return self.approved(state, key)
        approved = state.get("gate_approval")
        return approved is not None and approved["key"] == key and approved["rule"] == rule.id

    def approved(self, state: AgentState, key: str) -> bool:
        """Whether the last approval approves exactly this operation key (an approval is bound to its payload)."""
        approval = state["approval"]
        return approval is not None and approval["key"] == key and approval["decision"] == "approve"

    def reconcile_id(self, state: AgentState, call: dict[str, Any], key: str, row: dict[str, Any]) -> str:
        """A reconcile pause's id also holds the attempts the ledger counted, so each attempt whose outcome is unknown
        gets a pause of its own, and an answer to an earlier one is stale (Codex's review of steps 2-5)."""
        return approval_id(self.thread_id, state["branch"], "reconcile", call["id"], f"{key}#{row['attempts']}")

    def reconcile_approved(self, state: AgentState, call: dict[str, Any], key: str, row: dict[str, Any]) -> bool:
        """An approval of a reconcile pause covers one attempt: the one after the pause it answered. Once that attempt
        has started (the ledger counted it), the approval no longer runs anything."""
        return self.approved(state, key) and state["approval"]["id"] == self.reconcile_id(state, call, key, row)

    def pause_reason(self, state: AgentState) -> tuple[str, Rule | None, str | None, str | None] | None:
        """Why the call at the head of the queue waits for a human, as (source, rule, key, path), or None."""
        call = state["pending_calls"][0]
        if self.refusal(call) is not None:
            return None
        if call["name"] == "request_human_approval":
            rule = match(self.rules, "request_human_approval", None)
            return ("model", rule, None, None) if rule is not None else None
        if (spec := self.spec_reason(state, call)) is not None:
            return spec                                     # R6 first; a write's `gate` rule after its approval
        if call["name"] == "write_file":
            path, _, _, key = self.write_key(state, call)
            rule = match(self.rules, "write_file", path, self.feature is not None)
            return ("gate", rule, key, path) if rule is not None and not self.gate_approved(state, key, rule) else None
        tool = self.tools.get(call["name"])
        if tool is not None and tool.lookup is None:
            key = self.external_key(call)
            row = self.ledger.get(key)
            if row is not None and row["status"] == "pending" and not self.reconcile_approved(state, call, key, row):
                return ("reconcile", None, key, None)       # it may have run before a crash: a human decides
        return None

    def budget_status(self, state: AgentState) -> str | None:
        """v0's checks before every model call, in v0's order: turns, time, cost (recovery-semantics §7)."""
        budget = self.agent.budget
        if state["turns"] >= budget.max_turns:
            return "budget_turns"
        if state["active_seconds"] + (time.monotonic() - self.mark) >= budget.max_seconds:
            return "budget_time"
        if self.spent() >= budget.max_cost_usd:
            return "budget_cost"
        return None

    def spent(self) -> float:
        """The thread's cost so far. On a model with one card, v0's formula on the summed usage, as in Stage 3; on one
        with two, the sum of each request's recorded cost, since the summed usage cannot tell which card a request
        paid (docs/haiku-5-5-plan.md §3.2)."""
        if self.profile.long_prices is None:
            return self.profile.cost(self.ledger.usage(self.thread_id))
        return self.ledger.cost(self.thread_id)

    def handled(self, state: AgentState, call: dict[str, Any], content: str, is_error: bool,
                **changes: Any) -> dict[str, Any]:
        """The call leaves the queue with its result for the model, and is recorded as v0 records it."""
        spec = state.get("spec_approval")
        if spec and spec.get("note") and not spec.get("delivered") and spec.get("call_id") == call["id"]:
            # R6's note reaches the model with the call it answered, whatever decides that call (§4.4)
            content = f"{content}\n\napproved by the reviewer (the spec files): {spec['note']}"
            changes.setdefault("spec_approval", spec | {"delivered": True})
        result = {"type": "tool_result", "tool_use_id": call["id"], "content": content, "is_error": is_error}
        return {"pending_calls": state["pending_calls"][1:], "tool_results": state["tool_results"] + [result],
                "tool_calls": [_record(state, call) | {"is_error": is_error}], "active_seconds": self.tick(state),
                **changes}

    def begin(self, key: str, operation: str, payload: dict[str, Any], node: str = "execute_call",
              **fields: Any) -> None:
        """Step 1 of the ledger protocol (recovery-semantics §4): a pending row, committed before the action."""
        self.ledger.begin({"key": key, "thread_id": self.thread_id, "task_id": self.agent.task_id, "node": node,
                           "operation": operation, "payload_hash": payload_hash(payload),
                           "correlation_id": f"{self.thread_id}:{key}", **fields})
        self.fault("after_pending", operation)

    def done(self, key: str, operation: str, result: str) -> str:
        """Step 3: the only place a row becomes done, and only after a success."""
        self.ledger.finish(key, result)
        self.fault("after_done", operation)
        return result

    # nodes

    def guard(self, state: AgentState) -> dict[str, Any]:
        self.fault("enter", "guard")
        status = self.budget_status(state)
        update: dict[str, Any] = {"active_seconds": self.tick(state)}
        return update | {"status": status, "answer": ""} if status else update

    def call_model(self, state: AgentState) -> dict[str, Any]:
        self.fault("enter", "call_model")
        status = self.budget_status(state)      # again: a resume after a crash here re-runs this node, not guard
        if status:
            return {"status": status, "answer": "", "active_seconds": self.tick(state)}
        row = self.ledger.start_model_call(self.thread_id, self.agent.task_id)
        try:
            # The model's request (orchestration/model_profiles.py). On Haiku 4.5 it is v0's exact request
            # (orchestration/v0/agent.py): temperature goes through extra_body in anthropic 1.x.
            response = self.agent.client.messages.create(
                model=self.profile.model, max_tokens=self.profile.max_tokens, system=self.system,
                tools=self.schemas, messages=state["messages"], cache_control={"type": "ephemeral"},
                **self.profile.request)
        except Exception as exc:  # recorded as a failure of the run, not raised, as in v0
            self.ledger.fail_model_call(row, exc)
            return {"status": "api_error", "answer": f"{type(exc).__name__}: {exc}",
                    "active_seconds": self.tick(state)}
        usage = dict.fromkeys(PRICE_PER_MTOK, 0)
        _add_usage(usage, response.usage)
        details = getattr(response.usage, "output_tokens_details", None)     # thinking tokens, on a thinking model
        self.ledger.finish_model_call(row, getattr(response, "id", None), usage, self.profile.cost(usage),
                                      model=getattr(response, "model", None),
                                      thinking_tokens=getattr(details, "thinking_tokens", 0) or 0)
        self.fault("after_reply", "call_model")
        content = [_as_dict(block) for block in response.content]
        update = {"messages": [{"role": "assistant", "content": content}], "stop_reasons": [response.stop_reason],
                  "turns": state["turns"] + 1, "active_seconds": self.tick(state)}
        text = "".join(b["text"] for b in content if b["type"] == "text").strip()
        if response.stop_reason == "refusal":
            details = getattr(response, "stop_details", None)      # which classifier refused, on Haiku 5.5
            return update | {"status": "refusal", "answer": text,
                             "refusal": _as_dict(details) if details is not None else None}
        if response.stop_reason == "max_tokens":
            return update | {"status": "max_tokens", "answer": text}
        calls = [b for b in content if b["type"] == "tool_use"]
        if not calls:
            return update | {"status": "ended_without_finish", "answer": text}
        return update | {"pending_calls": calls, "tool_results": []}

    def next_call(self, state: AgentState) -> dict[str, Any]:
        """Takes the call at the head of the queue, in v0's order. finish ends the run; so does the model's request
        for approval when no rule pauses it (v0's behaviour). The routing is in after_next_call."""
        self.fault("enter", "next_call")
        update: dict[str, Any] = {"active_seconds": self.tick(state)}
        if not state["pending_calls"]:
            return update
        call = state["pending_calls"][0]
        if self.refusal(call) is not None:
            return update
        if call["name"] == "finish":
            if self.spec_reason(state, call) is not None:
                return update                   # R6 holds the finish until the spec files are approved: a pause
            return update | {"status": "finished", "answer": call["input"]["answer"],
                             "tool_calls": [_record(state, call)]}
        if call["name"] == "request_human_approval" and match(self.rules, "request_human_approval", None) is None:
            return update | {"status": "approval_requested", "answer": call["input"]["reason"],
                             "tool_calls": [_record(state, call)]}
        return update

    def notify(self, state: AgentState) -> dict[str, Any]:
        """The pause's record (decision D4: the model's words stay in `answer`, the gate's go here)."""
        self.fault("enter", "notify")
        call = state["pending_calls"][0]
        source, rule, key, path = self.pause_reason(state)
        sha = self.spec_sha256() if source == "spec" else None
        if rule is None:
            description = (f"{call['name']} may have run before a crash, and whether it did cannot be looked up: "
                           "approve to run it, or reject to skip it")
        elif source == "spec":
            description = (f"{call['name']}{f' to {path}' if path else ''} waits for the owner's approval of the "
                           f"three spec files in {self.feature.folder} ({rule.id}: {rule.why})")
        else:
            description = f"{call['name']}{f' to {path}' if path else ''} matches {rule.id}: {rule.why}"
        if source == "reconcile":
            pause_id = self.reconcile_id(state, call, key, self.ledger.get(key))
        elif source == "spec":      # the id holds the files' hash: an answer for other files is stale (§4.4)
            pause_id = approval_id(self.thread_id, state["branch"], source, call["id"], f"{key or ''}#{sha}")
        else:
            pause_id = approval_id(self.thread_id, state["branch"], source, call["id"], key)
        record = {"id": pause_id, "source": source,
                  "rule": rule.id if rule is not None else None, "description": description,
                  "call_id": call["id"], "tool": call["name"], "path": path, "key": key, "decision": None,
                  "note": None}
        if source == "spec":
            record |= {"spec_sha256": sha, "spec_paths": self.feature.paths()}
        if self.agent.notifier is not None:
            self.notify_once(record)
        answer = call["input"]["reason"] if source == "model" else _turn_text(state)
        return {"approval": record, "status": "approval_requested", "answer": answer,
                "active_seconds": self.tick(state)}

    def notify_once(self, record: dict[str, Any]) -> None:
        """The notification before a pause, through the ledger and keyed by the pause's id: at most once per pause,
        however often the thread restarts while it waits (recovery-semantics §2, §3). A pending notification that
        cannot be looked up is not sent again: it may have gone out before a crash."""
        notifier = self.agent.notifier
        payload = {"approval_id": record["id"]}
        key = operation_key(self.thread_id, self.agent.task_id, "notify", "notify", payload)
        row = self.ledger.get(key)
        if row is not None and row["status"] == "done":
            return
        if row is None:
            self.begin(key, "notify", payload, node="notify")
        elif notifier.lookup is None:
            return
        elif (found := notifier.lookup(key)) is not None:
            self.done(key, "notify", found)
            return
        self.ledger.started(key)                            # the execution-event log (Stage 6): it only records
        result = notifier.run(key, record)
        self.ledger.ended(key, True)
        self.fault("after_action", "notify")
        self.done(key, "notify", result)

    def approval(self, state: AgentState) -> dict[str, Any]:
        """The pause, and the answer's transitions (recovery-semantics §5). Nothing runs before interrupt(): on resume
        the node restarts from its beginning. Every accepted answer takes the call out of the queue: an approved side
        effect through execute_call, which runs it once; any other answer here, as the call's result."""
        self.fault("enter", "approval")
        answer = interrupt(state["approval"])           # resume() has bound the answer to this pause's id
        record = state["approval"] | {"decision": answer["decision"], "note": answer.get("note")}
        if answer["decision"] == "approve" and record["source"] in ("gate", "reconcile"):
            update = {"approval": record, "status": "running", "answer": "", "active_seconds": self.tick(state)}
            if record["source"] == "gate" and self.feature is not None:
                update["gate_approval"] = {"key": record["key"], "rule": record["rule"], "approval_id": record["id"]}
            return update
        if answer["decision"] == "approve" and record["source"] == "spec":
            # The call stays queued: after_approval sends it to next_call, which asks its `gate` rule or runs it. The
            # approval holds only for the files its pause showed; changed since, R6 asks again under a new id.
            update = {"approval": record, "status": "running", "answer": "", "active_seconds": self.tick(state)}
            if record["spec_sha256"] == self.spec_sha256():
                update["spec_approval"] = {"sha256": record["spec_sha256"], "approval_id": record["id"],
                                           "call_id": record["call_id"], "note": record.get("note") or "",
                                           "delivered": False}
            return update
        approved = answer["decision"] == "approve"     # the model's own request (approved or not), or a rejection
        text = f"{'approved' if approved else 'rejected'} by the reviewer: {answer.get('note') or ''}"
        return self.handled(state, state["pending_calls"][0], text, not approved, approval=record,
                            status="running", answer="")

    def execute_call(self, state: AgentState) -> dict[str, Any]:
        """Runs the call at the head of the queue: side effects through the ledger (recovery-semantics §2, §4),
        re-runnable tools directly."""
        self.fault("enter", "execute_call")
        call = state["pending_calls"][0]
        refused = self.refusal(call)
        if refused is not None:
            return self.handled(state, call, f"Error: {refused}", True)
        if call["name"] == "write_file":
            return self.write(state, call)
        if call["name"] in self.tools:
            return self.external(state, call)
        if self.skills and call["name"] in SKILL_SCHEMAS:
            return self.read_skill(state, call)
        try:
            if call["name"] == "run_tests":
                content = self.run_tests(call)
            else:
                content = _execute(self.agent.ws, call["name"], call["input"])
        except TOOL_ERRORS as exc:
            return self.handled(state, call, f"Error: {exc}", True)
        return self.handled(state, call, content, False)

    def write(self, state: AgentState, call: dict[str, Any]) -> dict[str, Any]:
        """write_file, at most once per key. The key holds the branch and the place in the sequence, so A, B, A, B
        makes four writes; op_seq moves on only when a write is done, so a retry after a failure has the same key."""
        path, digest, payload, key = self.write_key(state, call)
        rule = match(self.rules, "write_file", path, self.feature is not None)
        if self.spec_reason(state, call) is not None or (rule is not None and not self.gate_approved(state, key, rule)):
            return {"active_seconds": self.tick(state)}     # an approval is missing: next_call asks for it
        content = call["input"]["content"]
        target = self.agent.ws.root.resolve() / path
        row = self.ledger.get(key)
        if row is not None and row["status"] == "done":     # always a success; but is the file still as written?
            if file_sha256(target) != row["content_sha256"]:
                return {"status": "recovery_conflict", "answer": f"{path} was changed outside the agent after it "
                        "wrote it", "tool_calls": [_record(state, call)], "active_seconds": self.tick(state)}
            return self.wrote(state, call, row["result"], path, digest)
        if row is None:
            self.begin(key, "write_file", payload, branch=state["branch"], op_seq=state["op_seq"] + 1, path=path,
                       content_sha256=digest)
        elif file_sha256(target) == digest:                 # pending: it was written before a crash
            text = f"wrote {len(content.splitlines())} lines to {call['input']['path']}"      # v0's result text
            return self.wrote(state, call, self.done(key, "write_file", text), path, digest)
        else:
            self.ledger.retry(key)                          # pending, and the file does not hold it: write again
        self.ledger.started(key)                            # the execution-event log (Stage 6): it only records
        try:
            result, failed = _execute(self.agent.ws, "write_file", call["input"]), False
        except TOOL_ERRORS as exc:
            result, failed = f"Error: {exc}", True
        self.ledger.ended(key, not failed)
        self.fault("after_action", "write_file")            # after the action, whether it succeeded or failed
        if failed:
            return self.handled(state, call, result, True)  # the row stays pending: the next attempt reconciles it
        return self.wrote(state, call, self.done(key, "write_file", result), path, digest)

    def wrote(self, state: AgentState, call: dict[str, Any], result: str, path: str, digest: str) -> dict[str, Any]:
        """A done write: only then does the timeline record it (its hash, its place in the sequence, the record)."""
        return self.handled(state, call, result, False, file_hashes={**state["file_hashes"], path: digest},
                            op_seq=state["op_seq"] + 1, files_written=[path])

    def external(self, state: AgentState, call: dict[str, Any]) -> dict[str, Any]:
        """An extra tool's side effect, at most once per key. A pending row is reconciled with lookup(key); without
        a lookup, a human decides (a reconcile pause) instead of a guess."""
        name, args, tool = call["name"], call["input"], self.tools[call["name"]]
        key = self.external_key(call)
        row = self.ledger.get(key)
        if row is not None and row["status"] == "done":
            return self.handled(state, call, row["result"], False)
        if row is None:
            self.begin(key, name, args)                         # counts the first attempt
        elif tool.lookup is None:
            if not self.reconcile_approved(state, call, key, row):
                return {"active_seconds": self.tick(state)}     # stays queued: next_call routes it to a pause
            self.ledger.retry(key)                              # spends the approval before the action runs
        elif (found := tool.lookup(key)) is not None:
            return self.handled(state, call, self.done(key, name, found), False)
        else:
            self.ledger.retry(key)
        self.ledger.started(key)                                # the execution-event log (Stage 6)
        try:
            result, failed = tool.run(key, args), False
        except TOOL_ERRORS as exc:
            result, failed = f"Error: {exc}", True
        self.ledger.ended(key, not failed)
        self.fault("after_action", name)
        if failed:
            return self.handled(state, call, result, True)
        return self.handled(state, call, self.done(key, name, result), False)

    def read_skill(self, state: AgentState, call: dict[str, Any]) -> dict[str, Any]:
        """load_skill or read_skill_file from the thread's snapshot: read-only, so run directly, as read_file is, with
        no ledger row and no sandbox run (docs/stage4-plan.md §4.4)."""
        try:
            content, failed = run_skill_tool(self.skills, call["name"], call["input"]), False
        except TOOL_ERRORS as exc:
            content, failed = f"Error: {exc}", True
        self.fault("after_skill", call["name"])            # after the read, before the step's checkpoint
        return self.handled(state, call, content, failed)

    def run_tests(self, call: dict[str, Any]) -> str:
        """v0's run_tests (its command, timeout, environment and output), with the call's correlation id. Re-runnable:
        at least once (recovery-semantics §2)."""
        ws = self.agent.ws
        correlated = dataclasses.replace(ws, sandbox=_Correlated(ws.sandbox, f"{self.thread_id}:{call['id']}"))
        output = correlated.run_tests()
        self.fault("after_tests", "run_tests")
        return output

    def deliver_results(self, state: AgentState) -> dict[str, Any]:
        """All the results of the turn as one user message, as the API needs them."""
        self.fault("enter", "deliver_results")
        return {"messages": [{"role": "user", "content": state["tool_results"]}], "tool_results": [],
                "active_seconds": self.tick(state)}

    # edges: each reads the state after its node, so update_state(as_node=...) routes a fork the same way

    def after_guard(self, state: AgentState) -> str:
        return END if state["status"] != "running" else "call_model"

    def after_call_model(self, state: AgentState) -> str:
        return END if state["status"] != "running" else "next_call"

    def after_next_call(self, state: AgentState) -> str:
        if state["status"] != "running":
            return END
        if not state["pending_calls"]:
            return "deliver_results"
        return "notify" if self.pause_reason(state) is not None else "execute_call"

    def after_approval(self, state: AgentState) -> str:
        approval = state["approval"]
        if approval["decision"] == "approve" and approval["source"] in ("gate", "reconcile"):
            return "execute_call"
        return "next_call"

    def after_execute_call(self, state: AgentState) -> str:
        return END if state["status"] != "running" else "next_call"

    # the record

    def result(self) -> Result:
        values = self.graph.get_state(self.config).values
        usage = self.ledger.usage(self.thread_id)
        tool_calls = list(values.get("tool_calls", []))
        approval = values.get("approval")
        if values.get("status") == "approval_requested" and approval and approval["decision"] is None:
            tool_calls.append(_record(values, values["pending_calls"][0]))      # the call it pauses on
        return Result(status=values["status"], answer=values["answer"], turns=values["turns"],
                      cost_usd=round(self.spent(), 6), seconds=round(values["active_seconds"], 2), usage=usage,
                      tool_calls=tool_calls, transcript=_transcript(values), thread_id=self.thread_id,
                      approval=approval, possibly_billed=self.ledger.possibly_billed(self.thread_id),
                      files_written=list(values.get("files_written", [])), refusal=values.get("refusal"),
                      skills=values.get("skills"), feature=values.get("feature"),
                      skills_catalog_sha256=_sha256(catalog_text(list(self.skills.values())).encode("utf-8"))
                      if self.skills else None)


def _initial_state(agent: Agent, task_prompt: str) -> dict[str, Any]:
    state = {"run_id": agent.run_id, "task_id": agent.task_id, "model": agent.model,
             "skills": [_entry(skill) for skill in agent.skills] if agent.skills else None,
             "messages": [{"role": "user", "content": task_prompt}],
             "stop_reasons": [], "pending_calls": [], "tool_results": [], "turns": 0, "active_seconds": 0.0,
             "approval": None, "file_hashes": {}, "op_seq": 0, "branch": "main", "tool_calls": [],
             "files_written": [], "status": "running", "answer": ""}
    if agent.feature is not None:       # feature mode only, so that a thread without it is Stage 4's, key for key
        state |= {"feature": agent.feature.id, "spec_approval": None, "gate_approval": None}
    return state


def _require_the_threads_model(agent: Agent, values: dict[str, Any]) -> None:
    """A thread runs on one model for its whole life: Haiku 5.5's thinking blocks stay valid only with the model that
    made them (docs/haiku-5-5-plan.md §3.2). A thread whose state names no model was started before the model was
    stored, on LEGACY_MODEL."""
    model = values.get("model", LEGACY_MODEL)
    if agent.model != model:
        raise ValueError(f"thread {agent.thread_id} runs on {model}, and an Agent on {agent.model} cannot continue it: "
                         f"a thread keeps its model; nothing ran")


def _the_threads_skills(agent: Agent, values: dict[str, Any]) -> list[Skill] | None:
    """A thread keeps the skill set it started with, through an update or a rollback of the packages: resume and time
    travel serve its run's snapshot, checked against the set its state names, whatever agent-platform/skills/ holds
    (docs/stage4-plan.md §4.6). An Agent given another set cannot continue it; a thread whose state names no set runs
    without skills."""
    started = values.get("skills")
    given = [_entry(skill) for skill in agent.skills] if agent.skills else None
    if given is not None and given != started:
        raise ValueError(f"thread {agent.thread_id} runs with the skills {_names(started)}, and an Agent with "
                         f"{_names(given)} cannot continue it: a thread keeps its skill set; nothing ran")
    return load_snapshot(agent.run_dir, started) if started else None


def _the_threads_feature(agent: Agent, values: dict[str, Any]) -> Feature | None:
    """A thread builds one feature for its whole life, or none (docs/stage5-plan.md §4.4): an Agent given another
    cannot continue it; an Agent given none continues it with its own."""
    started = values.get("feature")
    given = agent.feature.id if agent.feature is not None else None
    if given is not None and given != started:
        raise ValueError(f"thread {agent.thread_id} builds {started or 'no feature'}, and an Agent for {given} cannot "
                         "continue it: a thread keeps its feature; nothing ran")
    return Feature(started) if started else None


def _names(entries: list[dict[str, str]] | None) -> str:
    return ", ".join(f"{e['name']} {e['version']}" for e in entries) if entries else "none"


def _require_read_only_tests(agent: Agent) -> None:
    if getattr(agent.ws.sandbox, "read_only", None) is not True:
        raise ValueError("v1 runs the tests only on a read-only worktree, so that code run by the tests cannot "
                         "change a file behind the approval rules (recovery-semantics §5): give the workspace a "
                         "sandbox with read_only=True")


@contextmanager
def _session(agent: Agent) -> Iterator[_Run]:
    """The checkpointer, the ledger on its own connection to the same file, the rules and the compiled graph."""
    with open_checkpointer(agent.run_dir) as saver, closing(Ledger(agent.run_dir / CHECKPOINTS)) as ledger:
        run = _Run(agent, ledger, load_policy())
        run.compile(saver)
        yield run


def _the_runs_snapshot(agent: Agent) -> list[Skill] | None:
    """agent.skills, checked to be the run's snapshot (<run_dir>/skills/<name>/) as it is on disk, so the skill tools
    serve that copy and never agent-platform/skills/ (docs/stage4-plan.md §4.4, §4.6)."""
    if not agent.skills:
        return None
    for skill in agent.skills:
        if Path(skill.path).resolve() != (agent.run_dir / "skills" / skill.name).resolve():
            raise ValueError(f"the skill {skill.name} is read from {skill.path}, not from the run's snapshot in "
                             f"{agent.run_dir / 'skills'}: give the Agent v1.skills.make_snapshot's copies; nothing ran")
    return load_snapshot(agent.run_dir, [_entry(skill) for skill in agent.skills])


def _entry(skill: Skill) -> dict[str, str]:
    return {"name": skill.name, "version": skill.version, "sha256": skill.sha256}


def start(agent: Agent, task_prompt: str) -> Result:
    """Runs a new thread until it ends or pauses. An exception raised in a node (a crash hook's too) passes through,
    and the thread can be resumed from its last checkpoint."""
    _require_read_only_tests(agent)
    skills = _the_runs_snapshot(agent)
    with thread_lock(agent.run_dir, agent.thread_id), _session(agent) as run:
        if run.graph.get_state(run.config).values:
            raise ValueError(f"thread {agent.thread_id} already has checkpoints: use resume")
        run.offer(skills)
        run.use_feature(agent.feature)
        run.graph.invoke(_initial_state(agent, task_prompt), run.config, durability="sync")
        return run.result()


def _waiting(snapshot: Any) -> dict[str, Any] | None:
    """The approval record of the pause the thread waits at, or None."""
    approval = snapshot.values.get("approval")
    if tuple(snapshot.next) == ("approval",) and approval is not None and approval["decision"] is None:
        return approval
    return None


def resume(agent: Agent, decision: dict[str, Any] | None = None) -> Result:
    """Continues a thread from its last checkpoint, in any later process. A decision,
    {"approval_id": ..., "decision": "approve" | "reject", "note": ...}, answers exactly the pause it names:
    anything else raises StaleDecision before anything runs (recovery-semantics §5). Without a decision, a thread
    that waits pauses again at the same place, with the same id."""
    _require_read_only_tests(agent)
    with thread_lock(agent.run_dir, agent.thread_id), _session(agent) as run:
        snapshot = run.graph.get_state(run.config)
        if not snapshot.values:
            raise ValueError(f"thread {agent.thread_id} has no checkpoint: use start")
        _require_the_threads_model(agent, snapshot.values)
        run.offer(_the_threads_skills(agent, snapshot.values))
        run.use_feature(_the_threads_feature(agent, snapshot.values))
        if decision is not None:
            waiting = _waiting(snapshot)
            named = decision.get("approval_id") if isinstance(decision, dict) else None
            if waiting is None or named != waiting["id"]:
                raise StaleDecision(f"the decision names pause {named!r}, but "
                                    + (f"the thread waits at pause {waiting['id']!r}" if waiting else
                                       "no pause waits") + "; nothing ran")
            if decision.get("decision") not in ("approve", "reject"):
                raise ValueError(f"a decision is approve or reject, not {decision.get('decision')!r}")
        run.graph.invoke(Command(resume=decision) if decision is not None else None, run.config,
                         durability="sync")
        return run.result()


def history(agent: Agent) -> list[Any]:
    """The thread's checkpoints as LangGraph's StateSnapshots, newest first. It only reads, so it takes no lock."""
    with open_checkpointer(agent.run_dir) as saver:
        run = _Run(agent, None, load_policy())
        run.compile(saver)
        return list(run.graph.get_state_history(run.config))


def _writer(graph: Any, snapshot: Any) -> str:
    """The node that wrote a checkpoint: the single entry of the `next` of its parent. A fork (made by update_state,
    source "update") was written as its own target's writer, whose parent's `next` names another node (probed)."""
    while snapshot.metadata.get("source") == "update":
        snapshot = graph.get_state(snapshot.parent_config)
    parent = graph.get_state(snapshot.parent_config) if snapshot.parent_config else None
    if parent is None or len(parent.next) != 1 or parent.next[0] not in NODES:
        raise ValueError("time travel needs a checkpoint written by one of v1's nodes; the thread's first "
                         "checkpoints were written by its input")
    return parent.next[0]


def time_travel(agent: Agent, checkpoint_id: str, values: dict[str, Any] | None = None) -> Result:
    """Replays the thread from a past checkpoint in a new branch, optionally with other pending calls (a fork, as
    update_state makes it). Refused with TimeTravelRefused, and nothing runs, when the worktree differs from what
    that checkpoint expects (recovery-semantics §6)."""
    _require_read_only_tests(agent)
    with thread_lock(agent.run_dir, agent.thread_id):
        if values is not None and (not isinstance(values, dict) or set(values) - {"pending_calls"}):
            raise ValueError("time travel may change only pending_calls, so that no approval, budget or branch can "
                             f"be written into the state through a fork; got {sorted(values)}")
        with _session(agent) as run:
            # With a checkpoint id, the saver hands this config back as the snapshot's, and update_state needs the
            # namespace in it.
            target = run.graph.get_state({"configurable": {"thread_id": run.thread_id, "checkpoint_ns": "",
                                                           "checkpoint_id": checkpoint_id}})
            if not target.values:
                raise ValueError(f"thread {run.thread_id} has no checkpoint {checkpoint_id}")
            _require_the_threads_model(agent, target.values)
            if target.values.get("feature"):
                raise FeatureTimeTravelRefused(f"thread {run.thread_id} builds the feature {target.values['feature']}: "
                                               "time travel is not available in feature mode; nothing ran")
            _the_threads_feature(agent, target.values)
            run.offer(_the_threads_skills(agent, target.values))
            # A pause in a new branch is a new pause (§5). Its record, id included, is made by notify, so a fork of a
            # checkpoint that waits at a pause starts before notify: the new branch gets a new id and notification.
            while tuple(target.next) == ("approval",):
                target = run.graph.get_state(target.parent_config)
            found = differences(agent.ws.root, target.values["file_hashes"], run.ledger.written_paths(run.thread_id))
            if found:
                raise TimeTravelRefused(found)
            fork = run.graph.update_state(target.config, {"branch": "b" + uuid4().hex[:8], **(values or {})},
                                          as_node=_writer(run.graph, target))
            run.graph.invoke(None, {**fork, "recursion_limit": RECURSION_LIMIT}, durability="sync")
            return run.result()
