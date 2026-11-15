"""Optional doors from agent-platform to tools outside it (outside the roadmap: proposals, docs/local-accounts-terminal.md
and docs/local-tasks.md).

None of them is part of the released agent: they are outside its fingerprint (evals/fingerprint.py), and the agent
never calls them. The read-only door (local_accounts.py) uses neither the agent's sandbox nor its approval gate; the
task flow (local_tasks.py) runs the agent's own loop, approval gate and sandbox with the package's model-only turns, and
only when its own commands are run.
"""
