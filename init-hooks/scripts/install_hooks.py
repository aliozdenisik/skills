#!/usr/bin/env python3
"""Safely write hook entries into a CLI tool's config file.

Usage:
    python3 install_hooks.py --root /project --tool claude-code[,codex,factory-droid]
                             [--events post-tool,stop,pre-tool] [--dry-run]

Why this is a separate script: editing these config files by hand breaks two
things — it clobbers the user's existing hooks, and running the skill a second
time appends the same hook again. This script solves both: it recognises its
own entries by the `.quality-hooks/quality_hook.py` signature in the command,
removes only those, and leaves everything else untouched.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

SIGNATURE = ".quality-hooks/quality_hook.py"
CLAUDE_MD_SIGNATURE = ".quality-hooks/claude_md_check.py"

TOOLS = {
    "claude-code": {
        "config": ".claude/settings.json",
        "project_var": "$CLAUDE_PROJECT_DIR",
        "write_matcher": "Edit|Write|MultiEdit|NotebookEdit",
        "shell_matcher": "Bash",
    },
    "codex": {
        "config": ".codex/hooks.json",
        "project_var": None,  # no documented constant → write an absolute path
        "write_matcher": "apply_patch|Edit|Write|Create|MultiEdit|ApplyPatch",
        "shell_matcher": "shell|Bash|Execute",
    },
    "factory-droid": {
        "config": ".factory/hooks.json",
        "project_var": "$FACTORY_PROJECT_DIR",
        "write_matcher": "Create|Edit|ApplyPatch",
        "shell_matcher": "Execute",
    },
}

TIMEOUTS = {"post-tool": 30, "stop": 600, "pre-tool": 10, "claude-md-check": 15}


def command_for(tool: str, root: Path, sub: str) -> str:
    """Build the quality_hook.py command. Absolute paths are mandatory — hooks run
    from a working directory that changes."""
    var = TOOLS[tool]["project_var"]
    base = f'"{var}"/{SIGNATURE}' if var else f'"{root / SIGNATURE}"'
    return f"{base} {sub}"


def claude_md_command_for(tool: str, root: Path, sub: str) -> str:
    """Build the claude_md_check.py command. It takes the project root as an
    explicit argument (rather than relying on cwd) so its git commands are
    correct regardless of where the hook runner happens to invoke it from."""
    var = TOOLS[tool]["project_var"]
    script = f'"{var}"/{CLAUDE_MD_SIGNATURE}' if var else f'"{root / CLAUDE_MD_SIGNATURE}"'
    root_arg = f'"{var}"' if var else f'"{root}"'
    return f"{script} {sub} {root_arg}"


def strip_ours(entries: list | None, signature: str = SIGNATURE) -> list:
    """Remove the entries matching `signature`, keeping everything else (the
    user's own hooks, and any entries from the *other* signature) intact."""
    kept = []
    for group in entries or []:
        if not isinstance(group, dict):
            kept.append(group)
            continue
        hooks = [
            h for h in (group.get("hooks") or [])
            if not (isinstance(h, dict) and signature in str(h.get("command", "")))
        ]
        if hooks:
            kept.append({**group, "hooks": hooks})
        elif not group.get("hooks"):
            kept.append(group)
    return kept


def install(root: Path, tool: str, events: list[str], dry: bool) -> dict:
    spec = TOOLS[tool]
    cfg_path = root / spec["config"]

    data: dict = {}
    if cfg_path.is_file():
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            return {"tool": tool, "ok": False,
                    "error": f"{cfg_path} is not valid JSON ({exc}). Fix it by hand, then retry."}
        if not isinstance(data, dict):
            return {"tool": tool, "ok": False, "error": f"{cfg_path} is not a JSON object."}

    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        hooks = {}

    plan: list[str] = []

    if "post-tool" in events:
        hooks["PostToolUse"] = strip_ours(hooks.get("PostToolUse")) + [{
            "matcher": spec["write_matcher"],
            "hooks": [{"type": "command",
                       "command": command_for(tool, root, "post-tool"),
                       "timeout": TIMEOUTS["post-tool"]}],
        }]
        plan.append("PostToolUse → fast format/lint (single file)")

    if "stop" in events:
        hooks["Stop"] = strip_ours(hooks.get("Stop")) + [{
            "hooks": [{"type": "command",
                       "command": command_for(tool, root, "stop"),
                       "timeout": TIMEOUTS["stop"]}],
        }]
        plan.append("Stop → lint/type/test/security gate (changed files)")

    if "pre-tool" in events:
        hooks["PreToolUse"] = strip_ours(hooks.get("PreToolUse")) + [{
            "matcher": f'{spec["shell_matcher"]}|{spec["write_matcher"]}',
            "hooks": [{"type": "command",
                       "command": command_for(tool, root, "pre-tool"),
                       "timeout": TIMEOUTS["pre-tool"]}],
        }]
        plan.append("PreToolUse → dangerous command / protected path barrier")

    if "claude-md-check" in events:
        hooks["SessionStart"] = strip_ours(hooks.get("SessionStart"), CLAUDE_MD_SIGNATURE) + [{
            "hooks": [{"type": "command",
                       "command": claude_md_command_for(tool, root, "session-start"),
                       "timeout": TIMEOUTS["claude-md-check"]}],
        }]
        hooks["Stop"] = strip_ours(hooks.get("Stop"), CLAUDE_MD_SIGNATURE) + [{
            "hooks": [{"type": "command",
                       "command": claude_md_command_for(tool, root, "stop"),
                       "timeout": TIMEOUTS["claude-md-check"]}],
        }]
        plan.append("SessionStart + Stop → once-a-day CLAUDE.md freshness review")

    data["hooks"] = hooks
    rendered = json.dumps(data, indent=2, ensure_ascii=False) + "\n"

    result = {"tool": tool, "ok": True, "config": str(cfg_path), "plan": plan}
    if dry:
        result["preview"] = rendered
        return result

    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    if cfg_path.is_file():
        backup = cfg_path.with_suffix(cfg_path.suffix + f".backup-{int(time.time())}")
        shutil.copy2(cfg_path, backup)
        result["backup"] = str(backup)
    cfg_path.write_text(rendered, encoding="utf-8")
    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--tool", required=True,
                    help="comma separated: claude-code,codex,factory-droid")
    ap.add_argument("--events", default="post-tool,stop,pre-tool")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    root = Path(a.root).expanduser().resolve()
    if not root.is_dir():
        print(json.dumps({"error": f"no such directory: {root}"}), file=sys.stderr)
        return 1

    events = [e.strip() for e in a.events.split(",") if e.strip()]
    unknown_ev = [e for e in events if e not in TIMEOUTS]
    if unknown_ev:
        print(json.dumps({"error": f"unknown event: {unknown_ev}"}), file=sys.stderr)
        return 1

    tools = [t.strip() for t in a.tool.split(",") if t.strip()]
    unknown = [t for t in tools if t not in TOOLS]
    if unknown:
        print(json.dumps({"error": f"unknown tool: {unknown}",
                          "supported": list(TOOLS)}), file=sys.stderr)
        return 1

    results = [install(root, t, events, a.dry_run) for t in tools]
    print(json.dumps({"root": str(root), "dry_run": a.dry_run,
                      "results": results}, indent=2, ensure_ascii=False))
    return 0 if all(r.get("ok") for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
