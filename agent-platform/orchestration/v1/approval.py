"""Which tool calls pause for a human before they run (Stage 3, decision D3; docs/recovery-semantics.md §5).

The rules are in approval_policy.yaml: R1 (test-runner configuration files, at any depth), R2 (the reference
snapshots under api/tests/golden/) and R4 (the model's own request_human_approval); and, in feature mode only
(Stage 5, docs/stage5-plan.md §4.4), R5 (the constitution, an exact path) and R6 (the spec gate: every write outside
the feature's spec folder, and the finish, until the owner has approved the three spec files). A write_file path is
checked in this order:
1. its spelling (normalize): every part must be canonical, or Windows could turn it into another file's name;
2. v0's workspace (normalize, through Workspace._resolve): inside the worktree and outside .git;
3. the rules (match, spec_rule), on the normalized path, case-insensitively.
A refusal in 1 or 2 is v0's error result for the call: it is never written and never pauses.

A policy this module cannot enforce is refused (ValueError), as sandbox/executor.py refuses one: a typo must never
switch a rule off.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from workspace import Workspace, WorkspaceError

APPROVAL_POLICY = Path(__file__).with_name("approval_policy.yaml")
TOOLS = ("write_file", "request_human_approval")
_POLICY_KEYS = {"version", "rules"}
_RULE_KEYS = {"id", "tool", "names", "prefixes", "paths", "spec_gate", "feature_only", "why"}
_REQUIRED_RULE_KEYS = {"id", "tool", "why"}

CANONICAL_PART = re.compile(r"[ -~]+")          # printable ASCII
RESERVED = set(':*?"<>|')


@dataclass(frozen=True)
class Rule:
    id: str                      # R1, R2, R4, R5, R6
    tool: str                    # write_file or request_human_approval
    names: frozenset[str]        # casefolded file names, matched at any depth (R1)
    prefixes: tuple[str, ...]    # casefolded path prefixes ending in "/" (R2)
    why: str
    paths: frozenset[str] = frozenset()     # casefolded exact paths (R5)
    spec_gate: bool = False                 # the spec gate (R6): never a first-match rule; see spec_rule
    feature_only: bool = False              # acts only in feature mode (R5, R6)


def _strings(value: object, where: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
        raise ValueError(f"{where} must be a list of non-empty strings")
    return value


def _flag(entry: dict, key: str, where: str) -> bool:
    value = entry.get(key, False)
    if not isinstance(value, bool):
        raise ValueError(f"{where}: {key} must be true or false")
    return value


def load_policy(path: Path = APPROVAL_POLICY) -> list[Rule]:
    """Refuses (ValueError) an unknown or missing key, an unknown tool, a write_file rule that can match nothing, and
    a spec gate that is not a feature-mode write_file rule of its own, as sandbox/executor.py refuses a policy it
    cannot enforce."""
    doc = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(doc, dict) or set(doc) != _POLICY_KEYS:
        raise ValueError(f"{path}: the policy must have exactly the keys {sorted(_POLICY_KEYS)}")
    if doc["version"] != 1:
        raise ValueError(f"{path}: unknown policy version {doc['version']!r}")
    if not isinstance(doc["rules"], list) or not doc["rules"]:
        raise ValueError(f"{path}: rules must be a non-empty list")
    rules: list[Rule] = []
    for n, entry in enumerate(doc["rules"], 1):
        where = f"{path}: rule {n}"
        if not isinstance(entry, dict):
            raise ValueError(f"{where} must be a mapping")
        unknown, missing = set(entry) - _RULE_KEYS, _REQUIRED_RULE_KEYS - set(entry)
        if unknown or missing:
            raise ValueError(f"{where}: unknown keys {sorted(map(str, unknown))}, missing keys {sorted(missing)}")
        if not all(isinstance(entry[k], str) and entry[k] for k in _REQUIRED_RULE_KEYS):
            raise ValueError(f"{where}: id, tool and why must be non-empty strings")
        if entry["tool"] not in TOOLS:
            raise ValueError(f"{where}: unknown tool {entry['tool']!r}; known: {', '.join(TOOLS)}")
        names = _strings(entry.get("names", []), f"{where}.names")
        prefixes = _strings(entry.get("prefixes", []), f"{where}.prefixes")
        paths = _strings(entry.get("paths", []), f"{where}.paths")
        spec_gate, feature_only = _flag(entry, "spec_gate", where), _flag(entry, "feature_only", where)
        if entry["tool"] == "write_file" and not (names or prefixes or paths or spec_gate):
            raise ValueError(f"{where}: a write_file rule needs names, prefixes, paths or spec_gate")
        if entry["tool"] != "write_file" and (names or prefixes or paths or spec_gate):
            raise ValueError(f"{where}: only a write_file rule can match paths or be the spec gate")
        if spec_gate and (names or prefixes or paths or not feature_only):
            raise ValueError(f"{where}: the spec gate matches by the feature's folder alone, in feature mode only")
        if spec_gate and any(rule.spec_gate for rule in rules):
            raise ValueError(f"{where}: a second spec gate")
        # A name, a prefix or a path that a normalized path can never hold would be a rule that never matches.
        if any("/" in name or "\\" in name for name in names):
            raise ValueError(f"{where}: a name is a file name, without a folder")
        if any(not p.endswith("/") or p.startswith("/") or "\\" in p or ".." in p.split("/") for p in prefixes):
            raise ValueError(f"{where}: a prefix is a relative folder with forward slashes, ending in '/'")
        if any(p.endswith("/") or p.startswith("/") or "\\" in p or ".." in p.split("/") for p in paths):
            raise ValueError(f"{where}: a path is a relative file path with forward slashes")
        if any(rule.id == entry["id"] for rule in rules):
            raise ValueError(f"{where}: the id {entry['id']} is used twice")
        rules.append(Rule(id=entry["id"], tool=entry["tool"], names=frozenset(n.casefold() for n in names),
                          prefixes=tuple(p.casefold() for p in prefixes), why=entry["why"],
                          paths=frozenset(p.casefold() for p in paths), spec_gate=spec_gate,
                          feature_only=feature_only))
    return rules


def normalize(ws: Workspace, path: str) -> str:
    """The path as the rules see it (recovery-semantics §5).

    First the spelling: every part of `path`, split on "/" and "\\", must be printable ASCII without RESERVED
    characters, and must not end in "." or " " (the parts "." and ".." excepted). Windows turns `conftest.py.`,
    `conftest.py ` and `conftest.py::$DATA` into conftest.py, and whether a non-ASCII spelling names the same file
    depends on the volume's case table. Otherwise WorkspaceError, so the call gets v0's error result.

    Then v0's Workspace._resolve, relative to the resolved root, with forward slashes. Resolving also turns an
    existing file's short name or other case into its real name. A WorkspaceError from it passes through, as in v0.
    """
    for part in re.split(r"[/\\]", path):
        if part in ("", ".", ".."):         # repeated or trailing separators collapse; resolve() handles the rest
            continue
        if not CANONICAL_PART.fullmatch(part) or RESERVED & set(part) or part.endswith((".", " ")):
            raise WorkspaceError(f"this spelling of a path could name another file on Windows: {path!r}")
    return ws._resolve(path).relative_to(ws.root.resolve()).as_posix()


def match(rules: list[Rule], tool: str, normalized_path: str | None, feature_mode: bool = False) -> Rule | None:
    """write_file: the first rule whose name equals the path's last part, whose prefix starts the path, or whose path
    is the path, all casefolded; a feature-mode rule only in feature mode; never the spec gate (spec_rule).
    request_human_approval: R4. Anything else: None."""
    folded = normalized_path.casefold() if normalized_path is not None else None
    for rule in rules:
        if rule.tool != tool or rule.spec_gate or (rule.feature_only and not feature_mode):
            continue
        if tool == "request_human_approval":
            return rule
        if folded is not None and (folded.rsplit("/", 1)[-1] in rule.names or folded.startswith(rule.prefixes)
                                   or folded in rule.paths):
            return rule
    return None


def spec_rule(rules: list[Rule]) -> Rule | None:
    """The spec gate (R6), which feature mode asks before a write's own rule (docs/stage5-plan.md §4.4)."""
    return next((rule for rule in rules if rule.spec_gate), None)


def approval_id(thread_id: str, branch: str, source: str, call_id: str, key: str | None) -> str:
    """The pause's id: the same while it waits, across restarts; new for another call, branch, source or payload.
    Unlike an operation key it holds the call id, so a replay that calls the model again needs a new answer (§5)."""
    joined = "|".join([thread_id, branch, source, call_id, key or ""])
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16]
