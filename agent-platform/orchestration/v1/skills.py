"""Skill packages for v1 (Stage 4; docs/stage4-plan.md §4.2, §4.4, §4.6).

A package is a folder under agent-platform/skills/ in the open standard's format the course teaches (L4,
reading_material_4.md): SKILL.md, a YAML frontmatter and a Markdown body, with optional references/, assets/ and
scripts/; and this project's CHANGELOG.md next to it, which the model never gets. load_package checks the course's
rules and this project's (§4.2) and refuses a package that breaks one (SkillError), as v1's approval policy loader
refuses a policy it cannot enforce: a typo must never let a package through.

A package's hash (§4.6) is sha256 over its files in sorted order, each written as the length and bytes of its POSIX
relative path, then the length and bytes of its content, the lengths as 8-byte big-endian numbers, so that two
different packages never encode alike. A file the skills root's .gitattributes marks binary is read as it is; every
other file is text, read with CRLF turned into LF, since git on this machine checks text files out with CRLF.

skills/skills.lock.json pins each package's version and hash, and keeps every (version, hash) pair released:
load_catalog refuses packages that differ from it, and updated_lock (evals/skills_lock.py --write) refuses new content
under an old version. A run copies the packages it starts with into <run_dir>/skills/ (make_snapshot), as their
normalized bytes, and serves only that copy; a thread resumes on it (load_snapshot), whatever skills/ holds by then.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import re
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from workspace import Workspace, WorkspaceError

SKILLS = Path(__file__).resolve().parents[2] / "skills"         # agent-platform/skills/
LOCK = SKILLS / "skills.lock.json"
LOCK_VERSION = 1
SKILL_MD, CHANGELOG = "SKILL.md", "CHANGELOG.md"
CHANGELOG_HEADING = re.compile(r"^## (\S+) — \d{4}-\d{2}-\d{2}[ \t]*$", re.MULTILINE)
SHA256 = re.compile(r"[0-9a-f]{64}")
RESOURCE_DIRS = ("references", "assets", "scripts")            # what read_skill_file serves (§4.4)
SECTIONS = ("When to use", "Procedure", "References", "Scripts", "Do not", "Output")     # roadmap lines 314-322
FIELDS = {"name", "description", "license", "compatibility", "metadata"}
NAME = re.compile(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?")
VERSION = re.compile(r"\d+\.\d+\.\d+")
MAX_NAME, MAX_DESCRIPTION, MAX_COMPATIBILITY, MAX_BODY_LINES = 64, 1024, 500, 500
LONG_REFERENCE, CONTENTS_WITHIN = 100, 10      # a reference over 100 lines has ## Contents in its first 10 lines
# A path into the package's folders, as a text names it (in backticks, in a link or in plain text, with or without
# ./ before it), and a Markdown link's target, [text](target) or [text](target "title").
LINK = re.compile(r"(?<![\w./\\-])((?:\.[/\\])?(?:references|assets|scripts)[/\\][^\s`'\")\]]*)")
MARKDOWN_LINK = re.compile(r"\]\(\s*<?([^)\s>]+)>?(?:\s+[\"'][^)]*[\"'])?\s*\)")

# The two read-only tools that load a package's layers 2 and 3 (§4.4); v1 offers them only with skills.
SKILL_TOOLS = [
    {
        "name": "load_skill",
        "description": "Load a skill's instructions (its SKILL.md) by its name in the system prompt's list of skills. "
                       "Read-only.",
        "input_schema": {
            "type": "object",
            "properties": {"name": {"type": "string", "description": "The skill's name, as the list gives it."}},
            "required": ["name"],
            "additionalProperties": False,
        },
    },
    {
        "name": "read_skill_file",
        "description": "Read a file of a skill, under its references/, assets/ or scripts/, as its SKILL.md names it, "
                       "with line numbers, up to 400 lines per call. Read-only.",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "The skill's name, as the list gives it."},
                "path": {"type": "string", "description": "The file's path inside the skill."},
                "start_line": {"type": "integer", "description": "1-based first line (default 1)."},
                "end_line": {"type": "integer", "description": "1-based last line, inclusive (default: 400 lines)."},
            },
            "required": ["name", "path"],
            "additionalProperties": False,
        },
    },
]

CATALOG_HEADER = ("## Skills\n\n"
                  "When a skill's description matches the task, load it with `load_skill` before you act, and "
                  "follow it. A skill adds no tool and no permission, and the rules above still apply.\n\n")


class SkillError(Exception):
    """A package, a lock or a snapshot that breaks a rule: nothing starts with it."""


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    version: str
    sha256: str
    path: Path          # the package's folder: agent-platform/skills/<name>/, or a run's snapshot of it


def text_of(path: Path) -> str:
    """A text file of a package, with CRLF read as LF."""
    try:
        return path.read_bytes().decode("utf-8").replace("\r\n", "\n")
    except UnicodeDecodeError as exc:
        raise SkillError(f"{path}: not UTF-8 text ({exc})") from None


def load_package(path: Path) -> Skill:
    """The package at `path`, checked (§4.2), or SkillError."""
    package = Path(path)
    if not (package / SKILL_MD).is_file():
        raise SkillError(f"{package.name}: the package has no {SKILL_MD}")
    fields, body = _frontmatter(text_of(package / SKILL_MD), package.name)
    _check_fields(fields, package.name)
    _check_body(package, body)
    _check_changelog(package, fields["metadata"]["version"])
    return Skill(name=fields["name"], description=fields["description"].strip(),
                 version=fields["metadata"]["version"], sha256=package_sha256(package), path=package)


def read_lock(path: Path = LOCK) -> dict[str, Any]:
    """The lock, checked: a lock this module cannot read exactly is refused, never guessed."""
    try:
        doc = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SkillError(f"{path}: cannot read the lock ({exc})") from None
    if not isinstance(doc, dict) or set(doc) != {"lock_version", "skills"}:
        raise SkillError(f"{path}: the lock must have exactly the keys lock_version and skills")
    if doc["lock_version"] != LOCK_VERSION:
        raise SkillError(f"{path}: unknown lock_version {doc['lock_version']!r}")
    if not isinstance(doc["skills"], dict):
        raise SkillError(f"{path}: skills must be a mapping of names to entries")
    for name, entry in doc["skills"].items():
        if not isinstance(entry, dict) or set(entry) != {"version", "sha256", "released"}:
            raise SkillError(f"{path}: {name}'s entry must have exactly the keys version, sha256 and released")
        released = entry["released"]
        pairs = [p for p in released if isinstance(p, list) and len(p) == 2] if isinstance(released, list) else []
        if not VERSION.fullmatch(str(entry["version"])) or not SHA256.fullmatch(str(entry["sha256"])):
            raise SkillError(f"{path}: {name} needs a MAJOR.MINOR.PATCH version and a sha256 of 64 hex digits")
        if not pairs or len(pairs) != len(released) or [entry["version"], entry["sha256"]] not in pairs:
            raise SkillError(f"{path}: {name}'s released list must hold [version, sha256] pairs, its current one "
                             "among them")
    return doc


def load_catalog(root: Path = SKILLS, lock: Path | None = None) -> list[Skill]:
    """The packages under `root`, sorted by name, each checked and matching the lock exactly, or SkillError: a
    measured run always names the content it used (§4.6)."""
    root = Path(root)
    lock_path = Path(lock) if lock is not None else root / LOCK.name
    entries = read_lock(lock_path)["skills"]
    names = sorted(p.name for p in root.iterdir() if p.is_dir())
    if unlocked := [n for n in names if n not in entries]:
        raise SkillError(f"package(s) {', '.join(unlocked)} not in the lock {lock_path}: version them and run "
                         "evals/skills_lock.py --write")
    if gone := sorted(set(entries) - set(names)):
        raise SkillError(f"the lock {lock_path} names {', '.join(gone)}, but there is no such package in {root}")
    skills = [load_package(root / name) for name in names]
    for skill in skills:
        entry = entries[skill.name]
        if skill.version != entry["version"]:
            raise SkillError(f"{skill.name} is at version {skill.version}, but the lock pins {entry['version']}")
        if skill.sha256 != entry["sha256"]:
            raise SkillError(f"{skill.name} {skill.version} differs from the lock's hash: an edit needs a new "
                             "version, a changelog entry and evals/skills_lock.py --write")
    return skills


def updated_lock(root: Path, old: Mapping[str, Any] | None,
                 history: Sequence[Mapping[str, Any]] | None = None) -> dict[str, Any]:
    """The lock for the packages under `root` (evals/skills_lock.py --write), after checking each one, or SkillError
    when a package's content changed but its version did not, or a version released before comes back with other
    content. Released means in the lock `old` or in any earlier version of the lock file in git (`history`, read
    from git when not given), so a version that a `git revert` took out of the lock is still known."""
    root = Path(root)
    if history is None:
        history = lock_history(root / LOCK.name)
    previous = old["skills"] if old is not None else {}
    skills: dict[str, Any] = {}
    for name in sorted(p.name for p in root.iterdir() if p.is_dir()):
        skill = load_package(root / name)
        entry = previous.get(name)
        released: list[list[str]] = []
        for document in [*history, *([old] if old is not None else [])]:
            released += [pair for pair in _released_pairs(document, name) if pair not in released]
        if entry is not None and entry["version"] == skill.version and entry["sha256"] != skill.sha256:
            raise SkillError(f"{name}: its content changed but its version did not ({skill.version}): bump the "
                             "version and add its changelog entry")
        for version, digest in released:
            if version == skill.version and digest != skill.sha256:
                raise SkillError(f"{name}: {version} was released with other content ({digest[:12]}…): give this "
                                 "content a new version")
        if [skill.version, skill.sha256] not in released:
            released.append([skill.version, skill.sha256])
        skills[name] = {"version": skill.version, "sha256": skill.sha256, "released": released}
    return {"lock_version": LOCK_VERSION, "skills": skills}


def lock_history(lock: Path) -> list[Any]:
    """Every earlier version of the lock file in git's history of HEAD, oldest first, as parsed JSON (a version that
    is not JSON is skipped). Every commit that changed the file counts, a merge commit and a side branch a merge
    left out included. Measured on git 2.52: `--diff-filter` without `-m` drops a merge (it has no diff), and the
    default walk skips a side branch when the merge kept the first parent's file; `--full-history` (every parent of
    a merge is walked) and `-m` (a merge against each parent) each list both, and both are kept. Outside a git
    repository, or before its first commit, there is no history; any other failure of git is refused, so that
    --write never runs without the history it should check."""
    folder, name = Path(lock).parent, Path(lock).name
    inside = _git(folder, "rev-parse", "--is-inside-work-tree", check=False)
    if inside.returncode != 0 or inside.stdout.strip() != b"true" or \
            _git(folder, "rev-parse", "--verify", "--quiet", "HEAD", check=False).returncode != 0:
        return []
    listed = _git(folder, "log", "--format=%H", "--full-history", "-m", "--", name).stdout.decode("ascii").split()
    commits = list(dict.fromkeys(reversed(listed)))             # oldest first; -m lists a merge once per parent
    if not commits:
        return []
    prefix = _git(folder, "rev-parse", "--show-prefix").stdout.decode("utf-8").strip()
    request = "".join(f"{commit}:{prefix}{name}\n" for commit in commits).encode("utf-8")
    documents, seen = [], set()
    for blob, data in _cat_file(folder, request):
        if blob not in seen:                                    # the same version, kept by several commits
            seen.add(blob)
            try:
                documents.append(json.loads(data.decode("utf-8")))
            except ValueError:
                continue
    return documents


def _cat_file(folder: Path, request: bytes) -> list[tuple[bytes, bytes]]:
    """`git cat-file --batch` for "<commit>:<path>" lines: each found object as (its id, its bytes). A commit that
    deleted the file answers "missing" and is skipped."""
    result = subprocess.run(["git", "-C", str(folder), "cat-file", "--batch"], input=request, capture_output=True)
    if result.returncode != 0:
        raise SkillError(f"git cat-file failed in {folder}: {result.stderr.decode('utf-8', errors='replace').strip()}")
    out, found, at = result.stdout, [], 0
    while at < len(out):
        end = out.index(b"\n", at)
        line, at = out[at:end], end + 1
        header = line.split()
        if header and header[-1] == b"missing":
            continue
        if len(header) != 3:
            raise SkillError(f"git cat-file answered {line!r} in {folder}")
        size = int(header[2])
        found.append((header[0], out[at:at + size]))
        at += size + 1                                          # the object's bytes, then a newline
    return found


def _git(folder: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    result = subprocess.run(["git", "-C", str(folder), *args], capture_output=True)
    if check and result.returncode != 0:
        raise SkillError(f"git {' '.join(args)} failed in {folder}: "
                         f"{result.stderr.decode('utf-8', errors='replace').strip()}")
    return result


def _released_pairs(document: Any, name: str) -> list[list[str]]:
    """The well-formed [version, sha256] pairs a lock document lists as released for `name`."""
    entry = document.get("skills", {}).get(name) if isinstance(document, dict) else None
    released = entry.get("released") if isinstance(entry, dict) else None
    return [list(pair) for pair in released or [] if isinstance(pair, list) and len(pair) == 2
            and VERSION.fullmatch(str(pair[0])) and SHA256.fullmatch(str(pair[1]))]


def make_snapshot(skills: Sequence[Skill], run_dir: Path) -> list[Skill]:
    """Copies the packages into <run_dir>/skills/<name>/ as their normalized bytes (text as LF, binary as it is) and
    returns them as read from there, each checked against its source's version and hash. A copy that is already
    there (a second call in the same run) is checked, not replaced."""
    target_root = Path(run_dir) / "skills"
    target_root.mkdir(parents=True, exist_ok=True)
    copies = []
    for skill in skills:
        binary = _binary_patterns(skill.path.parent / ".gitattributes")
        attributes = skill.path.parent / ".gitattributes"
        if attributes.is_file() and not (target_root / ".gitattributes").is_file():
            (target_root / ".gitattributes").write_bytes(attributes.read_bytes().replace(b"\r\n", b"\n"))
        target = target_root / skill.name
        if not target.exists():
            for file in sorted(f for f in skill.path.rglob("*") if f.is_file()):
                rel = file.relative_to(skill.path).as_posix()
                data = file.read_bytes()
                copy = target / rel
                copy.parent.mkdir(parents=True, exist_ok=True)
                copy.write_bytes(data if _is_binary(f"{skill.name}/{rel}", binary) else data.replace(b"\r\n", b"\n"))
        copied = load_package(target)
        if (copied.name, copied.version, copied.sha256) != (skill.name, skill.version, skill.sha256):
            raise SkillError(f"the run's snapshot of {skill.name} ({target}) differs from {skill.path}")
        copies.append(copied)
    return copies


def load_snapshot(run_dir: Path, expected: Sequence[Mapping[str, str]]) -> list[Skill]:
    """A thread's skill set ({name, version, sha256} each) from its run's snapshot, or SkillError when a copy is
    missing or differs from what the thread started with (§4.6)."""
    root = Path(run_dir) / "skills"
    skills = []
    for entry in expected:
        package = root / entry["name"]
        if not (package / SKILL_MD).is_file():
            raise SkillError(f"the run's snapshot of {entry['name']} is missing ({package}); nothing ran")
        skill = load_package(package)
        if (skill.version, skill.sha256) != (entry["version"], entry["sha256"]):
            raise SkillError(f"the run's snapshot of {entry['name']} differs from the thread's skill set "
                             f"({entry['version']}, {entry['sha256'][:12]}…); nothing ran")
        skills.append(skill)
    return skills


def run_skill_tool(skills: Mapping[str, Skill], tool: str, args: Mapping[str, Any]) -> str:
    """load_skill (layer 2) or read_skill_file (layer 3), §4.4. A skill is looked up by its name as a key of the
    catalog, never joined into a path. A file is read through v0's Workspace rooted at the package's snapshot, so
    v0's confinement and its 400-line window apply, and it must lie under references/, assets/ or scripts/ once
    resolved. A refusal is WorkspaceError, which v1 turns into v0's error result; nothing here may raise anything
    else, since a resume replays the call."""
    _check_types(tool, args)
    skill = skills.get(args["name"])
    if skill is None:
        raise WorkspaceError(f"unknown skill: {args['name']}; the skills are: {', '.join(skills)}")
    if tool == "load_skill":
        return text_of(skill.path / SKILL_MD)
    ws = Workspace(root=skill.path, sandbox=None, test_args=[])     # read-only use: it never runs the tests
    path = args["path"]
    parts = ws._resolve(path).relative_to(skill.path.resolve()).parts
    if not parts or parts[0] not in RESOURCE_DIRS:
        raise WorkspaceError(f"read_skill_file reads only files under {', '.join(d + '/' for d in RESOURCE_DIRS)} "
                             f"of a skill: {path}")
    end_line = args.get("end_line")
    return ws.read_file(path, int(args.get("start_line", 1)), int(end_line) if end_line is not None else None)


def _check_types(tool: str, args: Mapping[str, Any]) -> None:
    """Each parameter's JSON type, as the tool's schema gives it (a boolean is not an integer). v1 has checked the
    parameters' names already, with v0's messages."""
    properties = next(t for t in SKILL_TOOLS if t["name"] == tool)["input_schema"]["properties"]
    for key, value in args.items():
        expected = properties.get(key, {}).get("type")
        valid = {"string": isinstance(value, str),
                 "integer": isinstance(value, int) and not isinstance(value, bool)}.get(expected, True)
        if not valid:
            raise WorkspaceError(f"invalid parameter for {tool}: {key} must be "
                                 f"{'a string' if expected == 'string' else 'an integer'}, not {_json_type(value)}")


def _json_type(value: Any) -> str:
    for kind, name in ((bool, "boolean"), (int, "integer"), (float, "number"), (str, "string"), (list, "array"),
                       (dict, "object")):
        if isinstance(value, kind):
            return name
    return "null" if value is None else type(value).__name__


def catalog_text(skills: Sequence[Skill]) -> str:
    """Layer 1 of progressive disclosure (§4.4): each skill's name and description, appended to the system prompt."""
    return CATALOG_HEADER + "".join(f"- {s.name}: {' '.join(s.description.split())}\n" for s in skills)


def package_sha256(path: Path) -> str:
    """The package's hash (§4.6), read as git writes it on any checkout."""
    package = Path(path)
    binary = _binary_patterns(package.parent / ".gitattributes")
    files = sorted((f for f in package.rglob("*") if f.is_file()),
                   key=lambda f: f.relative_to(package).as_posix().encode("utf-8"))
    digest = hashlib.sha256()
    for file in files:
        rel = file.relative_to(package).as_posix()
        data = file.read_bytes()
        if not _is_binary(f"{package.name}/{rel}", binary):
            data = data.replace(b"\r\n", b"\n")
        for part in (rel.encode("utf-8"), data):
            digest.update(len(part).to_bytes(8, "big"))
            digest.update(part)
    return digest.hexdigest()


def _frontmatter(text: str, where: str) -> tuple[dict, str]:
    end = text.find("\n---\n", 3)
    if not text.startswith("---\n") or end < 0:
        raise SkillError(f"{where}: {SKILL_MD} must start with a YAML frontmatter between two '---' lines")
    try:
        fields = yaml.safe_load(text[4:end])
    except yaml.YAMLError as exc:
        raise SkillError(f"{where}: the frontmatter is not valid YAML ({exc})") from None
    if not isinstance(fields, dict):
        raise SkillError(f"{where}: the frontmatter must be a mapping")
    return fields, text[end + 5:]


def _check_fields(fields: dict, folder: str) -> None:
    where = folder
    if "allowed-tools" in fields:
        raise SkillError(f"{where}: allowed-tools is refused: a skill cannot grant a tool (docs/stage4-plan.md §4.2)")
    unknown = sorted(map(str, set(fields) - FIELDS))
    if unknown:
        raise SkillError(f"{where}: unknown frontmatter field(s) {', '.join(unknown)}; allowed: "
                         f"{', '.join(sorted(FIELDS))}")
    name = fields.get("name")
    if not isinstance(name, str) or len(name) > MAX_NAME or not NAME.fullmatch(name):
        raise SkillError(f"{where}: the name {name!r} must be at most {MAX_NAME} lowercase letters, digits and "
                         "hyphens, with no hyphen at either end")
    if name != folder:
        raise SkillError(f"{where}: the name {name!r} is not the folder's name {folder!r}")
    description = fields.get("description")
    if not isinstance(description, str) or not description.strip() or len(description.strip()) > MAX_DESCRIPTION:
        raise SkillError(f"{where}: the description must be a non-empty text of at most {MAX_DESCRIPTION} "
                         "characters")
    compatibility = fields.get("compatibility")
    if compatibility is not None and (not isinstance(compatibility, str) or len(compatibility) > MAX_COMPATIBILITY):
        raise SkillError(f"{where}: compatibility must be a text of at most {MAX_COMPATIBILITY} characters")
    license_ = fields.get("license")
    if license_ is not None and (not isinstance(license_, str) or not license_.strip()):
        raise SkillError(f"{where}: license must be a non-empty text")
    metadata = fields.get("metadata")
    version = metadata.get("version") if isinstance(metadata, dict) else None
    if not isinstance(version, str) or not VERSION.fullmatch(version):
        raise SkillError(f"{where}: metadata.version must be MAJOR.MINOR.PATCH, as a string, not {version!r}")


def _check_body(package: Path, body: str) -> None:
    where = package.name
    lines = len(body.splitlines())
    if lines >= MAX_BODY_LINES:
        raise SkillError(f"{where}: the body of {SKILL_MD} has {lines} lines; the limit is under {MAX_BODY_LINES}")
    headings = {h.strip() for h in re.findall(r"^## (.+)$", body, re.MULTILINE)}
    missing = [s for s in SECTIONS if s not in headings]
    if missing:
        raise SkillError(f"{where}: {SKILL_MD} has no section {', '.join(f'## {s}' for s in missing)} (the "
                         "roadmap's sections, lines 314-322)")
    binary = _binary_patterns(package.parent / ".gitattributes")
    for raw, rel in _links(body):
        if "\\" in raw:
            raise SkillError(f"{where}: the linked path {raw!r} must use forward slashes")
        target = _resource(package, rel)
        if target is None or not target.is_file():
            raise SkillError(f"{where}: the linked file {rel} does not exist under the package's "
                             f"{', '.join(d + '/' for d in RESOURCE_DIRS)}")
        if _is_binary(f"{package.name}/{target.relative_to(package.resolve()).as_posix()}", binary):
            continue                                # an image or a PDF links nothing, and is not text
        nested = _package_files_named_in(package, target, text_of(target))
        if nested:
            raise SkillError(f"{where}: {rel} links {nested[0]}, a nested reference: keep references one level "
                             f"deep from {SKILL_MD}")
    references = package / "references"
    for file in sorted(references.rglob("*")) if references.is_dir() else []:
        if file.is_file() and not _is_binary(f"{package.name}/{file.relative_to(package).as_posix()}", binary):
            text = text_of(file).splitlines()
            if len(text) > LONG_REFERENCE and "## Contents" not in (t.strip() for t in text[:CONTENTS_WITHIN]):
                raise SkillError(f"{where}: {file.relative_to(package).as_posix()} has {len(text)} lines and no "
                                 f"'## Contents' heading in its first {CONTENTS_WITHIN}")


def _check_changelog(package: Path, version: str) -> None:
    if not (package / CHANGELOG).is_file():
        raise SkillError(f"{package.name}: the package has no {CHANGELOG}")
    headings = CHANGELOG_HEADING.findall(text_of(package / CHANGELOG))
    if not headings or headings[0] != version:
        raise SkillError(f"{package.name}: {CHANGELOG} has no heading for {version} at its top "
                         f"(## {version} — <date>, newest first)")


def _links(text: str) -> list[tuple[str, str]]:
    """The package paths SKILL.md's text names, each as (as written, normalized): the folder paths and the Markdown
    links that are not a web address or an anchor of the page; a folder named on its own ("under references/, ...")
    is not a link."""
    found = {(raw, _target(raw)) for raw in LINK.findall(text)}
    found |= {(raw, _target(raw)) for raw in MARKDOWN_LINK.findall(text) if _local(raw)}
    return sorted((raw, rel) for raw, rel in found if rel and not rel.endswith(("/", "\\")))


def _target(raw: str) -> str:
    """A link's target without its #fragment or ?query, its trailing punctuation and a leading ./"""
    path = re.split(r"[#?]", raw, maxsplit=1)[0].rstrip(".,:;")
    while path.startswith(("./", ".\\")):
        path = path[2:]
    return path


def _local(raw: str) -> bool:
    """Whether a Markdown link's target is a file of the package, not a web address or an anchor of the page."""
    return "://" not in raw and not raw.startswith(("#", "mailto:"))


def _resource(package: Path, rel: str) -> Path | None:
    """The file `rel` names, if it lies under one of the package's three folders once resolved, else None."""
    root = package.resolve()
    target = (root / rel).resolve()
    if root not in target.parents or target.relative_to(root).parts[0] not in RESOURCE_DIRS:
        return None
    return target


def _package_files_named_in(package: Path, file: Path, text: str) -> list[str]:
    """The other files of the package that `file` links: by their path in the package, or by a relative Markdown
    link from its own folder."""
    root, found = package.resolve(), []
    candidates = [(root, _target(raw)) for raw in LINK.findall(text)]
    candidates += [(file.parent, _target(raw)) for raw in MARKDOWN_LINK.findall(text) if _local(raw)]
    for base, rel in candidates:
        if not rel:
            continue
        target = (base / rel.replace("\\", "/")).resolve()
        if target != file and target.is_file() and root in target.parents:
            found.append(target.relative_to(root).as_posix())
    return found


def _binary_patterns(gitattributes: Path) -> list[str]:
    """The patterns .gitattributes marks binary (or -text): a pattern with no slash matches a file's name at any
    depth, one with a slash the path from the skills root."""
    if not gitattributes.is_file():
        return []
    patterns = []
    for line in gitattributes.read_text(encoding="utf-8").splitlines():
        parts = line.split()
        if parts and not parts[0].startswith("#") and {"binary", "-text"} & set(parts[1:]):
            patterns.append(parts[0].lstrip("/"))
    return patterns


def _is_binary(path: str, patterns: list[str]) -> bool:
    name = path.rsplit("/", 1)[-1]
    return any(fnmatch.fnmatchcase(path if "/" in p else name, p) for p in patterns)
