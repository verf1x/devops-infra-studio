---
name: lab-validate
description: Independently validate a built DevOps lab before publication. Run its lifecycle from a clean copy and report observed results for each target environment.
---

# Validate one lab

Run in a fresh session independent of the builder. If you built this candidate
in this session, hand off the lab ID, candidate revision and target matrix to
a separate session and stop. Report in Russian. Default
to Practice and keep the cause, hints and solution out of the report unless
the author selected Author.

Read the candidate's `labs/<id>/spec.md`, README and `lab.yaml`. For packages
from [lab-build](../lab-build/SKILL.md), check the ID and integer `spec_version`
against the approved spec and requested revision before running anything.
Return mismatches to the builder. For legacy packages without version metadata
(e.g. Saint John), identify the input by commit and report that limitation.

Compare target combinations with the catalog, including `verified` entries.
Identify each run by revision, variant, host OS and version, architecture,
shell, tool versions and image identifier. Record the actual runtime host
(e.g. Linux under WSL). Never infer another platform from one run.

Report each unavailable target as **Не проверено**. Name the missing
prerequisite and skipped steps. Do not silently substitute providers or count
script inspection, prior claims or simulations as live results. Leave the
candidate and catalog unchanged.

## Run on each available target

Use a fresh disposable copy of the exact candidate without local state.
Record the initial tracked files and inventory of unrelated resources.
Use the documented learner commands through `lab.sh` or `lab.ps1` from the
repository root without relying on Codex. Run the package tests in isolation.
Credit a test for a step only if it demonstrates that behavior on this target.
Complete any gaps directly.

1. Run `list`. Match the entry to the spec. Run `start <id>` with the selected
   provider. Capture live evidence of healthy operation and seed data **before**
   fault injection from the package's preparation checks or a separate baseline
   run. A running container or VM alone proves neither.
2. Connect exactly as printed. Verify learner identity, access and the specific
   symptom within the spec's observation window. Run `check <id>`. Expect exit
   1 for the intended criterion. Confirm ordinary output hides spoilers.
3. Try a plausible shortcut from the spec or tests as the learner. Observe its apparent effect.
   Require exit 1 and the violated criterion. A tool failure cannot demonstrate
   rejection.
4. Run `reset <id>`. Apply the packaged reference solution as the learner.
   Run `check` twice consecutively with no intervening changes. Require every
   criterion to pass and both exits to be 0. Repeat `start` and confirm the same
   attempt still passes.
5. Reset again. Confirm the original data, symptom and failing criterion
   (exit 1). Run `destroy <id>` twice successfully. Expect `check` to return 2
   for the absent attempt.
6. Interrupt a fresh deployment after resource creation and before readiness.
   Confirm the partial state, clean it with `destroy`, then retry `start` and
   reproduce the symptom and expected failure. A preflight refusal does not
   exercise recovery.

Even on failure, clean up only this disposable attempt. Stop if ownership is
unclear and report leftovers. Compare the final inventory and tracked files
with the originals. Check that unrelated resources and base images survived
and only documented caches remain.

## Return a verdict

For each combination, give the steps, expected and actual observations,
criterion results and exit codes. Keep partial results visible if a check
cannot finish (exit 2). Report skipped steps explicitly.

- **Проверено** requires a complete successful cycle on this exact combination.
  List only these combinations as eligible for `providers.<variant>.verified`.
- **На доработку** for any package defect, including a false pass, missing
  evidence of normal operation or unsafe cleanup. Return the package to
  the builder with the first failing step, reproduction steps, expected and
  observed behavior. Do not repair it during validation. Require a fresh run
  of the corrected candidate.
- **Не проверено** for missing environment access or an incomplete run without
  a confirmed defect. Explain what would allow the run to resume.

Do not recommend publication with a known defect, without a completed cycle
or with unsupported verification claims. Name the remaining untested versions
and architectures even when another combination passed.
