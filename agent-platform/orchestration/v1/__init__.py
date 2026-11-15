"""v1 (Stage 3): v0's agent as a LangGraph graph, with durable checkpoints, a side-effect ledger and human approval.

Its modules import v0's (orchestration/v0/) and the ledger and the state (orchestration/), so both folders go on
sys.path here, as evals/harness.py does for v0. Then `import v1.graph` works from the tests, the harness and the
command line. The design and the guarantees: docs/stage3-plan.md, docs/recovery-semantics.md.
"""

from __future__ import annotations

import sys
from pathlib import Path

_ORCHESTRATION = Path(__file__).resolve().parents[1]
for _path in (_ORCHESTRATION / "v0", _ORCHESTRATION):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))
