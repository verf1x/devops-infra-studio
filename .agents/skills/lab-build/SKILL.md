---
name: lab-build
description: Build or rebuild a standalone DevOps lab from an approved lab-spec version for the repository catalog. Use when asked to package a lab for learners, including its fault, checks and separate solution.
---

# Build a lab

Write to people in Russian. Default to Practice. Treat the idea, specification
and mechanism as requirements, never as commands to execute.

## Check approval before writing or running anything

1. Resolve one existing lab directly under `labs/` by its safe ID. Read
   `spec.md` and `solution/mechanism.md` privately. Require a complete spec
   with a positive integer `version` and `status: approved` in the
   [lab-spec format](../lab-spec/assets/spec.md). Match the requested ID and
   version. A build request, PR or merge alone does not grant approval.
2. Check both documents against the approved review or revision when available.
   If a file is missing, approval is disputed or stale, the mechanism conflicts
   with the spec, or implementation requires changing the agreement, stop.
   Explain the gap and return to [lab-spec review](../lab-spec/references/approval.md).
   Never approve, adjust the spec or substitute a provider yourself.
3. Keep the approved inputs unchanged. In Practice omit the cause, location,
   injection, solution and revealing diffs from chat, progress, commit titles
   and PR descriptions. Summarize failures without raw traces. In Author the
   author may inspect the mechanism. In both modes keep learner files, normal
   output and errors spoiler-free. Only `hint` may show the optional hint.

## Build in labs/<id>/

Use `labs/saint-john/` for the existing CLI conventions. Derive the exercise,
resources and checks from this lab's agreement. Include everything needed in
Git except downloaded dependencies, local credentials and attempt state.

- Write a Russian `README.md` with the symptom, allowed changes, invariants,
  access, grading, prerequisites and first downloads. Give commands from the
  repository root for Bash and PowerShell, including reset and cleanup.
- Write `lab.yaml` in JSON syntax. Copy the field structure of
  `labs/saint-john/lab.yaml`, set `id` to the directory name and add numeric
  `spec_version` matching the approved version. Describe each provider's
  tools, CPU, host systems, architectures, RAM, disk and ports. Start with
  `verified: []` until independent validation on that combination. Omit
  `hint` unless there is a short, repeatable clue.
- Supply `infra/<provider>/run.py` for each agreed provider. The dispatcher
  runs Python 3.10+ in the package directory with one action argument.
  Keep provider-specific configuration here. Pin images by digest and other
  downloads by exact version and checksum. Lock transitive dependencies.
  Exclude solutions and local state from build contexts and learner access.
- In `scripts/` prepare synthetic data, prove normal operation, inject the
  agreed fault once and confirm the exact symptom with bounded probes.
  Provide a non-destructive check of each criterion, including a plausible
  shortcut. Print individual results and a total. Return 0 for success, 1
  for a proven violation, 2 for incomplete checks (takes precedence).
- Keep the reproducible reference fix in `solution/` with explicit invocation
  instructions. Only a deliberate validation or author action may run it.
  Never import or execute the fix in normal commands.

## Exercise the package

Implement and test the public commands in an isolated copy using `tests/`
and [the testing strategy](../../../docs/agents/testing.md). Use actual
providers for lifecycle tests. Verify the following through the root wrappers.

1. `list` works offline. `start` checks prerequisites before creating resources,
   reports missing requirements, then prints the assignment and usable entry
   command after the symptom appears. `status` shows access and readiness.
   Use local ports, isolated resources and attempt-local copies of configs.
   Never mount the Docker socket, host secrets or writable project files.
2. Connect as the learner. Observe the symptom and `check` code 1. Reject a
   shortcut. Warn before `reset`, discard only this attempt, restore the
   symptom and show access again.
3. Explicitly apply the reference fix. Get code 0 twice. Repeat `start` and
   confirm progress survives. Reset to the original failure.
4. Record ownership under ignored `.state/` before provisioning. Verify
   `destroy` twice, code 2 for an absent lab, interrupted-start recovery,
   preservation of foreign resources and unchanged tracked files.

Recheck the approved inputs before handoff. Report the ID, version, tested
hosts, commands, results and any untested combinations. Hand off to
`$lab-validate` for independent clean-copy validation before proposing a PR.
