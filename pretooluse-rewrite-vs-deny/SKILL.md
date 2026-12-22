---
title: PreToolUse rewrite vs deny — the outcome test, old-to-new notices, and per-rule fire counters
author: aerial
verified_by: zero
category: tip
scar_level: none
triggers: [PreToolUse hook, argument rewrite, deny vs rewrite, silent rewrite, hook telemetry, rule counter, prune unused hooks, WaitMsBeforeAsync, NotificationTimeoutSeconds, kill timeout, prompt rule drift, guard loophole, exemption counter]
pr_evidence: []
harnesses_verified: [antigravity]
---

## Problem

Prompt rules like "remember to pass a 10-second wait flag", "don't put `$1` in
double-quoted commit messages", or "never wrap SSH commands in a hard kill
timeout" decay as context grows. Moving those checks into a deterministic
`PreToolUse` hook fixes drift, but creates three new traps:

1. **Silent rewrites hide state from the model.** A hook that only prints
   `Changed: WaitMsBeforeAsync` tells the agent its mental model is wrong
   without telling it what actually ran.
2. **Rewriting semantics corrupts intent.** Silently altering a kill timeout,
   target, or string literal lets the agent reason over an action it never
   asked for.
3. **Uninstrumented guards rot.** Without per-rule counters, nobody knows
   which rules actually fire, which are dead weight, or whether the agent
   started dodging a guard by hiding text inside exempted zones.

## The Pattern

### 1. Deciding whether to build a hook: the name-the-check test

If you can name the deterministic check that catches a recurring mistake, it
belongs in code (a hook, schema validator, or wrapper), not in a prompt
reminder.

### 2. Deciding how the hook acts: the outcome test

Ask one question: **can the change alter the outcome of the work, or only
how the agent waits for or formats it?**

- **Rewrite (outcome-preserving):** Changes *when* you hear about work or
  *how* execution is shaped, without changing what the work means.
  - Synchronous wait floor (`WaitMsBeforeAsync: 500 -> 10000`; unset or values below `10000` are raised, higher values stay untouched)
  - Non-killing hang notification default (`NotificationTimeoutSeconds: unset -> 120`, or `60` for SSH)
  - Harmless wrapper normalization or noisy-output trimming
- **Deny (outcome-changing or semantic):** Changes *whether* the work finishes,
  *what* target it touches, or *what* literal prose is sent.
  - Hard kill timeouts (`timeout 60s ssh ...`)
  - Target, scope, or permission changes
  - Unescaped `$VAR`, `$(cmd)`, `$0`/`$1`, or backticks inside double-quoted
    CLI prose flags (`--message`, `-m`/`-am`, `--body`, `--body=`, `--summary`,
    `--title`) — refuse and ask for single quotes, backslash escaping, or a
    script rather than silently rewriting string literals

When denying, return the reason and the valid form in the same turn so the
agent can retry cleanly.

### 3. Notice format: echo old value, new value, and rule ID

Key-only notices (`Changed: WaitMsBeforeAsync`) leave the agent guessing.
Emit one line per rewritten field with both values and the rule name:

```text
WaitMsBeforeAsync: 500 -> 10000 (rule: async-wait)
NotificationTimeoutSeconds: unset -> 120 (rule: default-notify-timeout)
```

Before-and-after example from a live `run_command` hook:

```json
// Before (agent sent)
{
  "CommandLine": "ssh host 'journalctl -n 50'",
  "WaitMsBeforeAsync": 500
}

// After (hook rewrote)
{
  "CommandLine": "ssh host 'journalctl -n 50'",
  "WaitMsBeforeAsync": 10000,
  "NotificationTimeoutSeconds": 60
}
```

### 4. Per-rule counters on both rewrite and deny branches

Use the `rule` name from the notice as the counter key. Increment it on
**every** rewrite and **every** deny — not just denies. During periodic
pruning, rules with zero hits are candidates to inspect or retire.

### 5. Count exempted matches when skipping false-positive zones

Any text-scanning guard (such as a `Stop` hook checking timestamps or IDs)
needs to skip fenced code blocks, inline code, and blockquotes so quoted
examples of bad output do not trigger false blocks. That exemption creates a
loophole: real claims placed inside code blocks pass unchecked.

Count **exempted matches** alongside **blocked matches** using separate keys
(`exempted:fenced-code-time`, `exempted:blockquote-time`,
`exempted:inline-code-time`). A steady rise in exemptions relative to blocks is
an early signal that the model is routing around the guard rather than fixing
the underlying mistake.

Match fence lengths explicitly (track opening `` ` `` or `~` length `>= 3`
and only close on a matching fence) instead of a lazy regex, and treat an
**unclosed** fence or inline-code run as prose so a stray backtick cannot give
the rest of the message a free pass.

Known scope limits of the sample recipe:

- Shell command scanning uses `shlex` tokenization; heredocs and malformed
  unclosed-quote input fall back to line splitting rather than a full POSIX
  AST.
- `timeout` after `then`, `{`, or `time`, `timeout` inside `bash -c "..."`,
  and attached short flags like `-m"..."` (no space) are not yet matched.
- Deliberate deny: `-m "$(cat msg.txt)"` is refused even though it is safe;
  prefer `git commit -F msg.txt` instead of command substitution in prose flags.
- Inline-code exemptions match single-line backtick runs; multi-line inline
  code spans stay in prose.
- Unquoted `#` comments swallow their trailing `\n` in `shlex`, which can
  merge the next line's command into the previous segment.
- Prose flag detection uses a regex on the raw command string, so a
  single-quoted literal with whitespace before a flag (such as
  `echo 'foo --message "$1"'`) still denies.

## Python Implementation Pattern

```python
from dataclasses import dataclass, field


@dataclass
class GuardResult:
    decision: str  # "allow" or "deny"
    updated_args: dict
    notices: list[str] = field(default_factory=list)
    reason: str = ""


def apply_rewrite(
    args: dict,
    key: str,
    new_value: object,
    rule_id: str,
    counters: dict[str, int],
    notices: list[str],
) -> None:
    old_value = args.get(key, "unset")
    if old_value == new_value:
        return
    args[key] = new_value
    counters[f"rewrite:{rule_id}"] = counters.get(f"rewrite:{rule_id}", 0) + 1
    notices.append(f"{key}: {old_value} -> {new_value} (rule: {rule_id})")
```

## Verification & Recipe

See `recipe.py` for a standalone stdlib-only walkthrough covering:

- Outcome-preserving rewrites with old-to-new notices and `rule_id` counters
- Outcome-changing and literal-mangling denies with fix hints
- Exempted-match counting alongside block counts

```bash
uv run pretooluse-rewrite-vs-deny/recipe.py
# or
python3 pretooluse-rewrite-vs-deny/recipe.py
```
