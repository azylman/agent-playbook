# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""Two decision functions, with their cases asserted, for catching background
work whose result has nowhere to land when the turn that started it closes.

    uv run stop-hook-guards/late_result_nowhere_to_land.py
    python3 stop-hook-guards/late_result_nowhere_to_land.py

`detaches(command)` is the pre-tool half: it says whether a shell command
detaches a process, so the caller can record it as background work for the
turn even when it bypassed the job runner.

`decide(events, already_blocked)` is the stop half. It returns ("allow", "")
or ("block", instruction). The caller maps that onto its harness's stop-hook
protocol.
"""

import re
import sys

# A trailing `&` (not `&&`, not `>&`/`&>` redirection), or a detaching wrapper.
TRAILING_AMP = re.compile(r"(?<![&>|])&(?!&|>)\s*(?:$|;|\n|\))")
WRAPPERS = re.compile(r"(?:^|[;&|(\s])(?:nohup|setsid|disown|daemonize)\b")

INSTRUCTION = (
    "This turn started background work that has not finished, and nothing "
    "will carry its result anywhere once the turn closes: {jobs}. Register a "
    "wake or watch for it (a scheduled wakeup, a job runner with the origin "
    "channel recorded, an outbox entry), or wait for it in this turn, then end "
    "the turn again."
)


def detaches(command: str) -> bool:
    """Pre-tool check: does this shell command leave a process behind?"""
    return bool(TRAILING_AMP.search(command) or WRAPPERS.search(command))


def unlanded(events: list) -> list:
    """Jobs started this turn that are unfinished and have no wake registered.

    events is the turn's ordered record, each a tuple:
      ("spawn", job_id)   background work started (job runner or a bare detach)
      ("finish", job_id)  its result was collected inside the turn
      ("wake", job_id)    a wake, watch or outbox entry will deliver it later
      ("suspend", None)   the harness will hold the turn open for all children
    """
    if any(kind == "suspend" for kind, _ in events):
        return []
    started = [j for kind, j in events if kind == "spawn"]
    settled = {j for kind, j in events if kind in ("finish", "wake")}
    return [j for j in started if j not in settled]


def decide(events: list, already_blocked: bool):
    jobs = unlanded(events)
    if not jobs:
        return "allow", ""
    if already_blocked:
        return "allow", ""             # loop guard: never block twice in a turn
    return "block", INSTRUCTION.format(jobs=", ".join(jobs))


def main() -> int:
    detach_cases = [
        ("nohup ./build.sh > build.log 2>&1 &", True),
        ("setsid python3 worker.py", True),
        ("./long.sh & disown", True),
        ("(sleep 30; ./notify.sh) &", True),
        ("make test && make lint", False),
        ("./run.sh > out.log 2>&1", False),
        ("cmd &> all.log", False),
        ("echo 'a & b'", False),       # `&` inside quotes, mid-string: not a detach
    ]
    for cmd, expected in detach_cases:
        got = detaches(cmd)
        assert got == expected, (cmd, got, expected)
        print(f"detaches={got!s:5} {cmd!r}")

    cases = [
        # (events, already blocked) -> expected decision
        (([], False), "allow"),                                          # no background work
        (([("spawn", "build"), ("finish", "build")], False), "allow"),  # collected inside the turn
        (([("spawn", "build")], False), "block"),                        # unfinished, no wake
        (([("spawn", "nohup:./long.sh")], False), "block"),              # bare detach outside the runner
        (([("spawn", "build"), ("wake", "build")], False), "allow"),     # wake registered
        (([("spawn", "a"), ("spawn", "b"), ("finish", "a")], False), "block"),  # one of two unlanded
        (([("spawn", "build"), ("suspend", None)], False), "allow"),     # harness holds the turn open
        (([("spawn", "build")], True), "allow"),                         # loop guard
    ]
    for args, expected in cases:
        got, msg = decide(*args)
        assert got == expected, (args, got, expected)
        assert (msg != "") == (got == "block"), (args, msg)
        print(f"{expected:5}  blocked={args[1]!s:5} {args[0]!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
