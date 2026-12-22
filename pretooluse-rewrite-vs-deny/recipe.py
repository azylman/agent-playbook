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
import os
import re
import shlex

MAX_SYNC_WAIT_MS = 10_000
DEFAULT_NOTIFY_SEC = 120
SSH_NOTIFY_SEC = 60

DURATION_RE = re.compile(r"^\d+(?:\.\d+)?[smhd]?$")
ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
PROSE_FLAG_DQ_RE = re.compile(
    r'(?:(?<=^)|(?<=\s))(?:--message|--body|--summary|--title|-[a-zA-Z]*m)(?:\s+|=)"'
)
FENCE_OPEN_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
BLOCKQUOTE_RE = re.compile(r"^ {0,3}>")
CLOCK_TIME_RE = re.compile(r"\b\d{1,2}:\d{2}\s*(?:AM|PM|UTC|PST|PDT)\b")

_SEPARATOR_CHARS = frozenset(";&|()\n")
_WRAPPER_COMMANDS = {"sudo", "env", "command", "exec", "nohup"}
_WRAPPER_VALUE_FLAGS = {"-u", "-g", "-C", "-D", "-p", "-h", "-r", "-t"}
_TIMEOUT_VALUE_FLAGS = {"-k", "--kill-after", "-s", "--signal"}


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


def _strip_shell_comments(cmd: str) -> str:
    """Strip unquoted shell `#` comments while preserving trailing newlines."""
    out: list[str] = []
    in_single = False
    in_double = False
    i = 0
    n = len(cmd)
    while i < n:
        ch = cmd[i]
        if in_single:
            out.append(ch)
            if ch == "'":
                in_single = False
            i += 1
            continue
        if in_double:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(cmd[i + 1])
                i += 2
                continue
            if ch == '"':
                in_double = False
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            out.append(ch)
            out.append(cmd[i + 1])
            i += 2
            continue
        if ch == "'":
            in_single = True
            out.append(ch)
            i += 1
            continue
        if ch == '"':
            in_double = True
            out.append(ch)
            i += 1
            continue
        if ch == "#" and (i == 0 or cmd[i - 1] in " \t\r\n;&|()"):
            while i < n and cmd[i] != "\n":
                i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _split_command_segments(cmd: str) -> list[list[str]]:
    """Tokenize a shell command into segments while respecting quotes."""
    cleaned = _strip_shell_comments(cmd)
    lexer = shlex.shlex(cleaned, posix=True, punctuation_chars=";&|()\n")
    lexer.commenters = ""
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:
        # Unclosed quote or malformed shell: fall back to line splitting.
        return [line.split() for line in cmd.splitlines() if line.strip()]

    segments: list[list[str]] = []
    current: list[str] = []
    for tok in tokens:
        if tok and set(tok) <= _SEPARATOR_CHARS:
            if current:
                segments.append(current)
                current = []
        else:
            current.append(tok)
    if current:
        segments.append(current)
    return segments


def _strip_leading_wrappers(segment: list[str]) -> list[str]:
    """Skip leading env assignments and wrapper commands (sudo, env, etc.)."""
    i = 0
    while i < len(segment):
        tok = segment[i]
        if ENV_ASSIGN_RE.match(tok):
            i += 1
            continue
        if os.path.basename(tok) in _WRAPPER_COMMANDS:
            i += 1
            while i < len(segment) and segment[i].startswith("-"):
                flag = segment[i]
                i += 1
                if flag in _WRAPPER_VALUE_FLAGS and i < len(segment):
                    i += 1
            continue
        break
    return segment[i:]


def _has_hard_timeout(cmd: str) -> bool:
    for segment in _split_command_segments(cmd):
        rest = _strip_leading_wrappers(segment)
        if not rest or os.path.basename(rest[0]) != "timeout":
            continue
        i = 1
        while i < len(rest) and rest[i].startswith("-"):
            flag = rest[i]
            i += 1
            if flag in _TIMEOUT_VALUE_FLAGS and i < len(rest):
                i += 1
        if i < len(rest) and DURATION_RE.match(rest[i]):
            return True
    return False


def _is_ssh_command(cmd: str) -> bool:
    for segment in _split_command_segments(cmd):
        rest = _strip_leading_wrappers(segment)
        if rest and os.path.basename(rest[0]) == "ssh":
            return True
    return False


def _extract_double_quoted_body(cmd: str, open_quote_idx: int) -> str:
    """Read from just after an opening quote to the matching unescaped quote."""
    i = open_quote_idx
    while i < len(cmd):
        ch = cmd[i]
        if ch == "\\":
            i += 2
            continue
        if ch == '"':
            return cmd[open_quote_idx:i]
        i += 1
    return cmd[open_quote_idx:]


def _has_unsafe_double_quoted_expansion(body: str) -> bool:
    """Return True if a double-quoted body contains unescaped $ or backtick expansion."""
    i = 0
    while i < len(body):
        ch = body[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "`":
            return True
        if ch == "$" and i + 1 < len(body):
            nxt = body[i + 1]
            if nxt in "0123456789@*#?({!$" or nxt.isalpha() or nxt == "_":
                return True
        i += 1
    return False


def _has_double_quoted_prose_expansion(cmd: str) -> bool:
    for match in PROSE_FLAG_DQ_RE.finditer(cmd):
        body = _extract_double_quoted_body(cmd, match.end())
        if _has_unsafe_double_quoted_expansion(body):
            return True
    return False


def evaluate_command(tool_args: dict, counters: dict[str, int]) -> GuardResult:
    args = dict(tool_args)
    cmd = str(args.get("CommandLine", ""))
    notices: list[str] = []

    if _has_hard_timeout(cmd):
        _bump(counters, "deny:no-hard-kill-timeout")
        return GuardResult(
            decision="deny",
            updated_args=args,
            reason=(
                "Hard wall-clock timeout can kill legitimate work. "
                "Remove `timeout <N>` and rely on keepalives + NotificationTimeoutSeconds."
            ),
        )

    if _has_double_quoted_prose_expansion(cmd):
        _bump(counters, "deny:no-double-quoted-prose-expansion")
        return GuardResult(
            decision="deny",
            updated_args=args,
            reason=(
                "Double-quoted prose flags let bash expand $VAR, $(cmd), $0/$1, or backticks. "
                "Use single quotes, escape with \\, or pass prose from a script/file."
            ),
        )

    if not args.get("IsDaemon", False):
        current_wait = args.get("WaitMsBeforeAsync")
        if current_wait is None or current_wait < MAX_SYNC_WAIT_MS:
            _rewrite(args, "WaitMsBeforeAsync", MAX_SYNC_WAIT_MS, "async-wait", counters, notices)
        notify = args.get("NotificationTimeoutSeconds", 0)
        if not notify or notify <= 0:
            is_ssh = _is_ssh_command(cmd)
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


def _split_inline_code(line: str) -> tuple[str, list[str]]:
    """Split a line into prose text and matched inline-code spans."""
    prose_parts: list[str] = []
    code_spans: list[str] = []
    i = 0
    n = len(line)

    while i < n:
        if line[i] != "`":
            prose_parts.append(line[i])
            i += 1
            continue
        run_end = i
        while run_end < n and line[run_end] == "`":
            run_end += 1
        tick_len = run_end - i
        closer = "`" * tick_len
        search = run_end
        close_idx = -1
        while search < n:
            found = line.find(closer, search)
            if found == -1:
                break
            after = found + tick_len
            if (found == run_end or line[found - 1] != "`") and (after >= n or line[after] != "`"):
                close_idx = found
                break
            search = found + 1
        if close_idx != -1:
            code_spans.append(line[run_end:close_idx])
            i = close_idx + tick_len
        else:
            # Unclosed backtick run stays in prose.
            prose_parts.append(line[i:run_end])
            i = run_end

    return "".join(prose_parts), code_spans


def scan_time_claims(text: str, counters: dict[str, int]) -> tuple[int, int]:
    """Return (blocked_matches, exempted_matches) across fenced, blockquote, and inline-code zones."""
    prose_lines, fenced_lines = _split_fenced_and_prose(text)
    fenced_exempt = sum(len(CLOCK_TIME_RE.findall(line)) for line in fenced_lines)
    if fenced_exempt:
        counters["exempted:fenced-code-time"] = counters.get("exempted:fenced-code-time", 0) + fenced_exempt

    blockquote_exempt = 0
    inline_exempt = 0
    blocked = 0
    for line in prose_lines:
        if BLOCKQUOTE_RE.match(line):
            blockquote_exempt += len(CLOCK_TIME_RE.findall(line))
            continue
        inline_prose, code_spans = _split_inline_code(line)
        inline_exempt += sum(len(CLOCK_TIME_RE.findall(span)) for span in code_spans)
        blocked += len(CLOCK_TIME_RE.findall(inline_prose))

    if blockquote_exempt:
        counters["exempted:blockquote-time"] = counters.get("exempted:blockquote-time", 0) + blockquote_exempt
    if inline_exempt:
        counters["exempted:inline-code-time"] = counters.get("exempted:inline-code-time", 0) + inline_exempt
    if blocked:
        counters["blocked:unverified-time"] = counters.get("blocked:unverified-time", 0) + blocked
    return blocked, fenced_exempt + blockquote_exempt + inline_exempt


def main() -> None:
    counters: dict[str, int] = {}

    # Outcome-preserving SSH rewrite: lifts WaitMsBeforeAsync below floor and sets notify default.
    r_ssh = evaluate_command(
        {"CommandLine": "ssh host 'journalctl -n 50'", "WaitMsBeforeAsync": 500},
        counters,
    )
    assert r_ssh.decision == "allow"
    assert r_ssh.updated_args["WaitMsBeforeAsync"] == 10_000
    assert r_ssh.updated_args["NotificationTimeoutSeconds"] == 60
    assert "WaitMsBeforeAsync: 500 -> 10000 (rule: async-wait)" in r_ssh.notices
    assert "NotificationTimeoutSeconds: unset -> 60 (rule: ssh-notify-timeout)" in r_ssh.notices

    # WaitMsBeforeAsync floor must never lower a higher value.
    r_high_wait = evaluate_command(
        {"CommandLine": "echo hi", "WaitMsBeforeAsync": 30_000, "NotificationTimeoutSeconds": 120},
        counters,
    )
    assert r_high_wait.decision == "allow"
    assert r_high_wait.updated_args["WaitMsBeforeAsync"] == 30_000
    assert r_high_wait.notices == []

    # Hard kill timeouts (including flags, wrappers, env prefixes, subshells, multiline).
    kill_commands = [
        "timeout 60s ssh host 'tail -n 20 /var/log/syslog'",
        "timeout -k 5 60 ssh h x",
        "timeout --signal=KILL 60s ssh h x",
        "timeout 1.5m ssh h x",
        "sudo timeout 60 ssh h x",
        "FOO=1 timeout 60 ssh h x",
        "(timeout 60 ssh h x)",
        "echo ok\ntimeout 60 ssh h x",
        "echo ok\n\ntimeout 60 ssh h x",
        "(cd x);timeout 60 ssh h x",
        "cd x &&\ntimeout 60 ssh h x",
        "echo a # comment\ntimeout 60 ssh h x",
    ]
    for cmd in kill_commands:
        r_kill = evaluate_command({"CommandLine": cmd}, counters)
        assert r_kill.decision == "deny", f"expected deny for {cmd!r}"

    # SSH after an unquoted comment still gets the 60 s notify timeout.
    r_ssh_after_comment = evaluate_command(
        {"CommandLine": "echo a # c\nssh h x", "WaitMsBeforeAsync": 10_000},
        counters,
    )
    assert r_ssh_after_comment.decision == "allow"
    assert r_ssh_after_comment.updated_args["NotificationTimeoutSeconds"] == 60
    assert "NotificationTimeoutSeconds: unset -> 60 (rule: ssh-notify-timeout)" in r_ssh_after_comment.notices

    # Commented-out `timeout` text is not a command invocation.
    r_commented_timeout = evaluate_command(
        {"CommandLine": "echo ok # ; timeout 60 ssh h x", "WaitMsBeforeAsync": 10_000, "NotificationTimeoutSeconds": 120},
        counters,
    )
    assert r_commented_timeout.decision == "allow"

    # Quoted `timeout` text is not a command invocation.
    r_quoted_timeout = evaluate_command(
        {"CommandLine": "echo 'a; timeout 60 b'", "WaitMsBeforeAsync": 10_000, "NotificationTimeoutSeconds": 120},
        counters,
    )
    assert r_quoted_timeout.decision == "allow"

    # Double-quoted prose expansions (including combined short flags, --flag=, $VAR, $(cmd), escaped quotes).
    unsafe_prose_commands = [
        'git commit -m "fixed $1 parsing bug"',
        'git commit -am "a $1 b"',
        'gh pr create --body="a $1 b"',
        'git commit -m "a $(whoami) b"',
        'git commit -m "a $HOME b"',
        'git commit -m "he said \\"hi\\" $1"',
        'git commit -m "ran `id`"',
    ]
    for cmd in unsafe_prose_commands:
        r_prose = evaluate_command({"CommandLine": cmd}, counters)
        assert r_prose.decision == "deny", f"expected deny for {cmd!r}"

    # Escaped \$1 in double quotes is safe.
    r_escaped_dollar = evaluate_command(
        {"CommandLine": 'git commit -m "costs \\$1 b"', "WaitMsBeforeAsync": 10_000, "NotificationTimeoutSeconds": 120},
        counters,
    )
    assert r_escaped_dollar.decision == "allow"

    # Exemption-zone scanning: fenced code, unclosed fence, nested 4-backtick, blockquote, inline code.
    assert scan_time_claims(
        "Example bad claim:\n```text\nDeploy finished at 9:30 AM PST\n```\n",
        counters,
    ) == (0, 1)
    assert scan_time_claims(
        "Oops unclosed:\n```text\nDeploy finished at 9:45 AM PST\n",
        counters,
    ) == (1, 0)
    assert scan_time_claims(
        "````md\n```\nDeploy finished at 9:50 AM PST\n```\n````\n",
        counters,
    ) == (0, 1)
    assert scan_time_claims(
        "> Quoted claim: Deploy finished at 10:00 AM PST\n",
        counters,
    ) == (0, 1)
    assert scan_time_claims(
        "Inline example `Deploy finished at 10:05 AM PST` vs real 10:10 AM PST\n",
        counters,
    ) == (1, 1)

    expected_counters = {
        "blocked:unverified-time": 2,
        "deny:no-double-quoted-prose-expansion": len(unsafe_prose_commands),
        "deny:no-hard-kill-timeout": len(kill_commands),
        "exempted:blockquote-time": 1,
        "exempted:fenced-code-time": 2,
        "exempted:inline-code-time": 1,
        "rewrite:async-wait": 1,
        "rewrite:ssh-notify-timeout": 2,
    }
    assert counters == expected_counters, f"unexpected counters: {counters!r} != {expected_counters!r}"

    print("All assertions passed.")
    print("Notices on SSH rewrite:", r_ssh.notices)
    print("Rule counters:", dict(sorted(counters.items())))


if __name__ == "__main__":
    main()
