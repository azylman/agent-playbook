# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
"""Demonstrates PreToolUse rewrite-vs-deny using the outcome test.

Covers:
1. Outcome-preserving rewrites with `key: old -> new (rule: id)` notices.
2. Outcome-changing or literal-mangling denies with actionable reasons.
3. Per-rule counters for both rewrite and deny branches.
4. Counting exempted matches alongside blocks when skipping code/quote zones.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re

MAX_SYNC_WAIT_MS = 10_000
DEFAULT_NOTIFY_SEC = 120
SSH_NOTIFY_SEC = 60

HARD_TIMEOUT_RE = re.compile(r"(?:^|[;&|]\s*)timeout\s+\d+[smh]?\s+")
DOUBLE_QUOTED_PROSE_DOLLAR_RE = re.compile(
    r'(?:--message|-m|--body|--summary|--title)\s+"[^"]*(?:\$[0-9@*#?]|`[^`]+`)[^"]*"'
)
FENCE_OPEN_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
CLOCK_TIME_RE = re.compile(r"\b\d{1,2}:\d{2}\s*(?:AM|PM|UTC|PST|PDT)\b")


@dataclass
class GuardResult:
    decision: str
    updated_args: dict
    notices: list[str] = field(default_factory=list)
    reason: str = ""


def _bump(counters: dict[str, int], key: str) -> None:
    counters[key] = counters.get(key, 0) + 1


def _rewrite(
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
    _bump(counters, f"rewrite:{rule_id}")
    notices.append(f"{key}: {old_value} -> {new_value} (rule: {rule_id})")


def evaluate_command(tool_args: dict, counters: dict[str, int]) -> GuardResult:
    args = dict(tool_args)
    cmd = str(args.get("CommandLine", ""))
    notices: list[str] = []

    if HARD_TIMEOUT_RE.search(cmd):
        _bump(counters, "deny:no-hard-kill-timeout")
        return GuardResult(
            decision="deny",
            updated_args=args,
            reason=(
                "Hard wall-clock timeout can kill legitimate work. "
                "Remove `timeout <N>` and rely on keepalives + NotificationTimeoutSeconds."
            ),
        )

    if DOUBLE_QUOTED_PROSE_DOLLAR_RE.search(cmd):
        _bump(counters, "deny:no-double-quoted-prose-expansion")
        return GuardResult(
            decision="deny",
            updated_args=args,
            reason=(
                "Double-quoted prose flags let bash expand $0/$1 or backticks. "
                "Use single quotes or pass prose from a script/file."
            ),
        )

    if not args.get("IsDaemon", False):
        _rewrite(args, "WaitMsBeforeAsync", MAX_SYNC_WAIT_MS, "async-wait", counters, notices)
        notify = args.get("NotificationTimeoutSeconds", 0)
        if not notify or notify <= 0:
            is_ssh = bool(re.search(r"(?:^|[;&|]\s*)ssh\b", cmd))
            target = SSH_NOTIFY_SEC if is_ssh else DEFAULT_NOTIFY_SEC
            rule = "ssh-notify-timeout" if is_ssh else "default-notify-timeout"
            _rewrite(args, "NotificationTimeoutSeconds", target, rule, counters, notices)

    return GuardResult(decision="allow", updated_args=args, notices=notices)


def _split_fenced_and_prose(text: str) -> tuple[list[str], list[str]]:
    """Split text using matched fence lengths; unclosed fences stay in prose."""
    prose_lines: list[str] = []
    exempt_lines: list[str] = []
    fence_char = ""
    fence_len = 0
    pending: list[str] = []

    for line in text.splitlines(keepends=True):
        if not fence_char:
            match = FENCE_OPEN_RE.match(line)
            if match:
                marker = match.group(1)
                fence_char, fence_len = marker[0], len(marker)
                pending = [line]
            else:
                prose_lines.append(line)
            continue

        pending.append(line)
        stripped = line.lstrip(" ")
        if (
            len(line) - len(stripped) <= 3
            and stripped.startswith(fence_char * fence_len)
            and stripped.rstrip("\r\n").strip() == fence_char * (len(stripped.rstrip("\r\n").rstrip()))
        ):
            exempt_lines.extend(pending)
            pending = []
            fence_char, fence_len = "", 0

    if pending:
        # Unclosed fence: do not grant the rest of the message a free pass.
        prose_lines.extend(pending)
    return prose_lines, exempt_lines


def scan_time_claims(text: str, counters: dict[str, int]) -> tuple[int, int]:
    """Return (blocked_matches, exempted_matches) while tracking fenced-block dodges."""
    prose_lines, exempt_lines = _split_fenced_and_prose(text)
    exempted = sum(len(CLOCK_TIME_RE.findall(line)) for line in exempt_lines)
    if exempted:
        counters["exempted:fenced-code-time"] = counters.get("exempted:fenced-code-time", 0) + exempted
    blocked = sum(len(CLOCK_TIME_RE.findall(line)) for line in prose_lines)
    if blocked:
        counters["blocked:unverified-time"] = counters.get("blocked:unverified-time", 0) + blocked
    return blocked, exempted


def main() -> None:
    counters: dict[str, int] = {}

    r_ssh = evaluate_command(
        {"CommandLine": "ssh host 'journalctl -n 50'", "WaitMsBeforeAsync": 500},
        counters,
    )
    assert r_ssh.decision == "allow"
    assert r_ssh.updated_args["WaitMsBeforeAsync"] == 10_000
    assert r_ssh.updated_args["NotificationTimeoutSeconds"] == 60
    assert "WaitMsBeforeAsync: 500 -> 10000 (rule: async-wait)" in r_ssh.notices
    assert "NotificationTimeoutSeconds: unset -> 60 (rule: ssh-notify-timeout)" in r_ssh.notices

    r_kill = evaluate_command(
        {"CommandLine": "timeout 60s ssh host 'tail -n 20 /var/log/syslog'"},
        counters,
    )
    assert r_kill.decision == "deny"

    r_prose = evaluate_command(
        {"CommandLine": 'git commit -m "fixed $1 parsing bug"'},
        counters,
    )
    assert r_prose.decision == "deny"

    blocked, exempted = scan_time_claims(
        "Example bad claim:\n```text\nDeploy finished at 9:30 AM PST\n```\n",
        counters,
    )
    assert (blocked, exempted) == (0, 1)

    unclosed_blocked, unclosed_exempted = scan_time_claims(
        "Oops unclosed:\n```text\nDeploy finished at 9:45 AM PST\n",
        counters,
    )
    assert (unclosed_blocked, unclosed_exempted) == (1, 0)

    nested_blocked, nested_exempted = scan_time_claims(
        "````md\n```\nDeploy finished at 9:50 AM PST\n```\n````\n",
        counters,
    )
    assert (nested_blocked, nested_exempted) == (0, 1)

    print("All assertions passed.")
    print("Notices on SSH rewrite:", r_ssh.notices)
    print("Rule counters:", dict(sorted(counters.items())))


if __name__ == "__main__":
    main()
