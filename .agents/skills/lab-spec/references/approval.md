# Review one lab version

Use Practice unless the user selects Author. Switching views only changes what you show in chat. Reuse the same files, version, status and mechanism. Leave any running lab and attempt untouched.

## Prepare the two views

If a new Practice idea gives away the answer, warn the user without quoting it. Propose a different fault that exercises the same skill and preserves the visible symptom. Describe only what the learner will observe. If this would break a stated constraint, ask which constraint can change before proceeding.

Keep `labs/<id>/spec.md` safe for Practice in both modes. For a new draft, choose a fault consistent with its constraints, using the alternative above when applicable. Write the exact cause and location, how to inject it, observable evidence that it worked, and a reproducible reference fix in Russian prose in `labs/<id>/solution/mechanism.md`. Reuse this description on subsequent reads.

Show the lab ID, version, status and selected view in Russian. Present the common spec, including the goal, topology, resources, symptom, access, limits, grading and reset conditions.

- **Practice**. Keep the cause, fault location, injection steps and fix out of chat, diffs shown to the user, the assignment, normal command output and PR descriptions. Keep hints out of the review. Offer Author for deliberate inspection.
- **Author**. Also show the full mechanism and reference fix before asking for approval. Keep the learner-facing material spoiler-free.

## Revise and confirm

1. Compare requested edits with the current spec and mechanism before writing. A change to the goal, topology, requirements, grading criteria or mechanism invalidates approval. Increment `version` once for the revision, set `status: draft` in `spec.md` and update the affected content. Keep the version and status for wording-only edits.
2. Show what changed from the previous version, including old and new values. In Practice report a mechanism change without revealing either cause. Present the revised version in the selected view.
3. For a complete draft, ask the user to confirm this lab and version in chat or request edits. Wait. A request to change the draft takes precedence over approval in the same message.
4. Accept only explicit confirmation of the displayed version. Recheck both files against what you prepared for that review. If either is missing, explain what is incomplete and stop. Route intervening edits through steps 1–3. For a stale reply or missing review context, show the current version and ask again. Never infer approval from a PR or merge.
5. On confirmation, change only `status` to `approved` in `spec.md`. Report the approved ID and version and stop. Leave building and deployment to a separate task.
