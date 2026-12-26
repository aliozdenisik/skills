#!/usr/bin/env python3
"""SessionStart / Stop hook pair: nudge a CLAUDE.md freshness review once a day,
the first time a session finishes work after new changes have landed.

Usage:
    claude_md_check.py session-start <project_root>
    claude_md_check.py stop <project_root>

Cadence: SessionStart marks the day as "due" the first time it sees a new
calendar date. Stop consumes that marker on its first firing (any session,
that day) and only speaks up if the repo actually changed since the last
check -- otherwise the day is marked checked and it stays silent, including
for every other session that finishes later the same day.

State lives in <project_root>/.quality-hooks/.claude_md_check_state.json
-- add it to .gitignore, same as the other .quality-hooks state files.
"""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import date
from pathlib import Path

STATE_FILE = ".quality-hooks/.claude_md_check_state.json"
DUE_MARKER = ".quality-hooks/.claude_md_due"

# Most changes do NOT belong in CLAUDE.md -- this repo (like most repos this
# skill sets up) already has a real home for most content: ADRs/decision
# docs, per-area docs, an issue tracker. CLAUDE.md is the index, not the
# archive. The three-part gate below is what keeps this hook from turning
# into a bot that pads CLAUDE.md with everything that happened that day.
REASON = (
    "Daily CLAUDE.md freshness check. Most changes do NOT need a CLAUDE.md edit -- "
    "route content to its real home first (an ADR/decision doc, a per-area doc, an "
    "issue-tracker entry, whatever this repo already uses for that kind of thing) "
    "and only fall back to CLAUDE.md when none of those fit. Apply this gate to what "
    "changed since the last check (the git log below) and to anything decided in "
    "conversation but not yet written down anywhere:\n"
    "1. Does a specific existing document already own this kind of content (a "
    "decision, a working-area fact, a ticket)? If yes, propose an edit to THAT "
    "document instead and stop -- no CLAUDE.md edit.\n"
    "2. If it's genuinely new content with no existing home, does CLAUDE.md already "
    "point a future agent to the right place well enough (e.g. \"this folder holds "
    "X kind of doc\")? If yes, stop -- no CLAUDE.md edit needed either.\n"
    "3. CLAUDE.md itself only needs an edit when a mandatory/binding rule changed, a "
    "brand-new category of document was created that nothing already points to, or a "
    "fact CLAUDE.md states directly (a status line, a build stage, a "
    "completed/blocked flag) is now stale.\n"
    "If (3) applies, draft the exact edit and ask the user for approval before "
    "applying it with Edit -- never apply it silently. If nothing qualifies, briefly "
    "tell the user no CLAUDE.md update is needed today."
)


def git(*args: str, cwd: Path) -> str:
    try:
        return subprocess.run(
            ["git", *args], cwd=cwd, capture_output=True, text=True, check=True
        ).stdout.strip()
    except Exception:
        return ""


def load_state(path: Path) -> dict:
    if path.is_file():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return {}


def cmd_session_start(root: Path) -> int:
    state = load_state(root / STATE_FILE)
    if state.get("last_checked_date") != date.today().isoformat():
        marker = root / DUE_MARKER
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.touch()
    return 0


def cmd_stop(root: Path) -> int:
    due = root / DUE_MARKER
    if not due.is_file():
        return 0
    due.unlink()  # consume -- at most one review prompt per day, across all sessions

    state_path = root / STATE_FILE
    state = load_state(state_path)
    last_sha = state.get("last_checked_sha", "")
    cur_sha = git("rev-parse", "HEAD", cwd=root)
    dirty = git("status", "--porcelain", cwd=root)
    log = git("log", "--oneline", f"{last_sha}..HEAD", cwd=root) if last_sha else ""

    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(
        json.dumps({"last_checked_date": date.today().isoformat(), "last_checked_sha": cur_sha}, indent=2),
        encoding="utf-8",
    )

    if cur_sha == last_sha and not dirty:
        return 0  # nothing changed since the last check -- stay silent

    reason = REASON
    if log:
        reason += "\n\nCommits since the last check:\n" + log
    if dirty:
        reason += "\n\nUncommitted changes are also present in the working tree."

    print(json.dumps({"decision": "block", "reason": reason}))
    return 0


def main() -> int:
    if len(sys.argv) != 3 or sys.argv[1] not in ("session-start", "stop"):
        print("usage: claude_md_check.py session-start|stop <project_root>", file=sys.stderr)
        return 1
    root = Path(sys.argv[2])
    if sys.argv[1] == "session-start":
        return cmd_session_start(root)
    return cmd_stop(root)


if __name__ == "__main__":
    sys.exit(main())
