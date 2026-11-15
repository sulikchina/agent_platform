"""The spec gate's pieces (Stage 5, docs/stage5-plan.md §4.4): the feature a thread builds, its folder, and the hash
of its three spec files, which R6's pause records, its approval stores and the validator compares
(evals/evaluators/feature_checks.py imports it from here). v1 hashes the three files; it never parses them.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

SPEC_FILES = ("spec.md", "plan.md", "validation.md")
FEATURE_ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


@dataclass(frozen=True)
class Feature:
    """The feature a thread builds in feature mode: its id names its folder, specs/<id>/."""
    id: str

    def __post_init__(self) -> None:
        if not FEATURE_ID.fullmatch(self.id):
            raise ValueError(f"a feature id is lowercase letters, digits and hyphens, not {self.id!r}")

    @property
    def folder(self) -> str:
        return f"specs/{self.id}/"

    def paths(self) -> list[str]:
        return [self.folder + name for name in SPEC_FILES]

    def holds(self, normalized_path: str) -> bool:
        """Whether a normalized path lies in the feature's folder (compared case-insensitively, as the rules are)."""
        return normalized_path.casefold().startswith(self.folder.casefold())


def spec_files_sha256(folder: Path) -> str:
    """The three spec files' hash: their names and contents in a fixed order, CRLF read as LF, a missing file counted
    as missing."""
    digest = hashlib.sha256()
    for name in SPEC_FILES:
        path = Path(folder) / name
        data = path.read_bytes().replace(b"\r\n", b"\n") if path.is_file() else b"\0missing"
        digest.update(name.encode("utf-8") + b"\0" + data + b"\0")
    return digest.hexdigest()
