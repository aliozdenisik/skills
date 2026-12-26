# Tool → Hook Placement Guide

This file answers "which quality tool goes in which hook, and why".
Source: *Factory Droid Linter & Hook Guide* (technical brief prepared for Ali Özden Işık).

## Contents

1. [The core decision table](#1-the-core-decision-table)
2. [Tool shelf by language](#2-tool-shelf-by-language)
3. [PostToolUse matcher logic](#3-posttooluse-matcher-logic)
4. [PostToolUse: file type → check](#4-posttooluse-file-type--check)
5. [Stop hook: the pre-delivery gate](#5-stop-hook-the-pre-delivery-gate)
6. [Dead code and agent slop](#6-dead-code-and-agent-slop)
7. [The "didn't use the existing helper" problem](#7-the-didnt-use-the-existing-helper-problem)
8. [Parallel or sequential: the one-script rule](#8-parallel-or-sequential-the-one-script-rule)
9. [Pyright and the virtual environment](#9-pyright-and-the-virtual-environment)
10. [Other hook types: a short map](#10-other-hook-types-a-short-map)

---

## 1. The core decision table

The governing principle: **the agent produces code; the formatter, linter, type checker, tests and security scanner audit it.** A prompt states intent, a hook enforces. Quality comes from a gate, not from asking nicely.

| Check type | Tools | Recommended hook | Why |
|---|---|---|---|
| Formatter | `ruff format`, Prettier, `shfmt`, `gofmt` | PostToolUse | Safe reformatting right after the write. Must print nothing on success. |
| Fast linter | `ruff check`, ESLint (single file), markdownlint | PostToolUse | Changed file only. Short output on error; keep the context clean. |
| Deep linter | Pylint | Stop | Slow and noisy. Only meaningful at the final gate. |
| Type checker | Pyright, mypy, `ty`, `tsc` | Stop | Needs project context. Running it per-file is misleading. |
| Tests | pytest, Vitest, Jest | Stop / pre-push | Too heavy to run after every edit. |
| Security scanner | Bandit, pip-audit, Trivy, Semgrep | Stop / pre-push / CI | Output can be long. |
| Secret scanner | Gitleaks, detect-secrets | PreToolUse + pre-commit | A secret must be caught before it enters the repo. |
| Dead code | Vulture, coverage | Stop (report, don't delete) | Auto-deletion is dangerous. |

**The critical distinction:** CLI-tool hooks (PostToolUse/Stop) run inside the agent's *current session* and are not guaranteed — the user can turn them off or use a different tool. Git hooks (pre-commit/pre-push) run *no matter which tool wrote the code*. So put the mandatory gates on the Git side and use the CLI hooks for fast feedback.

**SessionEnd is not suitable for critical checks.** If the user hits CTRL+C or kills the terminal, neither Stop nor SessionEnd is guaranteed to run; critical checks belong in PostToolUse/PreToolUse/Stop.

**When two tools could own the same job, give it to the one that auto-fixes.** A PostToolUse hook that silently rewrites the file closes the loop without the agent ever seeing it — no output, no context spent, nothing to come back and re-check. A tool that only reports the same problem means the agent has to read the complaint, decide the fix, and burn a turn re-editing the file it just wrote. Both approaches produce a compliant file eventually, but only one of them does it for free. So wherever a job has both a fix-it-for-you option and a tell-the-agent-about-it option — Prettier vs. a formatter-shaped lint rule, `ruff check --fix` vs. leaving the violation for the model to patch — install the one that fixes it, and only fall back to reporting for things that genuinely need judgment (an unused function that might be a plugin hook, a security finding, a design decision). This is why Prettier is the default formatter for Markdown/JSON/YAML even in a repo that never asked for it by name: it removes a whole category of round trips that a report-only tool would otherwise hand back to the agent.

---

## 2. Tool shelf by language

> **These shelves are examples, not an inventory.** They cover a few common ecosystems; there are many more, and the tools within an ecosystem change. If the repo you're gating isn't represented here — R, Elixir, Terraform, Zig, Lua, Solidity, LaTeX, dbt, Ansible, anything newer — search the web for that community's current formatter, linter, type checker, test runner and security scanner, and for how they're normally wired into pre-commit. Every living ecosystem has them. Also re-check the entries below rather than trusting them: tooling consolidates, and the "standard" choice moves.

### Python
| Tool | What it does | Where | Auto-fix | Link |
|---|---|---|---|---|
| **Ruff** | Linter + formatter (replaces Flake8/isort/pyupgrade/black) | PostToolUse + pre-commit | Yes (safe fixes) | https://github.com/astral-sh/ruff |
| **Pyright** | Static type checker; also surfaces wrong-environment and unresolved-import problems | Stop | No | https://github.com/microsoft/pyright |
| **ty** | Astral's Rust type checker; 10–100x faster than mypy/Pyright, still 0.0.x (no stable API), no plugin system | Stop + pre-commit | No | https://github.com/astral-sh/ty |
| **mypy** | Mature type checker with a plugin ecosystem (Django/SQLAlchemy/Pydantic) | pre-commit / pre-push | No | https://github.com/python/mypy |
| **Pylint** | Deeper quality analysis: complexity, code smells, class/function issues | Stop (selective, start with `--errors-only`) | No | https://github.com/pylint-dev/pylint |
| **pytest** | Test runner | Stop / pre-push | No | https://github.com/pytest-dev/pytest |
| **Bandit** | Python SAST, risky patterns | Stop / pre-push | No | https://github.com/PyCQA/bandit |
| **pip-audit** | Dependency CVE scan (PyPI/OSV) | pre-push / CI | Partial (`--fix`) | https://github.com/pypa/pip-audit |
| **Vulture** | Suspected unused/dead code | Stop (report only) | No | https://github.com/jendrikseipp/vulture |
| **nbstripout** | Strips Jupyter outputs/metadata | pre-commit | Yes | https://github.com/kynan/nbstripout |

### JavaScript / TypeScript
| Tool | What it does | Where | Link |
|---|---|---|---|
| **Prettier** | JS/TS/JSON/YAML/Markdown formatter | PostToolUse | https://github.com/prettier/prettier |
| **ESLint** | JS/TS linter | PostToolUse (single file) + Stop (full) | https://github.com/eslint/eslint |
| **tsc** | TypeScript type/build check (`tsc --noEmit`) | Stop | https://github.com/microsoft/TypeScript |
| **Biome** | Rust alternative that replaces Prettier + ESLint | PostToolUse + Stop | https://github.com/biomejs/biome |
| **Vitest / Jest** | Test runner | Stop / pre-push | — |
| **npm audit** | Dependency CVE | pre-push / CI | — |

### Shell / Docker / Config
| Tool | What it does | Where | Link |
|---|---|---|---|
| **shfmt** | Shell formatter | PostToolUse | https://github.com/mvdan/sh |
| **ShellCheck** | Shell static analysis | PostToolUse + Stop | https://github.com/koalaman/shellcheck |
| **Hadolint** | Dockerfile linter (also ShellChecks the bash inside RUN) | PostToolUse / pre-commit | https://github.com/hadolint/hadolint |
| **yamllint** | YAML syntax/style | PostToolUse + pre-commit | https://github.com/adrienverge/yamllint |
| **markdownlint-cli2** | Markdown format/standards | PostToolUse | https://github.com/DavidAnson/markdownlint-cli2 |
| **Trivy** | Container + FS + dependency + secret + IaC misconfig | pre-push / CI | https://github.com/aquasecurity/trivy |

### Documentation / prose-first repos
For repos whose product is documents (research notes, specs, a wiki) rather than a running program. These are the *only* gates such a repo needs — the Python and JS shelves above don't apply when there's no code.

| Tool | What it does | Where | Link |
|---|---|---|---|
| **Prettier** | Markdown/JSON/YAML formatting — the default formatter for these types; install it even if the repo hasn't used it before | PostToolUse | https://github.com/prettier/prettier |
| **markdownlint-cli2** | Markdown structure/style rules Prettier doesn't cover (heading levels, list markers, required-blank-lines) | PostToolUse + pre-commit | https://github.com/DavidAnson/markdownlint-cli2 |
| **lychee** | Fast link checker for internal and external links | pre-commit / pre-push (network) | https://github.com/lycheeverse/lychee |
| **typos** / **cspell** | Spell check — needs a project dictionary or it's all false positives on day one | pre-commit, opt-in | https://github.com/crate-ci/typos |
| **pre-commit hygiene hooks** | `end-of-file-fixer`, `trailing-whitespace`, `check-added-large-files`, `check-json/yaml/toml`, `mixed-line-ending` | pre-commit | https://github.com/pre-commit/pre-commit-hooks |
| **a project-specific grep/Semgrep rule** | The repo's own written conventions: required output language, required character set, banned sources or terms | PostToolUse — see `agent-directive-lint.md` | — |

### Language-agnostic security / architecture
| Tool | What it does | Where | Link |
|---|---|---|---|
| **Gitleaks** | Secret detection (entropy + known formats) | PreToolUse + pre-commit | https://github.com/gitleaks/gitleaks |
| **detect-secrets** | Baseline-driven secret detection | pre-commit | https://github.com/Yelp/detect-secrets |
| **Semgrep** | Multi-language SAST + custom architecture guardrails | PostToolUse (small rules) / Stop (full) | https://github.com/semgrep/semgrep |
| **ast-grep** | AST-based structural search/rewrite | Stop / targeted PostToolUse | https://github.com/ast-grep/ast-grep |
| **pre-commit** | Orchestrates most of the above from one `.pre-commit-config.yaml`; the lowest-maintenance approach for a solo developer | orchestrator | https://pre-commit.com |

---

## 3. PostToolUse matcher logic

PostToolUse should not fire for every tool. Running a linter after Read/Search/Grep/Glob/List is pure wasted time and context. **Target only the tools that write or modify files.**

| Tool type | PostToolUse? | Rationale |
|---|---|---|
| Create / Write / NewFile | Yes | A new file exists; format and quick-lint it. |
| Edit / MultiEdit / ApplyPatch | Yes | The most critical case; the agent can break existing code. |
| Generate / Scaffold / Refactor | Yes, if present | If it emits code, check the changed file. |
| Read / View / Open | No | Nothing changed. |
| Search / Grep / Glob / List | No | Search and listing only. |
| Bash / Terminal | Carefully | Not after every bash call; only meaningful for commands that produce files. |

---

## 4. PostToolUse: file type → check

| File type | Check order | Note |
|---|---|---|
| Python | `ruff check --fix "$FILE"` → `ruff format "$FILE"` | Astral's own docs: *"In order to both sort imports and format, call the Ruff linter and then the formatter"* — import-sorting fixes can require a reformat. |
| JS/TS | `prettier --write "$FILE"` → `eslint --fix "$FILE"` | Formatter first, linter second, on the same file. |
| Shell | `shfmt -w "$FILE"` → `shellcheck "$FILE"` | Catches script bugs early. |
| Markdown | `prettier --write "$FILE"` → `markdownlint-cli2 --fix "$FILE"` | Prettier owns formatting (spacing, wrapping); markdownlint-cli2 owns the structural rules Prettier doesn't touch. Same split as Python's linter-then-formatter order, just reversed because here the formatter is the one both tools would otherwise fight over. |
| YAML/JSON | `prettier --write "$FILE"` → `yamllint "$FILE"` | Prettier formats, yamllint catches semantic YAML errors Prettier doesn't parse for. |
| Dockerfile | `hadolint "$FILE"` | Warning in PostToolUse, blocking in pre-commit. |

**Important rule:** PostToolUse must produce **no output on success**. On error, cap it at 50–80 lines. Otherwise the agent's context fills with terminal noise and the model loses focus on the actual work.

---

## 5. Stop hook: the pre-delivery gate

The Stop hook runs as the agent is about to say "I'm done". If the hook returns an error (exit 2) the agent doesn't stop — it keeps fixing. This is the single most valuable place for a quality gate.

The Stop hook doesn't need to scan the whole project — use git to find the changed files and check only those:

```bash
{
  git diff --name-only --diff-filter=ACMR
  git diff --cached --name-only --diff-filter=ACMR
  git ls-files --others --exclude-standard
} | sort -u
```

| Stop check | Recommended | Note |
|---|---|---|
| `ruff check` (changed) | Yes | Fast final Python lint. |
| Pyright / `ty` / `tsc` | Yes | Project-aware type check. |
| Pylint | Selective | Noisy; start with `--errors-only`. |
| pytest | Yes | Relevant tests first; full suite if needed. |
| Bandit | Yes | Python security risk. |
| pip-audit | Stop or CI | Can get heavy. |
| Vulture | Report, don't block | Never auto-delete. |
| Trivy | Stop or CI | Docker/FS security. |

---

## 6. Dead code and agent slop

The right approach: detect it in the Stop hook, but **never delete automatically**.

| Category | Examples |
|---|---|
| Safe to auto-fix | unused import, unused local variable, formatting, whitespace |
| Report, verify by hand | unused function, class, file, endpoint, Pydantic/SQLAlchemy model, plugin/handler |

The reason: a FastAPI route, a Pydantic model, a SQLAlchemy model, a plugin handler or a CLI command all look unused to static analysis, but they're invoked at runtime through a decorator or registry. Deleting them breaks the project silently.

---

## 7. The "didn't use the existing helper" problem

An agent writing a function from scratch instead of using a library or an existing project helper is the classic reinventing-the-wheel problem. It's hard to catch fully automatically, but you can encode policy in the critical spots:

| Tool | Role here |
|---|---|
| Ruff `flake8-tidy-imports` banned-api | Catch forbidden imports/functions |
| Semgrep | Custom static analysis, architecture guardrails |
| ast-grep | Catch or rewrite similar AST patterns |

Example policies: `requests.get` is banned → use `src.core.http_client`. `print` is banned → use `logger`. Don't write a new `normalize_text` → use `src.utils.text.normalize_text`.

Ruff banned-api example (`pyproject.toml`):

```toml
[tool.ruff.lint.flake8-tidy-imports.banned-api]
"requests".msg = "use src.core.http_client (retry + timeout policy) — docs/adr/0007"
```

Note the message: it names the replacement by importable path. A ban that only says "don't"
sends the agent hunting for a variant that passes.

This is one instance of a broader technique — encoding project conventions as rules so the
agent self-corrects instead of waiting for review. See `agent-directive-lint.md` for the
full treatment: rule categories, boundary tools (import-linter, eslint-plugin-boundaries,
dependency-cruiser), and the drift→rule→mass-fix→guard lifecycle.

---

## 8. Parallel or sequential: the one-script rule

Multiple hooks matching the same event can run **in parallel**. That makes it risky to register order-dependent work (formatter + linter + tests) as separate hook entries — the formatter rewrites the file the linter is reading.

**The safest design: one script per event.** You control the ordering inside the script.

```
.<tool>/hooks/post-tool-quality.sh   → PostToolUse → format/lint the changed file
.<tool>/hooks/stop-quality-gate.sh   → Stop        → lint/typecheck/test/security on changed files
```

---

## 9. Pyright and the virtual environment

Pyright surfaces import resolution, type mismatches and wrong-environment problems in FastAPI/Pydantic/SQLAlchemy projects. It's generally too heavy and too project-context-dependent for PostToolUse — run it in the Stop hook or CI.

If you're getting `"import could not be resolved"`, the problem is usually not the code but the virtual environment setup. Define `.venv` and `pyrightconfig.json` explicitly:

```json
{
  "venvPath": ".",
  "venv": ".venv",
  "typeCheckingMode": "basic",
  "exclude": [".venv", "node_modules", "__pycache__"]
}
```

---

## 10. Other hook types: a short map

| Hook | When | Use for |
|---|---|---|
| PreToolUse | Before a tool runs | Block dangerous operations: `rm -rf`, `sudo`, reading `.env`, edits inside `node_modules`/`.venv`/`dist`/`build`. |
| PostToolUse | After a tool runs | Fast format/lint on the changed file. |
| Stop | When the agent tries to finish | Final quality gate: lint/typecheck/test/security/dead-code report. |
| SessionStart | At session start | Short project health snapshot: branch, venv, package manager, quality tooling. Not suitable for quality checks. |
| SessionEnd | At session close | Audit log, changed-file summary, cleanup. **Not a critical gate** (advisory, and not guaranteed to run). |
| UserPromptSubmit | Before a prompt is processed | Short task classification. Don't inject long context. |
| SubagentStop | When a subagent finishes | Log worker changes, check for conflicts. |
| PreCompact | Before context compaction | Write a decision/TODO/diff summary to a file. Don't use for lint/test. |
| Notification | On notifications | Operational visibility/logging. |

---

## Sources

- Factory Hooks Guide — https://docs.factory.ai/cli/configuration/hooks-guide
- Factory Hooks Reference — https://docs.factory.ai/reference/hooks-reference
- Claude Code Hooks — https://code.claude.com/docs/en/hooks
- Codex CLI Hooks — https://developers.openai.com/codex/hooks
- pre-commit framework — https://pre-commit.com
- Ruff — https://docs.astral.sh/ruff
- ty — https://astral.sh/blog/ty
- ty/mypy/Pyright comparison — https://pydevtools.com/handbook/explanation/how-do-mypy-pyright-and-ty-compare/
