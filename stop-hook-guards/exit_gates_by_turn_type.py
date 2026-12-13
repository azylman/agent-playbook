# /// script
# requires-python = ">=3.9"
# dependencies = []
# ///
"""Exit gates that compose: route by declared turn type, test as a matrix.

    uv run stop-hook-guards/exit_gates_by_turn_type.py
    python3 stop-hook-guards/exit_gates_by_turn_type.py

Part 1 is the failing case. Three end-of-turn gates, each correct on its
own, all inspect every finished turn. The matrix test runs each turn type's
intended exit through every gate and finds the turns no correct exit can
pass.

Part 2 is the fix. Each gate declares the turn types it governs, the
dispatcher runs only those, and a gate that declares nothing is refused.
The same matrix now passes, and it also checks what would reach the
channel, not only which gates fired.
"""

import sys
from dataclasses import dataclass

FALLBACK = "PASS"


@dataclass(frozen=True)
class Turn:
    kind: str            # declared by the dispatcher before the model runs
    final_text: str
    actions: int         # tool calls the turn made
    checklist_shown: bool


def posted(turn: Turn) -> str:
    """What reaches the channel. Quiet kinds post nothing, whatever the text."""
    if turn.kind in QUIET_KINDS:
        return ""
    return turn.final_text.strip()


QUIET_KINDS = {"heartbeat", "suspend"}

# The intended exit for each turn type: what a correct turn looks like,
# and what the channel should see. This table is the spec the matrix checks.
INTENDED = {
    "reply":     (Turn("reply", "Here is the answer.", 3, True), "Here is the answer."),
    "heartbeat": (Turn("heartbeat", "", 2, False), ""),   # two reads, nothing to say
    "suspend":   (Turn("suspend", "", 1, False), ""),     # waiting on a background job
    "enqueue":   (Turn("enqueue", "Queued.", 1, False), "Queued."),
}


# ---- gates: each one correct for the failure it was written against -------

def quiet_gate(t: Turn):
    if t.kind in QUIET_KINDS and t.final_text.strip() not in ("", FALLBACK):
        return "quiet turn must end empty"


def checklist_gate(t: Turn):
    if t.actions >= 2 and not t.checklist_shown:
        return "multi-step turn must show a progress checklist"


def completeness_gate(t: Turn):
    if not t.final_text.strip():
        return "turn must end with a substantive reply"


# ---- part 1: independent observers ----------------------------------------

NAIVE_GATES = [quiet_gate, checklist_gate, completeness_gate]


def naive_dispatch(t: Turn):
    return [r for g in NAIVE_GATES if (r := g(t))]


def matrix(dispatch):
    """Every turn type's intended exit through every gate. Returns failures."""
    failures = {}
    for kind, (turn, expected_post) in INTENDED.items():
        blocks = dispatch(turn)
        if blocks:
            failures[kind] = blocks
        elif posted(turn) != expected_post:
            failures[kind] = [f"channel saw {posted(turn)!r}, wanted {expected_post!r}"]
    return failures


# ---- part 2: gates declare the turn types they govern ---------------------

@dataclass(frozen=True)
class Gate:
    check: object
    applies_to: frozenset


def register(check, applies_to):
    if not applies_to:
        raise ValueError(f"{check.__name__}: a gate must declare its turn types")
    unknown = set(applies_to) - set(INTENDED)
    if unknown:
        raise ValueError(f"{check.__name__}: unknown turn types {sorted(unknown)}")
    return Gate(check, frozenset(applies_to))


ROUTED_GATES = [
    register(quiet_gate, {"heartbeat", "suspend"}),
    register(checklist_gate, {"reply"}),
    register(completeness_gate, {"reply", "enqueue"}),
]


def routed_dispatch(t: Turn):
    return [r for g in ROUTED_GATES if t.kind in g.applies_to and (r := g.check(t))]


def main():
    # Part 1: the failing case. Each gate is right alone; together they
    # leave two turn types with no correct exit.
    naive = matrix(naive_dispatch)
    assert set(naive) == {"heartbeat", "suspend"}, naive
    assert "multi-step turn must show a progress checklist" in naive["heartbeat"]
    assert "turn must end with a substantive reply" in naive["suspend"]
    # Unit tests per gate would all pass: the bug only exists in composition.
    assert quiet_gate(INTENDED["heartbeat"][0]) is None
    assert checklist_gate(INTENDED["reply"][0]) is None

    # The cheapest exit wins. The only heartbeat that quiets every naive
    # gate is the fallback word plus a checklist nobody will ever see:
    # a no-op action taken only to satisfy a gate.
    t = INTENDED["heartbeat"][0]
    passing = [
        (text, shown)
        for text in ("", FALLBACK, "nothing new")
        for shown in (False, True)
        if not naive_dispatch(Turn(t.kind, text, t.actions, shown))
    ]
    assert passing == [(FALLBACK, True)], passing

    # Part 2: routed gates. The same matrix passes.
    assert matrix(routed_dispatch) == {}

    # Wrong behaviour is still caught on the turns a gate governs.
    assert routed_dispatch(Turn("heartbeat", "all quiet here", 2, False))
    assert routed_dispatch(Turn("reply", "done", 3, False))
    assert routed_dispatch(Turn("enqueue", "", 1, False))

    # A new gate must say what it governs, so it cannot silently break a
    # quiet path it never considered.
    for bad in (set(), {"heartbeet"}):
        try:
            register(checklist_gate, bad)
        except ValueError:
            pass
        else:
            raise AssertionError(f"register accepted {bad!r}")

    print("ok: naive gates fail heartbeat and suspend; routed gates pass the matrix")
    return 0


if __name__ == "__main__":
    sys.exit(main())
