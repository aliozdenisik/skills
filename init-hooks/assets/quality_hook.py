#!/usr/bin/env python3
"""Tool-independent quality hook.

Claude Code, Codex CLI and Factory Droid share the same stdin-JSON hook
contract, so this script runs unchanged on all three. Because tool names differ
between them, it does not dispatch on the tool name — it dispatches on the
**file path it can extract from the payload**. If no path is found, it exits
quietly.

Subcommands:
    post-tool   Fast format + lint on a single file. Completely silent on success.
    stop        Lint/type/test/security gate over the changed files.
    pre-tool    Barrier against dangerous commands and protected paths.

Behaviour is read from `.quality-hooks/config.json`, which sits next to this
script. If the config is missing the script exits 0 without doing anything —
so a half-finished install never blocks the agent.

Exit codes (identical across all three tools):
    0  success, the agent sees nothing
    2  stderr is fed to the agent (a warning in post-tool, a block in stop)
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG_PATH = HERE / "config.json"
STOP_BLOCK_STATE_PATH = HERE / ".stop_block_count"
STOP_MAX_BLOCKS = 3

# Never touch anything under these directories — it isn't agent-authored code.
# `.quality-hooks` matters in particular: if we lint our own hook script, every
# Stop call reports errors about our own code style and the agent tries to
# "fix" it.
SKIP_DIRS = {
    ".venv", "venv", "env", ".env", "node_modules", ".git", "dist", "build",
    "__pycache__", ".mypy_cache", ".ruff_cache", ".pytest_cache", "site-packages",
    ".next", ".nuxt", "target", "vendor", ".tox", ".quality-hooks",
}


# ------------------------------------------------------------------- helpers


def load_config() -> dict:
    try:
        return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def read_payload() -> dict:
    """Read the JSON from stdin. If it's malformed, return {} — the hook must
    never fail because of its own input parsing."""
    try:
        raw = sys.stdin.read()
    except Exception:
        return {}
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def project_root(cfg: dict, payload: dict) -> Path:
    """Project root: config > environment variable > payload cwd > script location.

    Each tool uses a different env var and hooks run from a working directory
    that changes, so we try several sources in order.
    """
    configured = cfg.get("project_root")
    if configured:
        p = Path(configured).expanduser()
        if p.is_absolute() and p.exists():
            return p
    for var in ("CLAUDE_PROJECT_DIR", "FACTORY_PROJECT_DIR", "CODEX_PROJECT_DIR"):
        val = os.environ.get(var)
        if val and Path(val).is_dir():
            return Path(val)
    cwd = payload.get("cwd")
    if cwd and Path(cwd).is_dir():
        return Path(cwd)
    return HERE.parent


def build_env(cfg: dict, root: Path) -> dict:
    """Put the virtual environment on PATH.

    This step is critical: the agent runs the hook with the system PATH and the
    project's venv is not active. Skip it and you either get
    'ruff: command not found', or a globally installed ruff bound to the wrong
    Python runs and emits phantom errors because it can't see the project's
    dependencies.
    """
    env = os.environ.copy()
    venv = (cfg.get("python") or {}).get("venv")
    if venv:
        vpath = root / venv
        bindir = vpath / ("Scripts" if os.name == "nt" else "bin")
        if bindir.is_dir():
            env["PATH"] = f"{bindir}{os.pathsep}{env.get('PATH', '')}"
            env["VIRTUAL_ENV"] = str(vpath)
            env.pop("PYTHONHOME", None)
    node_bin = root / "node_modules" / ".bin"
    if node_bin.is_dir():
        env["PATH"] = f"{node_bin}{os.pathsep}{env.get('PATH', '')}"
    return env


def extract_file_path(payload: dict) -> Path | None:
    """Pull the edited file's path out of the payload.

    Claude Code and Droid use `file_path`; Codex's apply_patch may use other
    keys. Try all of them, and return None if nothing matches so the script
    exits quietly — not running a linter beats running it on the wrong file.
    """
    ti = payload.get("tool_input") or {}
    if not isinstance(ti, dict):
        return None
    for key in ("file_path", "filePath", "path", "notebook_path", "target_file"):
        val = ti.get(key)
        if isinstance(val, str) and val.strip():
            return Path(val)
    # apply_patch style: a single filename may be recoverable from the patch body
    patch = ti.get("patch") or ti.get("input") or ti.get("changes")
    if isinstance(patch, str):
        m = re.search(r"^\*\*\* (?:Add|Update) File: (.+)$", patch, re.MULTILINE)
        if m:
            return Path(m.group(1).strip())
    return None


def is_skippable(path: Path, root: Path) -> bool:
    parts = set(path.parts)
    if parts & SKIP_DIRS:
        return True
    try:
        path.resolve().relative_to(root.resolve())
    except (ValueError, OSError):
        return True  # never touch files outside the project
    return False


def run(cmd: list[str], cwd: Path, env: dict, timeout: int) -> tuple[int, str]:
    """Run a command; return (returncode, combined output). Missing tool → (0, '')."""
    if not cmd:
        return 0, ""
    exe = shutil.which(cmd[0], path=env.get("PATH"))
    if exe is None:
        return 0, ""  # not installed: skip quietly so a partial install never blocks
    try:
        p = subprocess.run(
            [exe, *cmd[1:]], cwd=str(cwd), env=env, timeout=timeout,
            capture_output=True, text=True, check=False,
        )
    except subprocess.TimeoutExpired:
        return 1, f"{cmd[0]}: timed out after {timeout}s"
    except OSError as exc:
        return 0, f"{cmd[0]}: could not run ({exc})"
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def trim(text: str, max_lines: int) -> str:
    """Cap the output to protect the agent's context.

    Unbounded linter output fills the context window and the model loses focus
    on the actual task; 50-80 lines is more than enough to understand an error.
    """
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) <= max_lines:
        return "\n".join(lines)
    dropped = len(lines) - max_lines
    return "\n".join(lines[:max_lines] + [f"... ({dropped} more lines trimmed)"])


def expand(cmd: list[str], files: list[str], single: str | None) -> list[str] | None:
    """Fill the {file} and {files} placeholders. Skip the command if {files} is empty."""
    out: list[str] = []
    for token in cmd:
        if token == "{files}":
            if not files:
                return None
            out.extend(files)
        elif token == "{file}":
            if single is None:
                return None
            out.append(single)
        else:
            out.append(token)
    return out


# ----------------------------------------------------------------- post-tool


def cmd_post_tool(cfg: dict, payload: dict) -> int:
    root = project_root(cfg, payload)
    path = extract_file_path(payload)
    if path is None:
        return 0
    if not path.is_absolute():
        path = root / path
    if not path.is_file() or is_skippable(path, root):
        return 0

    rules = (cfg.get("post_tool") or {}).get("by_extension") or {}
    steps = rules.get(path.suffix)
    if not steps:
        return 0

    env = build_env(cfg, root)
    timeout = int((cfg.get("post_tool") or {}).get("timeout_seconds", 20))
    max_lines = int((cfg.get("post_tool") or {}).get("max_output_lines", 60))

    problems: list[str] = []
    for step in steps:
        cmd = expand(step, [], str(path))
        if cmd is None:
            continue
        code, out = run(cmd, root, env, timeout)
        if code != 0 and out.strip():
            problems.append(out.strip())

    if not problems:
        return 0  # silent on success — don't pollute the agent's context

    body = trim("\n".join(problems), max_lines)
    rel = os.path.relpath(path, root)
    print(
        f"[quality] {rel} — issues that could not be auto-fixed, please fix them:\n{body}",
        file=sys.stderr,
    )
    return 2  # stderr goes to the agent; the tool already ran, we block nothing


# ---------------------------------------------------------------------- stop


def changed_files(root: Path, env: dict) -> list[str]:
    """Unstaged + staged + untracked files.

    The Stop hook has no reason to scan the whole project; whatever the agent
    touched is already visible to git.
    """
    cmds = [
        ["git", "diff", "--name-only", "--diff-filter=ACMR"],
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"],
        ["git", "ls-files", "--others", "--exclude-standard"],
    ]
    seen: list[str] = []
    for c in cmds:
        code, out = run(c, root, env, 20)
        if code != 0:
            continue
        for line in out.splitlines():
            line = line.strip()
            if line and line not in seen:
                seen.append(line)
    result = []
    for rel in seen:
        p = root / rel
        if p.is_file() and not is_skippable(Path(rel), root):
            result.append(rel)
    return result


def read_stop_block_count() -> int:
    try:
        return int(STOP_BLOCK_STATE_PATH.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return 0


def write_stop_block_count(n: int) -> None:
    try:
        STOP_BLOCK_STATE_PATH.write_text(str(n), encoding="utf-8")
    except OSError:
        pass


def clear_stop_block_count() -> None:
    try:
        STOP_BLOCK_STATE_PATH.unlink(missing_ok=True)
    except OSError:
        pass


def cmd_stop(cfg: dict, payload: dict) -> int:
    # Infinite-loop protection: block at most STOP_MAX_BLOCKS times per finish
    # attempt, then let the agent stop even if issues remain. `stop_hook_active`
    # only tells us "already inside a blocked chain" (bool), not how many times
    # — so a small counter file on disk tracks it across the separate process
    # invocations each Stop call is. `stop_hook_active` being false means this
    # is a fresh finish attempt (not a continuation of a previous block), so
    # the counter resets there.
    if not payload.get("stop_hook_active"):
        clear_stop_block_count()

    root = project_root(cfg, payload)
    env = build_env(cfg, root)
    stop_cfg = cfg.get("stop") or {}
    checks = stop_cfg.get("checks") or []
    if not checks:
        return 0

    files = changed_files(root, env)
    if not files:
        return 0

    timeout = int(stop_cfg.get("timeout_seconds", 180))
    max_lines = int(stop_cfg.get("max_output_lines", 80))

    blocking: list[str] = []
    advisory: list[str] = []

    for check in checks:
        name = check.get("name", "check")
        exts = check.get("extensions")
        matching = (
            [f for f in files if Path(f).suffix in exts] if exts else list(files)
        )
        if exts and not matching:
            continue
        if check.get("requires_match") and not matching:
            continue

        cmd = expand(check.get("cmd") or [], matching, None)
        if cmd is None:
            continue
        code, out = run(cmd, root, env, int(check.get("timeout_seconds", timeout)))
        if code == 0 or not out.strip():
            continue
        block = "\n".join([f"### {name}", trim(out.strip(), max_lines)])
        (blocking if check.get("blocking", True) else advisory).append(block)

    if advisory and not blocking:
        print("\n\n".join(advisory), file=sys.stderr)
        return 0  # report it but don't halt the work (e.g. suspected dead code)

    if not blocking:
        clear_stop_block_count()
        return 0

    attempt = read_stop_block_count() + 1
    if attempt > STOP_MAX_BLOCKS:
        # Give up rather than loop forever: tell the agent plainly and let it
        # finish. The git-side pre-commit/pre-push gate is still there to stop
        # unfixed issues from actually landing.
        clear_stop_block_count()
        print(
            f"Quality gate still failing after {STOP_MAX_BLOCKS} fix attempts — "
            "finishing anyway. Remaining issues (also enforced at commit/push):\n\n"
            + "\n\n".join(blocking + advisory),
            file=sys.stderr,
        )
        return 0

    write_stop_block_count(attempt)
    print(
        f"Quality gate failed (attempt {attempt}/{STOP_MAX_BLOCKS}). "
        "Fix the issues below, then finish.\n\n"
        + "\n\n".join(blocking + advisory),
        file=sys.stderr,
    )
    return 2  # the agent doesn't stop; it keeps fixing


# ------------------------------------------------------------------ pre-tool


def cmd_pre_tool(cfg: dict, payload: dict) -> int:
    pre = cfg.get("pre_tool") or {}
    root = project_root(cfg, payload)
    ti = payload.get("tool_input") or {}
    if not isinstance(ti, dict):
        return 0

    command = ti.get("command") or ti.get("cmd") or ""
    if isinstance(command, list):
        command = " ".join(str(c) for c in command)
    if isinstance(command, str) and command.strip():
        for entry in pre.get("denied_command_patterns") or []:
            pattern = entry.get("pattern") if isinstance(entry, dict) else entry
            reason = (
                entry.get("reason", "blocked by policy")
                if isinstance(entry, dict)
                else "blocked by policy"
            )
            try:
                if re.search(pattern, command):
                    print(f"[quality] Command blocked: {reason}\n  {command}",
                          file=sys.stderr)
                    return 2
            except re.error:
                continue

    path = extract_file_path(payload)
    if path is not None:
        rel = str(path)
        for entry in pre.get("protected_paths") or []:
            pattern = entry.get("pattern") if isinstance(entry, dict) else entry
            reason = (
                entry.get("reason", "protected path")
                if isinstance(entry, dict)
                else "protected path"
            )
            try:
                if re.search(pattern, rel):
                    print(f"[quality] Write blocked ({reason}): {rel}",
                          file=sys.stderr)
                    return 2
            except re.error:
                continue
        _ = root  # reserved for future relative-path checks
    return 0


# ---------------------------------------------------------------------- main


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: quality_hook.py {post-tool|stop|pre-tool}", file=sys.stderr)
        return 1
    cfg = load_config()
    if not cfg:
        return 0  # no config: do nothing
    payload = read_payload()
    mode = sys.argv[1]
    if mode == "post-tool":
        return cmd_post_tool(cfg, payload)
    if mode == "stop":
        return cmd_stop(cfg, payload)
    if mode == "pre-tool":
        return cmd_pre_tool(cfg, payload)
    print(f"unknown subcommand: {mode}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # the hook must never block the agent with its own bug
        print(f"[quality] hook error (ignored): {exc}", file=sys.stderr)
        sys.exit(0)
