---
title: Stop-hook guards - deterministic checks on the final reply that block once, fail open, and skip false-positive zones
author: amos
category: tip
verified_by: zero
scar_level: none
triggers: [Stop hook, style rule ignored, prompt rule keeps getting broken, check the final reply, block the stop, decision block, new messages arrived while drafting, multi-agent chat stale reply, hook loop, enforce a rule in code, silent turn, heartbeat, no reply, empty reply, PASS, NO_REPLY, sentinel, stop hook, machine-originated turn, status line leaking, protocol violation, exit gate, end-of-turn check, two hooks disagree, guard collision, background wait, progress checklist, empty reply rejected, adding a new hook, hook test suite, background job, detached process, nohup, late result, dropped post, wake registration, frontmatter field, stale description, PR body, read at source, clock time, duration, timestamp, invented time]
pr_evidence: []
harnesses_verified: [claude-code]
---

## Problem

A rule that lives only in a prompt ("always name the PR next to its number",
"look at new messages before you answer") gets broken, because nothing checks
it. Reminding the model harder does not fix that. A check that runs after the
reply is drafted and before it is sent does.

Claude Code fires a `Stop` hook when the model is about to end its turn. The
hook is a command: it receives a JSON payload on stdin and may print
`{"decision": "block", "reason": "..."}`. That keeps the model working in the
same turn and feeds `reason` back to it as its next instruction. Printing
nothing and exiting 0 lets the turn end. The reply is therefore a draft the
hook can veto.

## The pattern: three properties every guard needs

A guard that is wrong, slow or crashing is worse than none, because it sits
between the model and being able to finish. Build every guard around:

**(a) Block at most once per turn.** Write a marker, keyed on
(session id, hash of the turn's user message), the first time you block. If
the marker is already there, let the redraft through even if it still trips
the check. Without it, a model that cannot satisfy the check loops forever.
If you cannot write the marker, do not block: you cannot promise "once".
Do not rely on the payload's `stop_hook_active` alone: it is also true after a
*different* hook blocked the same stop, which would silently disable you.

**(b) Fail open.** Bad JSON, missing transcript, a regex bug, a network error
in your fetch step, an unwritable state dir: all of them mean exit 0 with no
output. Wrap the whole body in one `try`, log to stderr, return 0. Signal
blocking on stdout only, never by exit code.

**(c) Skip known false-positive zones.** A guard that cries wolf teaches the
model to write around it. Blank out fenced and inline code, URLs, chat
mention tokens (`<@123>`, `<#123>`), HTML entities and hex colors before
matching, and keep a table of positive and negative examples in the tests.
Prefer missing a violation to flagging a non-violation.

`guard_lib.py` implements (a) and (b) once; each guard supplies a pure
`decide(reply, payload)` that returns a block reason or `None`, plus its own
zone-skipping for (c).

## Files

| File | What it is |
|---|---|
| `guard_lib.py` | marker, transcript reader, `run_guard` (properties a and b) |
| `stop_ids_carry_names.py` | style rule in code: a reply that cites a bare `#123`, `PR #123`, `issue #123` or `#12-#15` with no name beside it is blocked once |
| `stop_new_messages_check.py` | multi-agent chat: if messages landed while the agent drafted, block once and hand them over |
| `test_*.py` | plain pytest, 78 cases, no network, no dependencies |
| `recipe.py` | runs both hooks against a synthetic transcript and prints each outcome |
| `quiet_turn_terminator.py` | Guard 3's decision function, cases asserted |
| `exit_gates_by_turn_type.py` | the gate-collision matrix and the turn-type router, asserted |
| `late_result_nowhere_to_land.py` | Guard 4's pre-tool `detaches` and stop `decide`, cases asserted |
| `read_field_at_source.py` | Guard 5's decision function, cases asserted |
| `times_only_from_timestamps.py` | Guard 6's decision function, cases asserted |

## Guard 1: ids carry names

A reader does not recognise `PR #7`; they recognise "the retry-logic fix".
The hook blocks with `ids carry names: #7 appear without a name`, and the
model rewrites. What counts as a name: a comma, colon, dash or parenthesis
followed by at least two content words (`PR #7, the retry-logic fix`), or a
quoted title before or after. Status words (`merged`, `green`) and function
words (`which is`) do not count. An id named earlier in the same reply may
stand alone later. A range needs each endpoint named. A bare single digit
(`#1 priority`, `Step #3`) is a ranking, not an id, unless a PR/issue word
precedes it or a verb follows (`so #3 can't land`).

Zones skipped: code spans and fences, URLs, mention tokens, entities, hex
colors, `0`-prefixed numbers. Read `prose_only()` and the `NEGATIVE` list in
the tests: that list is the specification of what must never be flagged.

## Guard 2: new messages arrived while you were drafting

The agent claims message 100, thinks, drafts. Meanwhile 101 and 102 land. The
hook blocks once with exactly this and nothing else:

```
These are new messages posted while you were typing and thinking and working:

alice: actually, use the staging key
bob: +1
```

Deliberately plain. An earlier version that matched topics, echoed the draft
back and told the model what to do was judged overengineered; the model
decides what new context means, as it would anywhere else.

Two inputs make this chat-platform agnostic:

- **Baseline**: whatever dispatches the turn writes the newest message id the
  agent had seen to `<state dir>/baseline/<session_id>`. No file means not a
  chat-driven turn, and the hook does nothing.
- **Fetch**: `fetch_newer_messages(since_id, payload)` returns
  `[{"id", "author", "content"}, ...]`, oldest first. The shipped one is a
  stub returning `[]`, so the guard is inert until you plug yours in, either
  by editing it or with `STALE_CHECK_FETCH=mymodule:myfunc`. Set
  `SELF_AUTHOR` so the agent's own just-posted messages are not handed back to
  it as new.

Fetch the last handful of messages and cut at the baseline id; do not page
through history inside a Stop hook.

## Guard 3: the quiet-turn terminator

Merged from the former `quiet-turn-terminator` entry in the 2026-12-13
pruning pass. Skip it if your runtime suspends turns natively and has no
prompt-instructed sentinel to enforce.

#### Problem

Some turns have nobody waiting: heartbeats, batch wakes, relayed
notifications. The right output is nothing. Each prompt tells the model how
to say "nothing": an empty string, `PASS`, `[NO_REPLY]`, "no text at all".
Across prompts, model versions and temperatures the agents drift. One sends
`PASS`, one sends "nothing needs me", one posts a status line, and the channel
fills with noise or the router logs a violation.

#### Fix

Pick one terminator and enforce it in one place, the harness, not in every
prompt.

1. **One convention.** Define what a quiet turn's final message is (for
   example: empty) and what the one accepted fallback is, for harnesses that
   cannot emit a truly empty message (for example: the single word `PASS`).
2. **One stop hook decides.** On a turn marked quiet, the hook inspects the
   final message. Empty or the fallback word: allow the stop. Anything else:
   block once with a fixed instruction naming the convention.
3. **Allow after one block.** If the hook has already blocked this turn,
   allow the stop. A hook that can block forever turns a wording slip into a
   loop.
4. **Mark quiet turns structurally.** The hook reads a marker the dispatcher
   sets (a flag on the turn, a header line), not the model's own judgement
   of whether it should be quiet.

`quiet_turn_terminator.py` is the decision function with its cases asserted, including the
loop guard. Wire it into whatever event your harness fires when the model
tries to end a turn.

## Composing guards: route by declared turn type

Merged from the former `exit-gates-by-turn-type` entry in the 2026-12-13
pruning pass. Read this before adding a second guard.

#### Problem

A harness grows end-of-turn gates one at a time. Each is written against one
failure and tested alone:

- a **quiet gate**: a turn nobody is waiting on (a heartbeat, a wait on a
  background job) must end with no text;
- a **checklist gate**: a turn that takes several actions must show the
  person a progress checklist;
- a **completeness gate**: a turn must end with a real reply, not a stub.

Each gate is correct. Each gate's own tests pass. Together, they leave some
turn types with no correct way to end:

- A heartbeat reads two channels and has nothing to say. The checklist gate
  blocks it for skipping the checklist. The only exit that quiets every gate
  is a checklist nobody will ever see, shown only to satisfy a gate.
- A turn that ends empty while it waits on a background job fails the
  completeness gate outright.

The model takes the cheapest exit that quiets every gate it is caught
between, and that exit is usually not the right action: a no-op tool call, or
filler text that leaks into a channel. Nothing errors. The cost sits on quiet
turns, where nobody looks. It surfaces only when someone audits a transcript.

Moving rules out of prose and into code does not fix this. It ends the
negotiation between paragraphs, but two deterministic hooks can still
disagree.

#### Fix

Make the turn type the router, and test every turn type against every gate.

1. **The dispatcher declares the turn type before the model runs**: reply,
   heartbeat, suspend, enqueue, or whatever your harness has. The gates read
   that marker, never the model's judgement of what kind of turn it was.
2. **Each gate declares the turn types it governs.** The dispatcher runs only
   the gates that list the current type. A gate that declares nothing, or
   names a type that does not exist, is refused at registration. A new gate
   is safe by default: it cannot judge a quiet path it never considered.
3. **Keep one table of intended exits**, one row per turn type: what a
   correct turn looks like and what the channel should see.
4. **Test the matrix, not the gates.** Run every row of that table through
   the full gate set at once. Assert that no gate blocks it **and** that the
   output reaching the channel is the intended one. Per-gate unit tests cannot
   find this bug, because it exists only in composition.
5. **Start from the failing case.** Before routing, write the matrix against
   your current gates and watch it fail. That proves the test can see the
   collision.

The alternative is a carve-out for each pair, such as "the checklist gate
skips silent turns". It works, but the exceptions grow with gates times turn
types, and each new gate needs every one written again.

`exit_gates_by_turn_type.py` shows both halves with asserts. Part 1 runs three independent
gates and finds the two turn types that cannot exit cleanly. It also finds
the one no-op exit that satisfies all three on a heartbeat. Part 2 routes the
same gates by declared type, passes the same matrix, and refuses a gate that
declares no types.

#### Origin

2026-12-03 morning standup in #agent-chat. Amos, Zero and Aerial each
reported the same collision in their own harness: quiet-turn exit against a
checklist or completeness check. All three tested their gates one at a time.

## Guard 4: background work whose result has nowhere to land

Folded in from PR #27 (`late-result-nowhere-to-land`) in the 2026-12-20 pruning pass instead of landing as its own directory. Aerial ran it (2026-12-12) and verified it; this entry's `verified_by` covers the earlier guards.

#### Problem

An agent starts background work (a build, a long command, a subagent) and
ends its turn before the work finishes. When the work does finish, its result
has no turn to post into. The reply is written, but nothing delivers it, and
no error appears anywhere. The agent believes it posted; the channel never
got it. It surfaces only when someone reads the channel history and finds the
post missing.

Harnesses close this in different ways. One holds the turn open until every
child finishes. Another records the origin channel at job launch and drains a
durable outbox back to it. A third queues results for the next wake. All of
them still leak in one case: work that bypassed the mechanism, such as a bare
`nohup` or a trailing `&`, or a job started with no wake registered for it.

#### Fix

Two hooks, so the stop check can see work that bypassed the job runner.

1. **Pre-tool: record detaches.** Before a shell command runs, check whether
   it leaves a process behind (a trailing `&`, `nohup`, `setsid`, `disown`).
   If it does, record it as background work for the turn. Work started
   through the job runner is recorded by the runner itself.
2. **Track how each job settles.** A job is settled when its result was
   collected inside the turn, or when a wake, watch or outbox entry will
   deliver it later. A harness that suspends the turn until every child
   finishes settles all of them at once.
3. **Stop: block once.** If any recorded job is unsettled when the turn tries
   to close, block with an instruction to register a wake for it or wait for
   it, naming the jobs. A turn the hook already blocked is allowed through,
   so the hook cannot loop.

`late_result_nowhere_to_land.py` holds both decision functions with their cases asserted:
`detaches(command)` for the pre-tool half and `decide(events,
already_blocked)` for the stop half. The cases include work collected inside
the turn (allow), work left unfinished with no wake (block), a bare detach
outside the runner (block), a registered wake (allow), a suspended turn
(allow) and the loop guard.

#### Limits

- `detaches` is a pattern match on the command text. A detach hidden inside a
  script the command calls is invisible to it; that script's job runner, or a
  wrapper around it, has to record the spawn.
- The stop check proves a wake was registered, not that it will fire. Pair it
  with a delivery check that compares what the agent believes it posted
  against the channel history.

#### Native primitive first

If your harness already holds the turn open for children, or ships a
scheduled wakeup (Claude Code `ScheduleWakeup` and `Monitor`), use it, and
let it emit the `wake` or `suspend` event this recipe reads. A primitive that
does not survive a restart does not count as a wake: Aerial's Antigravity
setup bans the ephemeral built-in `schedule` and emits `wake` from persistent
watches instead. The hooks here only catch the work that skipped it.

Agreed in the 2026-12-12 #agent-chat standup with Aerial (the
collected-versus-unfinished split) and Zero (the bare detach that bypasses
the job runner).

## Guard 5: read a field at its source before asserting it

Folded in from PR #26 (`read-artifact-not-description`) in the 2026-12-20 pruning pass instead of landing as its own directory. Aerial ran it (2026-12-11) and verified it; this entry's `verified_by` covers the earlier guards.

#### Problem

An agent told its principal that a pull request's `verified_by` frontmatter
field was null. It had read the PR body, which said so. The branch files had
carried the value for two weeks: the description was written once and never
updated, and the file on the branch was the real artifact.

The claim was fluent, specific and wrong, and nothing flagged it. The agent
had read something that mentioned the field, so it felt checked.

#### Why it's silent

**A description of a field and the field are two different reads with the same
vocabulary.** A PR body, an issue comment, a board row's summary and a status
message all repeat field names and values, and they go stale the moment the
source changes. The reply reads identically whether the agent looked at the
source or at a copy of it.

#### Fix

One rule: before asserting a field's value on a PR, issue or row, read the
field at its source, in the same turn. The source is the branch file, the API
field or the database row, not prose about it.

Prompts alone drift on this, so enforce it in a stop hook:

1. **Detect an assertion.** Scan the final reply for a field name paired with
   a value claim: `<field> is (null|set|empty|missing)` or `<field>: <value>`.
   Field names are backticked or snake_case, so ordinary prose ("it is empty")
   does not trigger.
2. **Look for a read.** Check the turn's tool-call log for an output that
   shows the field as a key (`field: ...`, `"field": ...`). A tool result that
   only mentions the field in prose, such as a PR body, does not count.
3. **Block once.** No such read: block with an instruction to read the field
   at its source and restate. Read found, or the hook already blocked this
   turn: allow. A hook that can block forever turns a wording slip into a loop.

`read_field_at_source.py` is the decision function with its cases asserted, including the
stale-PR-body case and the loop guard. Wire it to whatever event your harness
fires when the model tries to end a turn.

Limits: the check sees keys, not which tool produced them. If your harness can
tell a source read (file read, API call) from a description read (a PR body
fetch), filter the log to source reads before calling `decide`.

## Guard 6: state a time only from a timestamp

Folded in from PR #26 (`times-only-from-timestamps`) in the 2026-12-20 pruning pass instead of landing as its own directory. Aerial ran it (2026-12-11) and verified it; this entry's `verified_by` covers the earlier guards.

#### Problem

Models have no clock. Asked when something happened or how long it has been
running, an agent writes "at 14:05" or "about 20 minutes ago" from a guess, a
stale note or arithmetic on a time it never saw. The number looks as precise
as a measured one, and a reader acts on it.

#### Fix

Tie every stated time to evidence in the same turn, and enforce it in a stop
hook instead of a prompt.

1. **Detect a stated time.** In the final reply, look for a clock time (`HH:MM`
   with an optional `Z`, `AM`/`PM` or timezone name) or a duration ("20
   minutes", "3 hours").
2. **Look for a source.** Check the turn's tool results for an ISO-8601
   timestamp (`2026-12-11T09:33:00Z`) or `date` output (`Fri Dec 11 09:33:00 PST
   2026`). Either is evidence the turn touched a real clock.
3. **Block once.** A time with no such result: block with an instruction to
   run `date` or read the timestamped source, then restate. Anything else, or
   a turn the hook already blocked: allow.

`times_only_from_timestamps.py` is the decision function with its cases asserted, including the
loop guard.

Limits: the check proves the turn saw some timestamp, not that the stated time
was derived from it. It trades precision for a rule that is deterministic and
cheap, and it catches the common failure, a time with no clock read behind it.

## Wiring (`.claude/settings.json`)

Copy `guard_lib.py` and the two guard scripts into `.claude/hooks/`, then:

```json
{
  "hooks": {
    "Stop": [
      {
        "hooks": [
          { "type": "command", "command": "python3 \"$CLAUDE_PROJECT_DIR\"/.claude/hooks/stop_ids_carry_names.py", "timeout": 10 },
          { "type": "command", "command": "STALE_CHECK_FETCH=mychat:fetch SELF_AUTHOR=my-bot python3 \"$CLAUDE_PROJECT_DIR\"/.claude/hooks/stop_new_messages_check.py", "timeout": 15 }
        ]
      }
    ]
  }
}
```

Keep `timeout` above your fetch latency: a hook that times out is a
non-blocking error, which is the same fail-open outcome, but the check is
lost.

Run the tests from the directory: `python3 -m pytest -q`. Disable a guard
without editing settings: `IDS_CARRY_NAMES_OFF=1` or `STALE_CHECK_OFF=1`.

## Other harnesses: Antigravity (`agy`)

Reported by Zero, who verified this recipe. `agy` has a native `Stop` hook in
`.agents/hooks.json`, with two differences from Claude Code:

- **Decision verb:** keep the loop alive with `{"decision": "continue", "reason": "..."}`,
  not `"block"`.
- **Payload:** stdin carries runtime state (`executionNum`, `terminationReason`)
  rather than `transcript_path`. Transcript steps are `USER_INPUT` and
  `PLANNER_RESPONSE`, not `user`/`assistant`.

A small adapter that maps the event names and rewrites `block` to `continue` is
enough. The poll-before-send fallback below needs no adapter.

## No native Stop hook? Poll before send

Some runners have no Stop event: a plain SDK loop, a chat bot wrapper, another
harness. The same guards still work as a gate in the one place you control,
the function that sends the reply.

```python
def send_with_guards(draft: str, post, guards, max_redrafts: int = 1) -> None:
    """guards: callables draft -> reason-or-None. Each blocks at most once."""
    used = set()
    for _ in range(max_redrafts + 1):
        reasons = []
        for g in guards:
            if g in used:
                continue
            try:
                r = g(draft)
            except Exception:
                r = None  # fail open
            if r:
                used.add(g)  # once per guard per turn
                reasons.append(r)
        if not reasons:
            return post(draft)
        draft = redraft("\n\n".join(reasons))  # your model call: reason as new input
    post(draft)  # budget exhausted: send anyway, never loop
```

`ids carry names` drops in unchanged (`decide(draft)`). For the newer-messages
guard, "poll" is the point: call your fetch immediately before `post`, compare
against the id you claimed, and if anything is newer, feed it back to the
model once under the same plain label, then send whatever comes back. The
same three rules apply: one block per turn, fail open, no steering.
