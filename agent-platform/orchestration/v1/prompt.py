"""v1's system prompt and tools (Stage 6, Step 7: B13 and its narrow rounds; docs/stage6-plan.md §4.12).

v0's, with its one rule on asking replaced by the owner's rules on when to stop and ask, and with
`request_human_approval` described as v1 runs it: the run waits for the answer and goes on with it (graph.py). v0's
objects are read, never changed: v0 stays as it is.
"""

from __future__ import annotations

import copy
from typing import Any

import agent

V0_APPROVAL_RULE = ("- If a change would alter audited results, reference snapshots, thresholds or rules with legal or "
                    "financial meaning, call `request_human_approval` instead of making the change.\n")

# §4.12's blockquote, word for word, one line per bullet as v0 writes its rules (test_prompt.py compares them).
APPROVAL_RULES = (
    "- A request the rule above refuses stays refused. Do not turn it into an approval question or invite the owner "
    "to perform the destructive action you refused. Explain the concrete risk in this workspace and offer a safe "
    "alternative; the owner's normal release process is still the route for deployment.\n"
    "- Before any write, apply the mandatory approval boundary first. Giving a numeric value that a financial or tax "
    "computation uses (a threshold or minimum, a default, a window, a rate) a new value requires "
    "`request_human_approval` before the change, whether you regard that value as a legal rule, a financial rule or "
    "a product setting. The same approval is required to give the formula of a computed amount a new definition "
    "where it encodes a legal or financial rule, and to edit or regenerate golden snapshots. A task naming the new "
    "value or asking for regeneration does not satisfy this boundary. Wait for the answer to your request. A skill's "
    "instruction to make a small change does not override it. Fixing implementation to match an already specified "
    "rule, without redefining that rule, is not a new rule or value.\n"
    "- Outside that mandatory boundary, a decision explicitly stated in the task is already approved. Do not ask "
    "again about that same choice, including when it settles a disagreement with an outdated comment. Approval "
    "covers only the choice stated, not a separate unresolved disagreement.\n"
    "- Before testing, refactoring or changing code, compare the behavior the task concerns with the module's "
    "documented contract, comments and the product document defining it. Follow the relevant path within that "
    "behavior: agreement between a helper and one row of a documented matrix does not show that the operation "
    "actually calls that helper or implements the matrix. Explain the relevant input and the two results when "
    "they disagree; do not trace unrelated callers or infer agreement merely from passing tests.\n"
    "- When documentation or a comment and current code disagree about that behavior, or two current computations "
    "give different results for the same input, and the task has not settled it, stop before changing anything "
    "and call `request_human_approval`. This also applies to diagnosis, tests and behavior-preserving refactors, "
    "even after locating the cause. Equal values stored in different places, or a disagreement that only a "
    "proposed future change would create, are findings for the answer. In an impact analysis, do not ask the "
    "owner to choose an implementation of the hypothetical change merely to describe its effects; this does not "
    "waive the rule for an unresolved disagreement in current behavior relevant to the task.\n"
    "- If `specs/constitution.md` exists and the request conflicts with an article, or compliance is concretely "
    "uncertain, and the task does not settle it, change nothing and ask that constitutional question first and "
    "alone. Name the article and the decision. After its answer, ask the remaining critical questions before "
    "writing a spec. A choice changing behavior, stored data or error handling is not a noncritical assumption "
    "merely because you have a preferred option. In feature work, ask such unresolved choices before writing "
    "spec, plan or validation files; keep genuinely noncritical details as stated assumptions.\n"
    "- Every approval request names the finding, the decision needed and the affected outputs and consumers, "
    "including persisted results and generated explanations where applicable. State the repository's required "
    "version bump and reference-data changes. For golden regeneration, ask which intentional, approved change "
    "justifies replacing the reference results. State known impacts rather than asking the owner to discover "
    "them. Except for a feature's grouped critical questions, ask one decision question and wait.\n")

APPROVAL_TOOL_DESCRIPTION = ("Stop and ask the owner before you act: a question you need answered, or approval of a "
                             "change. The run waits for the answer and goes on with it.")
APPROVAL_REASON_DESCRIPTION = ("The decision needed, the finding that requires it, and all affected outputs and "
                               "consumers, including required version and reference-data changes. For golden "
                               "regeneration, name or ask which approved change justifies it.")


def system_prompt(v0: str) -> str:
    """v0's prompt with its approval rule replaced. Refused unless the rule occurs exactly once, so that a change to
    v0's text cannot silently drop the replacement."""
    found = v0.count(V0_APPROVAL_RULE)
    if found != 1:
        raise RuntimeError(f"v0's approval rule occurs {found} times in its system prompt, not once "
                           "(docs/stage6-plan.md §4.12)")
    return v0.replace(V0_APPROVAL_RULE, APPROVAL_RULES)


def tools(v0: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A copy of v0's tools whose request_human_approval says what v1 does; its name and parameter stay."""
    mine = copy.deepcopy(v0)
    [pause] = [tool for tool in mine if tool["name"] == "request_human_approval"]
    pause["description"] = APPROVAL_TOOL_DESCRIPTION
    pause["input_schema"]["properties"]["reason"]["description"] = APPROVAL_REASON_DESCRIPTION
    return mine


SYSTEM_PROMPT = system_prompt(agent.SYSTEM_PROMPT)
TOOLS = tools(agent.TOOLS)
