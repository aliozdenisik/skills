---
name: simplicity-review
description: Use after implementation to independently review a task diff or PR for overengineering and scope creep, remove proven excess, and verify the cleanup.
---

# Simplicity Review

**Writing code is good. Solving the same problem by deleting code is better.**

## Set the scope

Read the request, repository instructions and actual diff against the task or PR base. Include relevant uncommitted and new files. Keep the pre-cleanup diff for comparison. Review only changes introduced by this work and their directly affected callers, dependencies and tests. Preserve unrelated work, including edits in the same file. Give every reviewer the user's confirmed settings and risk decisions.

## Review independently

Give two read-only subagents the requirements, scope and diff without sharing conclusions. Ask each for a location, evidence of needless complexity and the smallest safe fix per finding. Allow an empty result.

- **Necessity.** Trace additions to a current requirement, contract or credible risk. Look for unrequested features, unrelated edits, speculative options or compatibility paths, repeated validation, fallbacks and exception handlers. What would break if each were removed?
- **Implementation.** Look for premature abstractions, pass-through layers, duplicated, dead or superseded logic, and test scaffolding that obscures behavior. Check whether existing project code, the standard library, the platform or an installed dependency already handles the same cases.

## Decide and simplify

Check findings against real callers and failure paths. Missing local callers alone cannot establish that an API is unused.

- **Who enforces the policy?** If account settings, the platform or an upstream service already enforce it on the affected paths, remove duplicate local guards and routing rules unless independent enforcement is required. A hypothetical settings change alone doesn't justify a second guard.
- **Is recovery worth its cost?** Weigh likelihood and impact against maintenance cost. Delete unreachable branches. For rare, tolerable failures, let the error surface normally and remove disproportionate recovery logic. Rarity alone never justifies weakening security, privacy, trust-boundary validation or data integrity.

When edits are authorized, remove only confirmed excess attributable to this task. Preserve public contracts and required behavior, including recovery guarantees. Prefer the smallest readable change that fits project conventions. Check edge cases before substituting an existing implementation. Keep distinct rules separate even when they look alike. Simplify tests without losing behavioral coverage. Skip edits that only reduce line count or move complexity elsewhere.

If nothing qualifies, leave the tree untouched and say so. For review-only requests, report findings without editing.

## Verify and repeat

Run relevant project checks and exercise affected behavior, including failure paths. Have a fresh read-only subagent compare the original and updated diffs against the requirements and check results. Ask it to identify remaining excess, unrelated cleanup edits, lost safeguards or unintended behavior changes.

Correct confirmed findings, rerun affected checks and repeat independent review until no qualifying findings remain. If blocked, report what remains unresolved and why. Summarize changes and verification, including any checks or independent review that could not run.
