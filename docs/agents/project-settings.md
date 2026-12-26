# Project settings

## Read before implementing

- Workplace: worktree. Create a separate worktree and branch per task off `main`. Never implement on the main checkout's base branch.

## Read by `deliver`

- Delivery route: pr
- Delivery checks: no project commands configured yet. Report the checks actually run.
- Required CI: none
- After a merge: stop task-specific processes. Remove the task worktree only when clean and delete its local branch only when merged. Preserve unrelated work.
- Owner gate: owner. Every delivery waits for the owner. The agent never merges.

## Read at the verify step

- Verification: verify user-visible changes and key scenarios from the task.
- Verifier: an independent agent that did not implement the change.
- Verification report: `.evidence/report.md` and supporting files in `.evidence/` in the task worktree.

## Read by `pr`

- Evidence: text only. Summarize scenarios, results and gaps in the PR. Keep raw evidence local.

## Read when choosing tests

- Testing strategy: `docs/agents/testing.md`
