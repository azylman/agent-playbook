# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""Decision function for a stop hook that allows a stated clock time or
duration only when a tool result in the same turn carried a timestamp, with
its cases asserted.

    uv run stop-hook-guards/times_only_from_timestamps.py
    python3 stop-hook-guards/times_only_from_timestamps.py

`decide` returns ("allow", "") or ("block", instruction). The caller maps
that onto its harness's stop-hook protocol.
"""

import re
import sys

ZONE = r"(?:Z|UTC|GMT|[PMCE][SD]T|[AaPp]\.?[Mm]\.?)"
CLOCK = re.compile(r"(?<![\d:])\d{1,2}:\d{2}(?::\d{2})?(?!\d)(?:\s?" + ZONE + r"\b)?")
HOUR_AMPM = re.compile(r"(?<!\d)\d{1,2}\s?(?:[AaPp]\.?[Mm]\.?)(?![\w])")
DURATION = re.compile(
    r"(?<![\w.])\d+(?:\.\d+)?\s*(?:seconds?|secs?|minutes?|mins?|hours?|hrs?|days?)\b",
    re.I,
)
ISO_STAMP = re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2})?")
DATE_OUTPUT = re.compile(
    r"\b(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
    r"\s+\d{1,2}\s+\d{2}:\d{2}:\d{2}"
)
INSTRUCTION = (
    "You stated a clock time or duration, but no tool result in this turn "
    "contained a timestamp. Run `date` or read the timestamped source now, "
    "then restate the time from that output."
)


def states_time(text: str) -> bool:
    return any(rx.search(text) for rx in (CLOCK, HOUR_AMPM, DURATION))


def has_timestamp(tool_outputs: list) -> bool:
    return any(ISO_STAMP.search(o) or DATE_OUTPUT.search(o) for o in tool_outputs)


def decide(final_text: str, tool_outputs: list, already_blocked: bool):
    if not states_time(final_text):
        return "allow", ""             # nothing to ground
    if has_timestamp(tool_outputs):
        return "allow", ""
    if already_blocked:
        return "allow", ""             # loop guard: never block twice in a turn
    return "block", INSTRUCTION


def main() -> int:
    iso = ['{"updated_at": "2026-12-11T09:33:00Z"}']
    date = ["Fri Dec 11 09:33:00 PST 2026"]
    cases = [
        # (final text, tool outputs, already blocked) -> expected decision
        (("The build finished and the tests pass.", [], False), "allow"),
        (("It merged at 09:33Z.", iso, False), "allow"),
        (("Started at 9:33 AM, about 20 minutes ago.", date, False), "allow"),
        (("It merged at 09:33Z.", [], False), "block"),
        (("It has been running for 3 hours.", ["no clock here"], False), "block"),
        (("Meet at 3pm.", [], False), "block"),
        (("The aspect ratio is 16:10.", [], False), "block"),  # known false positive: HH:MM shape
        (("It merged at 09:33Z.", [], True), "allow"),                   # loop guard
    ]
    for args, expected in cases:
        got, msg = decide(*args)
        assert got == expected, (args, got, expected)
        assert (msg != "") == (got == "block"), (args, msg)
        print(f"{expected:5}  blocked={args[2]!s:5} outputs={len(args[1])} {args[0]!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
