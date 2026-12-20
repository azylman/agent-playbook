# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""Decision function for a stop hook that makes claims about a field's value
cite a read of that field, with its cases asserted.

    uv run stop-hook-guards/read_field_at_source.py
    python3 stop-hook-guards/read_field_at_source.py

`decide` returns ("allow", "") or ("block", instruction). A tool call is a
dict with an "output" string. The caller maps the decision onto its
harness's stop-hook protocol.
"""

import re
import sys

# A field is a backticked name or a snake_case identifier, so "it is empty"
# never looks like an assertion.
FIELD = r"(?:`(?P<f1>[\w.]+)`|\b(?P<f2>[a-z]+(?:_[a-z0-9]+)+)\b)"
IS_CLAIM = re.compile(
    FIELD + r"\s+(?:is|was)\s+(?:currently\s+)?(?:null|set|empty|missing|unset)\b",
    re.I,
)
COLON_CLAIM = re.compile(FIELD + r"`?:\s*(?:`[^`]+`|\S+)")


def asserted_fields(text: str) -> set:
    found = set()
    for rx in (IS_CLAIM, COLON_CLAIM):
        for m in rx.finditer(text):
            found.add(m.group("f1") or m.group("f2"))
    return found


def was_read(field: str, tool_calls: list) -> bool:
    """True if some tool output shows `field` as a key, not just in prose."""
    key = re.compile(
        r'^[ \t]*[-"\']*' + re.escape(field) + r'["\']*[ \t]*[:=]', re.M
    )
    return any(key.search(call.get("output", "")) for call in tool_calls)


def decide(final_text: str, tool_calls: list, already_blocked: bool):
    if already_blocked:
        return "allow", ""             # loop guard: never block twice in a turn
    unread = sorted(f for f in asserted_fields(final_text) if not was_read(f, tool_calls))
    if not unread:
        return "allow", ""
    names = ", ".join(f"`{f}`" for f in unread)
    return "block", (
        f"You stated a value for {names} but no tool result in this turn "
        "shows it at its source. Read the field in the branch file or the API "
        "response now, then restate. A PR or issue body is a description, "
        "not the artifact."
    )


def main() -> int:
    body_read = [{"tool": "pr_view", "output": "Body: verified_by is null until a peer runs this."}]
    file_read = [{"tool": "read_file", "output": "---\nauthor: amos\nverified_by: peer\n---\n"}]
    json_read = [{"tool": "api", "output": '{\n  "verified_by": "peer",\n  "state": "open"\n}'}]
    cases = [
        # (final text, tool calls, already blocked) -> expected decision
        (("`verified_by` is null on the PR", [], False), "block"),
        (("verified_by is null", body_read, False), "block"),       # the scar: read the body, not the file
        (("verified_by: null", body_read, False), "block"),
        (("verified_by is set to peer", file_read, False), "allow"),
        (("`verified_by` is set", json_read, False), "allow"),
        (("verified_by: peer", file_read, False), "allow"),
        (("the PR is open and the tests pass", [], False), "allow"),  # no field claim
        (("it is empty, nothing to do", [], False), "allow"),         # not a field name
        (("verified_by is null", [], True), "allow"),                 # loop guard
    ]
    for args, expected in cases:
        got, msg = decide(*args)
        assert got == expected, (args, got, expected)
        assert (msg != "") == (got == "block"), (args, msg)
        print(f"{expected:5}  blocked={args[2]!s:5} reads={len(args[1])} {args[0]!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
