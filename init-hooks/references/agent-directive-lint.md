# Linters as Direction for Agents

Generic tooling (ruff, pyright, ESLint recommended presets) catches *bugs*. This file is
about the other half: encoding **this project's conventions** as rules, so the agent gets
a machine-checkable answer instead of a vibe.

Source of the framing: Factory, *Using Linters to Direct Agents*
(https://factory.ai/news/using-linters-to-direct-agents) — "Agents write the code; linters
write the law."

## Contents

1. [Why this matters more with agents than with humans](#1-why-this-matters-more-with-agents-than-with-humans)
2. [The seven rule categories](#2-the-seven-rule-categories)
3. [Writing a rule the agent can act on](#3-writing-a-rule-the-agent-can-act-on)
4. [Where to implement a rule: the escalation ladder](#4-where-to-implement-a-rule-the-escalation-ladder)
5. [Ready-made rules per ecosystem](#5-ready-made-rules-per-ecosystem)
6. [The rule lifecycle: drift → rule → mass fix → guard](#6-the-rule-lifecycle-drift--rule--mass-fix--guard)
7. [Waivers and severity](#7-waivers-and-severity)
8. [Anti-patterns](#8-anti-patterns)

---

## 1. Why this matters more with agents than with humans

A human learns a convention once, from a review comment, and carries it forward. An agent
starts most sessions without that memory and rediscovers the codebase through grep and
glob. Two consequences:

- **Convention prose is not enforcement.** A line in CLAUDE.md/AGENTS.md is read
  probabilistically and forgotten under context pressure. A rule that exits non-zero is
  read every time.
- **The bottleneck is human feedback.** Agents scaffold faster than anyone can review.
  Every convention you convert into a rule is review you never have to do again — and the
  agent fixes its own violation before you ever see it.

So the target state is: **"lint green" is the definition of done.** The prose file explains
*why* a convention exists; the rule enforces *that* it holds. Both, not either.

A second, less obvious payoff: many of these rules exist to make the codebase *legible to
grep and glob* — that is, to make the agent's own search tools reliable. A predictable
codebase is one an agent can refactor safely at scale.

---

## 2. The seven rule categories

Use this as a checklist when interviewing the user about their conventions. Most projects
have unwritten rules in 3–4 of these.

| # | Category | What it buys the agent | Typical rules |
|---|---|---|---|
| 1 | **Grep-ability** | `rg "def normalize_text"` finds the definition and every call | No `import *`, no default exports, explicit `__all__`, one canonical error taxonomy, named DTOs instead of ad-hoc dicts |
| 2 | **Glob-ability** | The agent knows where to *put* a new file without asking | Fixed module layout (`types.py`/`enums.py`/`service.py`), tests colocated or mirrored 1:1, no code outside `src/` |
| 3 | **Architectural boundaries** | The agent can't quietly wire the API layer into the DB layer | Layer import bans, per-package allowlists, no cyclic imports |
| 4 | **Security & privacy** | Whole classes of incident become impossible | No plaintext secrets, mandatory input-validation schema at trust boundaries, banned unsafe APIs (`eval`, `subprocess(shell=True)`, `pickle.loads`) |
| 5 | **Testability** | Tests stay fast and deterministic, so the Stop gate stays usable | Every logic module has a test file, no network in unit tests, no `time.sleep` in tests |
| 6 | **Observability** | Output is greppable and consistent | Structured logging only (`print` banned), telemetry naming conventions, no bare `except: pass` |
| 7 | **Documentation signals** | The next session inherits the reasoning | Docstrings required on public API, ADR links required on rules/modules that encode a decision |

Categories 1–3 are the ones with the largest agent-specific payoff and the ones people
most often haven't written down. Ask about those first.

---

## 3. Writing a rule the agent can act on

A rule's message is a prompt that fires at exactly the right moment. Design it that way.

A weak message states the violation. A strong message states the violation, the reason,
and **the exact replacement** — because the agent's next action is a rewrite, and it should
not have to guess:

```
# weak
TID251 `requests` is banned.

# strong
TID251 `requests` is banned here — it bypasses our retry/timeout policy.
Use `src.core.http_client.get()`, same signature plus a `timeout=` default.
```

Three properties worth engineering for:

- **Name the replacement, with an importable path.** The agent will grep for it. If the
  replacement doesn't exist yet, the rule is premature.
- **Point at the reasoning, don't inline it.** `See docs/adr/0007-http-client.md` costs
  ~8 tokens and lets a curious agent read 200 lines only when it matters.
- **Autofix where the transform is unambiguous.** An autofixed violation costs the agent
  zero context. Ruff's `--fix`, ESLint's `--fix` and ast-grep rewrites all run in the
  PostToolUse layer, so a fixable rule never reaches the model at all. Reserve
  model-visible errors for judgment calls.

---

## 4. Where to implement a rule: the escalation ladder

Always take the cheapest rung that expresses the rule — config beats a plugin, a plugin
beats a custom AST rule. Cost here is maintenance you pay forever.

| Rung | Mechanism | Good for | Cost |
|---|---|---|---|
| 1 | Existing lint rule you just enable (ruff `TID`, `INP`, `S`; ESLint `no-restricted-*`) | Bans, import hygiene, layout | Minutes |
| 2 | Config-driven allow/deny in the linter (`banned-api`, `no-restricted-imports` paths) | "Use our helper, not that library" | Minutes |
| 3 | Dedicated boundary tool (import-linter, eslint-plugin-boundaries, dependency-cruiser) | Layered architecture, cycles | An afternoon, then stable |
| 4 | Semgrep / ast-grep pattern rule | Structural patterns the linter has no concept of | Hours; YAML, no compilation |
| 5 | Custom ESLint/Ruff plugin or a repo script in the Stop hook | Project-specific invariants (e.g. "every service module has a test file") | Real code, real maintenance |

Rung 5 is legitimate — a 20-line Python script that walks `src/` and asserts a 1:1
test mapping is often the highest-value rule in a repo — but write it only after rungs 1–4
have been ruled out.

---

## 5. Ready-made rules per ecosystem

### Python

```toml
# pyproject.toml

[tool.ruff.lint]
extend-select = [
  "TID",   # tidy imports: relative-import bans + banned-api
  "INP",   # implicit namespace packages (missing __init__.py)
  "S",     # bandit-equivalent security rules
  "T20",   # print / pprint  -> forces structured logging
  "ARG",   # unused arguments (dead parameters agents love to leave behind)
  "ERA",   # commented-out code
]

[tool.ruff.lint.flake8-tidy-imports]
ban-relative-imports = "all"        # absolute paths only: greppable, movable

[tool.ruff.lint.flake8-tidy-imports.banned-api]
"requests".msg = "use src.core.http_client (retry + timeout policy) — docs/adr/0007"
"pickle".msg = "use src.core.serde.json_dump — pickle deserialization is unsafe"

[tool.ruff.lint.per-file-ignores]
"tests/*" = ["S101"]                # assert is the point in tests
```

| Need | Tool |
|---|---|
| Layer boundaries, no cycles | **import-linter** — https://github.com/seddonym/import-linter (contracts in `.importlinter`, runs in Stop/pre-commit) |
| Structural patterns | **Semgrep** — https://semgrep.dev, or **ast-grep** — https://ast-grep.github.io (ast-grep is faster and rewrites; Semgrep has the rule ecosystem) |
| No `import *` / undefined re-exports | ruff `F403`, `F405`, `RUF022` (sorted `__all__`) |
| Test colocation 1:1 | custom script in the Stop hook (rung 5) |

import-linter contract sketch:

```ini
# .importlinter
[importlinter]
root_package = src

[importlinter:contract:layers]
name = Layered architecture
type = layers
layers =
    src.api
    src.services
    src.repositories
    src.core
```

### TypeScript / JavaScript

| Need | Rule |
|---|---|
| Named exports only (grep-ability) | `import/no-default-export`, `import/no-anonymous-default-export` |
| Absolute aliases, no `../../..` | `no-restricted-imports` with `patterns: ["../*"]` + `paths` aliases in `tsconfig.json` |
| Layer boundaries | **eslint-plugin-boundaries** — https://github.com/javierbrea/eslint-plugin-boundaries, or **dependency-cruiser** — https://github.com/sverweij/dependency-cruiser (also detects cycles) |
| No `any` leaking into public API | `@typescript-eslint/no-explicit-any` + `explicit-module-boundary-types` |
| Structured logging | `no-console` |

```js
// eslint.config.js
rules: {
  "no-restricted-imports": ["error", {
    patterns: [{
      group: ["../../*"],
      message: "Use the @app/* alias — cross-package relative imports break on move.",
    }],
    paths: [{
      name: "axios",
      message: "Use @app/core/http — it carries our auth + tracing headers.",
    }],
  }],
}
```

### Language-agnostic

Gitleaks/detect-secrets for category 4, Semgrep for anything structural in a language
whose linter is weak. See `tool-placement.md` §2 for placement.

---

## 6. The rule lifecycle: drift → rule → mass fix → guard

When the user reports "the agent keeps doing X", this is the loop to run. Each pass ends
with the problem being *structurally impossible*, not just fixed once.

1. **Observe the drift.** Name the anti-pattern concretely, with two or three real
   examples from the repo. If you can't find examples, it's a hypothetical — don't write
   the rule yet.
2. **Codify it.** Pick the lowest rung from §4 that works. Write the message per §3.
   Include the autofix if the transform is unambiguous.
3. **Surface the blast radius.** Run the rule across the whole repo *before* enabling it:
   `ruff check --select TID251 .`, `semgrep --config rule.yaml .`. Count the violations.
   This number decides everything that follows — 3 violations means fix now, 300 means
   stage it.
4. **Remediate.** Autofix what's mechanical. For the rest, fix by directory or by owner in
   separate commits, so a revert stays cheap.
5. **Put it on the hot path and freeze it.** The rule now belongs in PostToolUse (if fast
   and file-local) or Stop, *and* in pre-commit — the Git layer is the one that survives a
   tool switch. Existing violations that won't be fixed now go on a time-boxed waiver
   (§7), never a permanent blanket ignore.

The compounding effect is the point: an issue that produced one rule can never produce a
second incident, and the agent's next session inherits the fix without reading anything.

---

## 7. Waivers and severity

Rules that can't be complied with get disabled — by the user, out of frustration, usually
along with the good rules around them. Give non-compliance a legitimate exit:

- **Severity is a lever, not a moral judgment.** New rule on a big codebase: start as a
  warning in the Stop hook (visible, non-blocking), promote to blocking once the count
  hits zero.
- **Prefer a shrinking baseline over a blanket ignore.** `per-file-ignores` scoped to the
  specific legacy paths, with a comment naming the cleanup issue, beats `# noqa` sprinkled
  everywhere — the scoped version is greppable and its size is a metric.
- **Time-box inline waivers.** `# noqa: TID251  # legacy client, remove with #142` tells
  the next agent whether this is permanent policy or unfinished work. Without the trailing
  reason, the agent copies the waiver into new code.
- **A rule violated everywhere is a wrong rule.** If the count doesn't shrink over a couple
  of weeks, the convention lost. Delete the rule rather than letting it rot as noise.

---

## 8. Anti-patterns

**Writing rules before the drift exists.** Speculative rules are pure friction; every one
is a message the agent has to reason about. Start from an actual repeated mistake.

**Style rules the formatter already owns.** Quote style, line length, import order — the
formatter settles these silently. A lint rule for them just burns agent context on
something with no semantic content.

**Rules that block without an alternative.** "Don't use X" with nothing to use instead
puts the agent in a loop: it tries a variant, gets blocked, tries another. Every ban needs
a named replacement (§3).

**Encoding the whole style guide at once.** Ten rules landed at once means ten
simultaneous violation streams and no signal about which one mattered. One rule per drift,
each verified green before the next.

**Blanket ignores to get green.** `--exit-zero`, `# type: ignore` at module level, a
`.semgrepignore` covering `src/` — the gate now reports success while checking nothing,
which is worse than not having it, because everyone stops looking.
