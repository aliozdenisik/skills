# CLI Tools: Hook Config Schemas

Three supported tools: **Claude Code**, **Codex CLI**, **Factory Droid**. All three share the same de-facto standard — Claude Code's hook JSON schema. As a result the hook *scripts* run unchanged on all three; only the config file path, the environment variable name and the tool names differ.

## Quick comparison

| | Claude Code | Codex CLI | Factory Droid |
|---|---|---|---|
| Project config | `.claude/settings.json` (`hooks` key) | `.codex/hooks.json` | `.factory/hooks.json` |
| User config | `~/.claude/settings.json` | `~/.codex/hooks.json` | `~/.factory/hooks.json` |
| Project-root env var | `$CLAUDE_PROJECT_DIR` | (none documented — read the `cwd` field from the stdin JSON) | `$FACTORY_PROJECT_DIR` |
| Event names | `PreToolUse` `PostToolUse` `Stop` `SubagentStop` `UserPromptSubmit` `SessionStart` `SessionEnd` `PreCompact` `Notification` | Same | Same |
| File-writing tool names | `Write` `Edit` `MultiEdit` `NotebookEdit` | `apply_patch` (plus writes via shell) | `Create` `Edit` `ApplyPatch` |
| Shell tool name | `Bash` | `shell` | `Execute` |
| Input | stdin JSON | stdin JSON | stdin JSON |
| Blocking | exit 2 → stderr goes to the agent | exit 2 → stderr goes to the agent | exit 2 → stderr goes to the agent |
| Trust flow | `/hooks` menu, snapshot at session start | requires `/hooks` trust review | `/hooks` menu, snapshot at session start |

> **The tool-name trap:** tool names differ across the three tools and change over time. **Writing a narrow list into the matcher is fragile.** Instead, use a broad matcher (`*`, or `Edit|Write|Create|MultiEdit|ApplyPatch|apply_patch`) and **extract the file path inside the script from the stdin JSON**; if no path is found, exit quietly. This design lets one script work on all three tools. `assets/quality_hook.py` does exactly this.

---

## Common structure

```json
{
  "hooks": {
    "PostToolUse": [
      {
        "matcher": "Edit|Write|Create|MultiEdit|ApplyPatch|apply_patch",
        "hooks": [
          { "type": "command", "command": "<absolute-path> post-tool", "timeout": 30 }
        ]
      }
    ],
    "Stop": [
      {
        "hooks": [
          { "type": "command", "command": "<absolute-path> stop", "timeout": 300 }
        ]
      }
    ]
  }
}
```

- `matcher` is only meaningful for `PreToolUse` and `PostToolUse`; omit it for other events.
- `matcher` supports regex and is **case-sensitive**.
- `type` is currently only `"command"`.
- `timeout` is in seconds and optional. Default 60s.
- **Use absolute paths.** Hooks execute from the agent's current working directory, which can change. A relative path like `./script.sh` breaks silently.

### Exit-code semantics (identical across all three)

| Code | Meaning |
|---|---|
| 0 | Success. stdout is visible to the user in transcript mode; the agent doesn't see it. (Exception: for `UserPromptSubmit` and `SessionStart`, stdout is injected into context.) |
| 2 | Blocking error. **stderr is fed to the agent.** In `PreToolUse` it cancels the tool call; in `Stop` it prevents the agent from stopping. |
| other | Non-blocking error. stderr is shown to the user and execution continues. |

### Infinite-loop protection

If the `Stop` hook blocks with exit 2, the agent continues — and when it finishes, the Stop hook fires again. `stop_hook_active` in the stdin JSON tells you whether you're already inside a blocked chain, but it's a bool, not a count, so checking it alone gives you exactly one fix attempt before giving up:

```python
if payload.get("stop_hook_active"):
    sys.exit(0)   # already blocked once; don't block again
```

The bundled script instead allows a bounded number of fix attempts (`STOP_MAX_BLOCKS`, default 3) by keeping a small counter file next to the config (`.quality-hooks/.stop_block_count`):

```python
if not payload.get("stop_hook_active"):
    clear_stop_block_count()   # fresh finish attempt, not a continuation — reset

...
attempt = read_stop_block_count() + 1
if attempt > STOP_MAX_BLOCKS:
    clear_stop_block_count()
    sys.exit(0)                # give up; git-side hooks are still the real gate
write_stop_block_count(attempt)
sys.exit(2)                    # block again, N of STOP_MAX_BLOCKS
```

Skipping loop protection entirely puts the agent in an endless fix loop. Add the counter file to `.gitignore` — it's local, ephemeral state, not something to commit.

---

## Claude Code

Config: the `hooks` key inside `.claude/settings.json` (there is no separate `hooks.json`).

```json
{
  "hooks": {
    "PostToolUse": [
      {
        "matcher": "Edit|Write|MultiEdit|NotebookEdit",
        "hooks": [
          {
            "type": "command",
            "command": "\"$CLAUDE_PROJECT_DIR\"/.quality-hooks/quality_hook.py post-tool",
            "timeout": 30
          }
        ]
      }
    ]
  }
}
```

- Project root: `$CLAUDE_PROJECT_DIR`.
- `settings.local.json` is personal (not committed); `settings.json` is shared.
- Hook changes don't apply mid-session automatically; the `/hooks` menu asks for confirmation.
- Docs: https://code.claude.com/docs/en/hooks

## Codex CLI

Config: `.codex/hooks.json` (project), `~/.codex/hooks.json` (user).

- Uses the same `PreToolUse`/`PostToolUse`/`Stop`/`SessionStart`/`SessionEnd` event names and stdin-JSON shape.
- `PreToolUse` can intercept shell commands, file edits made through `apply_patch`, MCP tool calls and other local function tools; it does not cover hosted tools such as `WebSearch`.
- In the `Stop` hook, `decision: "block"` resumes the agent with a new continuation prompt.
- `SessionEnd` is advisory — it cannot block.
- Hooks are subject to a trust review: they don't run until approved via `/hooks`. **Remind the user of this after installation.**
- There's no documented constant for the project root; have the script use the `cwd` field from the stdin JSON or its own file location.
- Docs: https://developers.openai.com/codex/hooks

## Factory Droid

Config: `.factory/hooks.json` (project), `~/.factory/hooks.json` (user). If `hooks.json` is absent, Droid falls back to the `hooks` key in `settings.json`.

```json
{
  "hooks": {
    "PostToolUse": [
      {
        "matcher": "Create|Edit|ApplyPatch",
        "hooks": [
          {
            "type": "command",
            "command": "\"$FACTORY_PROJECT_DIR\"/.quality-hooks/quality_hook.py post-tool",
            "timeout": 30
          }
        ]
      }
    ]
  }
}
```

- Project root: `$FACTORY_PROJECT_DIR` (only defined when Droid spawns the hook).
- Tool names: `Create`, `Edit`, `ApplyPatch`, `Read`, `Grep`, `Glob`, `Execute`, `FetchUrl`, `WebSearch`, `Task`.
- The legacy `.factory/hooks/hooks.json` path still works but gets migrated to `hooks.json` on the next save. **Use `.factory/hooks.json` for new installs.**
- Org-managed policy hooks (`allowManagedHooksOnly: true`) can disable project hooks entirely. If your hooks don't show up after install, check this.
- Default timeout is 60s; all matching hooks run **in parallel** — which is why the one-script-per-event rule applies.
- Docs: https://docs.factory.ai/reference/hooks-reference

---

## Post-install verification

The same three steps for every tool:

1. **Is the config valid:** `python3 -c "import json;json.load(open('<config>'))"`
2. **Does the script run standalone:**
   ```bash
   echo '{"tool_name":"Edit","tool_input":{"file_path":"'"$PWD"'/example.py"},"cwd":"'"$PWD"'"}' \
     | .quality-hooks/quality_hook.py post-tool ; echo "exit=$?"
   ```
3. **Does the tool see the hook:** run `/hooks` in the relevant CLI and confirm it appears in the list. On Codex you additionally have to grant trust.

## The Git hook layer (tool-independent)

CLI-tool hooks are not a guarantee — the user can disable them, use a different tool, or interrupt the session with CTRL+C. The mandatory gates belong on the Git side:

```bash
pre-commit install                          # pre-commit stage
pre-commit install --hook-type pre-push     # pre-push stage
```

A single `.pre-commit-config.yaml` manages both stages; `stages: [pre-push]` moves the heavy hooks to push time.
