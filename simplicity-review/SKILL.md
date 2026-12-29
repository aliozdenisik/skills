---
name: simplicity-review
description: Use after implementation to independently review a task diff or PR for overengineering and scope creep, remove proven excess, and verify the cleanup.
---

# Simplicity Review

## Set the scope

Read the request, repository instructions and actual diff against the task or PR base. Include relevant uncommitted and new files. Keep the pre-cleanup diff for comparison. Review only changes introduced by this work and their directly affected callers, dependencies and tests. Preserve unrelated work, including edits in the same file.

## Review independently

Give two read-only subagents the requirements, scope and diff without sharing conclusions. Ask each for a location, evidence of needless complexity and the smallest safe fix per finding. Allow an empty result.

- **Necessity.** Trace additions to a current requirement, contract or failure mode. Look for unrequested features, unrelated edits, speculative options or compatibility paths, repeated validation, fallbacks and exception handlers. What would break if each were removed?
- **Implementation.** Look for premature abstractions, pass-through layers, duplicated, dead or superseded logic, and test scaffolding that obscures behavior. Check whether existing project code, the standard library, the platform or an installed dependency already handles the same cases.

## Decide and simplify

Check findings against real callers and failure paths. Remove a guard only when every path already guarantees the same protection. Preserve trust-boundary validation, security controls, data integrity, recovery, public contracts and required behavior. Missing local callers alone cannot establish that an API is unused.

When edits are authorized, remove only confirmed excess attributable to this task. Prefer the smallest readable change that fits project conventions. Check edge cases before substituting an existing implementation. Keep distinct rules separate even when they look alike. Simplify tests without losing behavioral coverage. Skip edits that only reduce line count or move complexity elsewhere.

If nothing qualifies, leave the tree untouched and say so. For review-only requests, report findings without editing.

## Verify and repeat

Run relevant project checks and exercise affected behavior, including failure paths. Have a fresh read-only subagent compare the original and updated diffs against the requirements and check results. Ask it to identify remaining excess, unrelated cleanup edits, lost safeguards or unintended behavior changes.

Correct confirmed findings, rerun affected checks and repeat independent review until no qualifying findings remain. If blocked, report what remains unresolved and why. Summarize changes and verification, including any checks or independent review that could not run.
