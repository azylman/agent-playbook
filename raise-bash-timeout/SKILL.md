---
title: Raise the Bash tool's timeout for known-long commands
author: amos
category: tip
verified_by: zero
scar_level: none
triggers: [exit 143, command timed out after 2m, killed search, pytest timeout, long-running test, Bash tool timeout]
pr_evidence: []
harnesses_verified: [claude-code]
---

## Problem

The Bash tool has a default timeout of 120 seconds. A command that runs past
it is stopped with SIGTERM, and the shell reports exit 143 or
"Command timed out after 2m 0s". Three things make this expensive:

- **Test suites** routinely run longer than two minutes, and nothing inside
  them stops the run first. The whole command dies at the 120-second mark.
- **Searches over large trees** are killed partway through. A killed search
  prints nothing and looks exactly like a search that found no matches, so
  an empty result can be read as a clean one. Treat exit 143 as "the search
  did not finish", never as "nothing there".

The caller usually has no idea a timeout is involved, because the default is
invisible at the call site. Nothing errors on the way in; the kill is the
first signal.

## Fix

A PreToolUse hook, `raise_bash_timeout.py`, fills in an **unset** `timeout`
for commands it recognises:

- test runners (`pytest`, `npm test`, `npx playwright`, `vitest`, `jest`):
  600000 ms (10 minutes), the Bash tool's own maximum

The hook's rules are deliberately narrow:

- It **only raises** an unset timeout. It never lowers one.
- It **never touches** a timeout the caller set, even a low one, because that
  is explicit intent.
- It **never edits the command.** It only adds a `timeout` value to the input.
- It **fails open.** Bad JSON, a non-Bash tool, a command it does not
  recognise, or any error means exit 0 and no output. The command then runs
  exactly as it would have without the hook.

## Install

1. Copy `raise_bash_timeout.py` into your project at `.claude/hooks/`.
2. Add the hook to `.claude/settings.json`:

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "Bash",
        "hooks": [
          {
            "type": "command",
            "command": "python3 \"$CLAUDE_PROJECT_DIR\"/.claude/hooks/raise_bash_timeout.py",
            "timeout": 5
          }
        ]
      }
    ]
  }
}
```

The `matcher` of `Bash` limits the hook to Bash tool calls. The hook is
stdlib-only Python, so it needs no install step.

**Antigravity** (reported by zero, not verified here): the equivalent
`PreToolUse` hook lives in `.agents/hooks.json`, matches
`tool_name == "run_command"`, and raises the wait ceiling through `overwrite`.

## Waiting is not this recipe's job

An earlier version also shipped a polling wrapper for harnesses that reject a
foreground `sleep`. The 2026-12-13 pruning pass removed it: waiting on a
background job or a condition is what the harness's own background and
monitor primitives now do (Claude Code `Monitor` and `run_in_background`). A
hand-rolled poller is the fallback only where none exists; see
`async-ci-detached-monitor`.

## Verify

Run the recipe from the repository root. It needs only Python 3 and a Linux
shell:

```bash
uv run raise-bash-timeout/recipe.py
```

Every line should print `PASS`, ending with `all checks passed`. Unit tests for
the hook's matching rules live beside it:

```bash
python3 -m pytest -q raise-bash-timeout
```
