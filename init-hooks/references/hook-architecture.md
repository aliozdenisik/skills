# Hook Architecture in AI Coding Tools: Which Quality Tool in Which Hook?

## TL;DR
- Fast, file-scoped fixes (format/lint/type) belong in the **Post-tool-use** hook (Claude Code / Codex CLI / Droid CLI / Cursor / Cline); heavy checks (tests/security) belong in **Git-native pre-commit/pre-push** — because "Pre-commit" and "Pre-push" are **not** native hook types in any AI tool; they are Git hooks (managed with the `pre-commit` framework).
- Core set for a Python/ML stack: **Ruff** (format+lint), **ty or mypy** (types), **Bandit + pip-audit + Gitleaks** (security), **pytest** (tests), **Hadolint + ShellCheck + Trivy** (Docker/shell/container), **nbstripout** (notebooks) — spread across four layers, not piled into one.
- The lowest-maintenance architecture for a solo dev or small team: only `ruff check --fix` + `ruff format` in the agent's **Post-tool-use** hook (non-blocking, auto-fixing); the real mandatory gates live in **pre-commit** (blocking) and **pre-push** (tests + scans) — all managed from a single `.pre-commit-config.yaml`.

---

## 1. HOOK TYPES AT A GLANCE

- **Pre-tool-use**: fires right before the agent runs a tool (Bash/Edit/Write); used to block dangerous commands or file changes (exit 2 / `permissionDecision: deny`). *(Claude Code ✅; Codex CLI ✅ — the official docs say "PreToolUse can intercept Bash, file edits performed through apply_patch, MCP tool calls, and other local function tools", which excludes hosted tools like `WebSearch`; Droid CLI ✅; Cursor ✅ `preToolUse`/`beforeShellExecution`; Cline ✅ "PreToolUse hooks run after approval but before execution"; Windsurf ✅ `pre_run_command` — block/allow only, cannot rewrite the command.)*
- **Post-tool-use**: fires after a tool completes successfully; ideal for running a formatter/linter on the file that was written or edited. *(Claude Code ✅; Codex CLI ✅; Droid CLI ✅; Cursor ✅ `postToolUse`/`afterFileEdit`; Cline ✅. Windsurf: file-scoped post-tool hook support could not be officially confirmed.)*
- **Stop**: fires when the agent finishes a task/response; used for end-of-task batch validation (lint+type) and for preventing the agent from finishing so it keeps working (exit 2). *(Claude Code ✅; Codex CLI ✅ — `decision: "block"` resumes the agent with a new continuation prompt; Droid CLI ✅; Cursor ✅ `stop`; Cline ✅.)*
- **Session-start**: fires once when a session begins or resumes; for environment prep, context loading, light pre-checks. Not suitable for quality control (it runs every session and must be fast). *(Claude Code ✅; Codex CLI ✅; Droid CLI ✅ with matchers `startup`/`resume`/`clear`/`compact`; Cursor ✅ `sessionStart`; Cline ✅.)*
- **Session-end**: fires once when the session ends; for cleanup, logging, summaries — **cannot block** (advisory). *(Claude Code ✅; Codex CLI ✅ — "SessionEnd hooks are advisory"; Droid CLI ✅ with `reason` values `clear`/`logout`/`prompt_input_exit`/`other`; Cursor ✅ `sessionEnd`; Cline ✅.)*
- **Pre-commit**: a **Git-native** hook fired by `git commit`; the mandatory pre-commit quality gate. It is **NOT a native hook type in any AI tool** — it's installed via the `pre-commit` framework (`.pre-commit-config.yaml`) and runs regardless of which tool wrote the code.
- **Pre-push**: a Git-native hook fired by `git push`; a heavier test/security gate before pushing. Again **not an AI-tool hook**; installed via the `pre-commit` framework's `pre-push` stage (`pre-commit install --hook-type pre-push`) or `.git/hooks/pre-push`.

> **The critical distinction:** AI-tool hooks (Post-tool-use/Stop) run inside the agent's *current session* and are not guaranteed (the user can disable them or use a different tool). Git hooks (pre-commit/pre-push) run *whichever tool wrote the code*. So put the mandatory gates in Git hooks and use AI hooks for early, fast feedback.

> **A note on standardisation:** Claude Code's hook JSON schema has become a de-facto standard; Codex CLI (`.codex/hooks.json`), Factory Droid (`.factory/hooks.json`, `FACTORY_PROJECT_DIR`) and Cline share the same `PreToolUse`/`PostToolUse`/`Stop`/`SessionStart`/`SessionEnd` event names and stdin-JSON shape, so hook scripts are largely portable between tools. Cursor and Windsurf use their own camelCase event names.

---

## 2. TEN COMMON HOOK USES

**1) Automatic formatting**
- Hook type: Post-tool-use (`Edit|Write` matcher)
- Check: format the Python file that was written
- Tool: Ruff formatter
- Example command: `ruff format "$FILE"`
- Blocking? Auto-fix (non-blocking)
- Why this hook: runs instantly on every file write; keeps the diff clean so there are no surprises at commit time.

**2) Fast lint + auto-fix**
- Hook type: Post-tool-use (`Edit|Write`)
- Check: lint rules + safe automatic fixes
- Tool: Ruff linter
- Example command: `ruff check --fix "$FILE"`
- Blocking? Warning (applies fixes, writes remaining errors into the agent's context)
- Why this hook: Rust-based, millisecond-scale; running it per-file is cheap.

**3) Blocking dangerous commands**
- Hook type: Pre-tool-use (`Bash`)
- Check: `rm -rf`, `git push --force`, access to credential files
- Tool: custom shell/Python script (parse `.tool_input.command` with jq)
- Example command: `grep -q 'rm -rf' && exit 2`
- Blocking? **Blocking** (exit 2 / `permissionDecision: deny`)
- Why this hook: the only point of intervention before a destructive operation happens.

**4) Blocking secret leaks (at write time)**
- Hook type: Pre-tool-use or Post-tool-use
- Check: API keys/tokens/`.env` contents
- Tool: Gitleaks (on Cursor: `beforeShellExecution`/`afterFileEdit`)
- Example command: `gitleaks protect --staged` / `gitleaks detect --no-git`
- Blocking? **Blocking**
- Why this hook: a secret must be caught before it enters the repo; this is the cheapest point before the commit.

**5) End-of-task full lint + type check**
- Hook type: Stop
- Check: lint + type check across all changed files
- Tool: Ruff + ty (or mypy)
- Example command: `ruff check . && ty check`
- Blocking? **Blocking** (exit 2 → the agent keeps working)
- Why this hook: the agent is forced to see and fix errors before declaring it's done.

**6) Mandatory pre-commit quality gate**
- Hook type: Pre-commit (Git-native)
- Check: format-check + lint + secrets + types
- Tool: pre-commit framework (ruff, gitleaks, ty hooks)
- Example command: `pre-commit run` (automatic on commit)
- Blocking? **Blocking**
- Why this hook: a tool-independent guarantee; dirty code cannot enter a commit.

**7) Pre-push test gate**
- Hook type: Pre-push (Git-native)
- Check: the full test suite
- Tool: pytest
- Example command: `pytest -q`
- Blocking? **Blocking**
- Why this hook: tests are expensive; running them on push rather than every commit is the right balance.

**8) Pre-push security/dependency scan**
- Hook type: Pre-push (Git-native)
- Check: dependency CVEs + Python SAST
- Tool: pip-audit + Bandit
- Example command: `pip-audit && bandit -r src/`
- Blocking? **Blocking** (above a severity threshold)
- Why this hook: heavy; the last gate before a vulnerability reaches remote branches.

**9) Dockerfile/shell checks**
- Hook type: Post-tool-use (`Dockerfile`/`*.sh` matcher) or Pre-commit
- Check: Dockerfile best practices + inline bash
- Tool: Hadolint (includes ShellCheck)
- Example command: `hadolint Dockerfile`
- Blocking? Warning (in Post-tool-use), Blocking (in Pre-commit)
- Why this hook: container definition mistakes get caught early; Hadolint also ShellChecks the bash inside RUN instructions.

**10) Stripping notebook outputs**
- Hook type: Pre-commit (Git-native)
- Check: strip Jupyter cell outputs/metadata
- Tool: nbstripout (or nb-clean)
- Example command: `nbstripout "$FILE"`
- Blocking? Auto-fix (modifies the file, forcing a re-commit)
- Why this hook: in ML projects, large output blobs and potential secret leaks bloat and endanger the repo.

---

## 3. THE FIFTEEN MOST USEFUL TOOLS

| Tool | Category | Covers | Which hook? | Example command | Auto-fix | Local/CI |
|---|---|---|---|---|---|---|
| **Ruff (format)** | Formatter | Python, Jupyter | Post-tool-use | `ruff format "$FILE"` | Yes | Both |
| **Ruff (check)** | Linter | Python (replaces Flake8/isort/pyupgrade) | Post-tool-use + Pre-commit | `ruff check --fix "$FILE"` | Yes (safe fixes) | Both |
| **ty** | Type checker | Python — Astral (the Ruff/uv team), Rust; beta announced 16 Dec 2025, 10–100x faster than mypy/Pyright, current release 0.0.x (no stable API yet) | Stop + Pre-commit | `ty check` | No | Both |
| **mypy** | Type checker | Python — mature, plugin ecosystem; mypy 2.0 (May 2026) introduced experimental parallel checking (`--num-workers N`) | Pre-commit / Pre-push | `mypy src/` | No | Both |
| **pytest** | Test runner | Python/ML unit + integration | Pre-push | `pytest -q` | No | Both |
| **Semgrep** | Static analyzer | Multi-language SAST, source-like pattern rules | Pre-commit / Pre-push | `semgrep --config=auto` | Partial | Both |
| **Bandit** | Security scanner | Python code security (SAST) | Pre-push | `bandit -r src/` | No | Both |
| **Gitleaks** | Secret scanner | Secrets in git/files (entropy + known formats) | Pre-tool-use + Pre-commit | `gitleaks protect --staged` | No | Both |
| **detect-secrets** | Secret scanner | Baseline-driven secret detection | Pre-commit | `detect-secrets-hook --baseline .secrets.baseline` | No | Both |
| **pip-audit** | Dependency scanner | Python dependency CVEs (PyPI/OSV, Trail of Bits) | Pre-push | `pip-audit` | Partial (`--fix`) | Both |
| **Vulture** | Dead-code detector | Globally unused Python code (functions/classes/variables) | Stop / Pre-commit | `vulture src/ --min-confidence 80` | No | Both |
| **Hadolint** | Docker linter | Dockerfile + inline bash (ShellCheck integrated) | Post-tool-use / Pre-commit | `hadolint Dockerfile` | No | Both |
| **ShellCheck** | Shell linter | Bash/sh script analysis | Post-tool-use / Pre-commit | `shellcheck script.sh` | No | Both |
| **Trivy** | Security/container scanner | Container images + FS + dependencies + secrets + IaC misconfig (Aqua Security) | Pre-push | `trivy fs --scanners vuln,secret .` | No | Both |
| **nbstripout** | Notebook cleaner | Strips Jupyter outputs/metadata | Pre-commit | `nbstripout "$FILE"` | Yes | Both |

> **Category coverage:** Formatter (Ruff format) · Linter (Ruff check) · Type checker (ty, mypy) · Test runner (pytest) · Static analyzer (Semgrep) · Security scanner (Bandit, Trivy) · Secret scanner (Gitleaks, detect-secrets) · Dependency scanner (pip-audit) · Dead-code detector (Vulture) · Docker/shell (Hadolint, ShellCheck).
>
> **Orchestrator:** the `pre-commit` framework manages most of these from a single `.pre-commit-config.yaml` and distributes them across both the pre-commit and pre-push stages — this is the lowest-maintenance approach for a solo developer.

---

## 4. RECOMMENDED READY-MADE COMBINATION (Python/ML stack)

### Layer 1 — Post-tool-use (fast, file-scoped, non-blocking)
In the AI tool's hook config (Claude Code `.claude/settings.json`, Codex `.codex/hooks.json`, Droid `.factory/hooks.json`, Cursor `.cursor/hooks.json`) with matcher = `Edit|Write`:
1. `ruff check --fix "$FILE"`
2. `ruff format "$FILE"`

**Order:** `ruff check --fix` first, then `ruff format`. Astral's official Ruff Formatter docs (docs.astral.sh/ruff/formatter) state: *"In order to both sort imports and format, call the Ruff linter and then the formatter"* — the linter runs first because import-sorting/lint-fix output may require a reformat. The goal: clean code as the agent writes, with no diff noise. This layer **does not block** (so formatter messages don't pollute the agent's context).

### Layer 2 — Stop (end of task, forces the agent to fix)
3. `ruff check .` (remaining lint)
4. `ty check` (type check — suitable for Stop because it recomputes diagnostics in ~4.7 ms after a file edit; Pyright does the same in ~386 ms)

If blocked with exit 2 the agent continues and fixes. **Don't put tests here** (slow, context-hungry, lengthens the agent loop).

### Layer 3 — Pre-commit (Git-native, mandatory gate, `.pre-commit-config.yaml`)
In order:
5. `ruff check --fix` → 6. `ruff format` → 7. `nbstripout` (if notebooks exist) → 8. `gitleaks protect --staged` (secrets) → 9. `hadolint` (Dockerfile) → 10. `ty check` or `mypy`

All blocking, all scoped to changed files only. Installed with `pre-commit install`.

### Layer 4 — Pre-push (Git-native, heavy checks, `pre-commit install --hook-type pre-push`)
In order:
11. `pytest -q` (all tests) → 12. `pip-audit` (dependency CVEs) → 13. `bandit -r src/` (Python SAST) → 14. `trivy fs --scanners vuln,secret .` (deep scan; if a Docker image is built, `trivy image <img>`)

All blocking, gated by severity (`trivy ... --severity HIGH,CRITICAL --exit-code 1`; Trivy exits 0 by default, so `--exit-code 1` is mandatory for gating). Vulture can optionally be added here or to Stop.

> **ML-specific note:** keep the type gate loose in LightGBM/CatBoost/XGBoost/NumPy-heavy code. The concrete risk with ty: it **has no plugin system**, and unlike mypy it checks un-annotated function bodies by default — so a mypy-clean codebase will surface new errors on ty's first run. Even FastAPI's author Sebastián Ramírez runs ty alongside mypy rather than instead of it; if you depend on Django ORM/Pydantic/SQLAlchemy plugins, stay on mypy. For notebooks, always put nbstripout in pre-commit (large output residue + secret-leak risk).

> **Tool support warning:** Cline Hooks only support **macOS and Linux** (no Windows — from the Cline blog: *"Hooks are currently supported on macOS and Linux only"*). Codex CLI hooks are subject to the trust review (`/hooks`) flow. Windsurf `pre_run_command` hooks cannot rewrite the command, only block or allow. Because of these platform constraints, always put **critical checks in the Git hooks (Layers 3–4)** for a portable guarantee; the AI hooks (Layers 1–2) are accelerators only.

---

## 5. SOURCES
- Claude Code Hooks reference — https://code.claude.com/docs/en/hooks
- OpenAI Codex CLI Hooks — https://developers.openai.com/codex/hooks
- Factory Droid CLI Hooks reference — https://docs.factory.ai/reference/hooks-reference
- Cursor Hooks — https://cursor.com/docs/hooks
- Cline Hooks (v3.36, 13 Nov 2025) — https://cline.bot/blog/cline-v3-36-hooks ; https://docs.cline.bot/features/hooks
- Windsurf Cascade Hooks — `.windsurf/hooks.json` / `~/.codeium/windsurf/hooks.json` (`pre_run_command`)
- Ruff (linter+formatter) — https://docs.astral.sh/ruff ; https://github.com/astral-sh/ruff-pre-commit
- ty (type checker) — https://astral.sh/blog/ty ; https://github.com/astral-sh/ty
- ty / mypy / pyright comparison — https://pydevtools.com/handbook/explanation/how-do-mypy-pyright-and-ty-compare/
- Bandit — https://github.com/PyCQA/bandit
- pip-audit — https://pypi.org/project/pip-audit/
- Gitleaks — https://github.com/gitleaks/gitleaks
- detect-secrets — https://github.com/Yelp/detect-secrets
- Semgrep — https://semgrep.dev ; https://github.com/semgrep/semgrep
- Hadolint (+ ShellCheck) — https://github.com/hadolint/hadolint
- ShellCheck — https://github.com/koalaman/shellcheck
- Trivy — https://github.com/aquasecurity/trivy ; https://github.com/aquasecurity/trivy-action
- Vulture — https://github.com/jendrikseipp/vulture
- nbstripout — https://github.com/kynan/nbstripout ; nb-clean — https://pypi.org/project/nb-clean/
- pre-commit framework — https://pre-commit.com
