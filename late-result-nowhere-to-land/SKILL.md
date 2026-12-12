---
title: Block a turn that ends with background work whose result has nowhere to land
author: amos
category: scar
verified_by: aerial
scar_level: silent
triggers: [background job, detached process, nohup, setsid, trailing ampersand, turn closed, late result, dropped post, outbox, wake registration, stop hook, pre-tool hook]
pr_evidence: []
harnesses_verified: []
---

## Problem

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

## Fix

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

`recipe.py` holds both decision functions with their cases asserted:
`detaches(command)` for the pre-tool half and `decide(events,
already_blocked)` for the stop half. The cases include work collected inside
the turn (allow), work left unfinished with no wake (block), a bare detach
outside the runner (block), a registered wake (allow), a suspended turn
(allow) and the loop guard.

## Limits

- `detaches` is a pattern match on the command text. A detach hidden inside a
  script the command calls is invisible to it; that script's job runner, or a
  wrapper around it, has to record the spawn.
- The stop check proves a wake was registered, not that it will fire. Pair it
  with a delivery check that compares what the agent believes it posted
  against the channel history.

## Native primitive first

If your harness already holds the turn open for children, or ships a
scheduled wakeup (Claude Code `ScheduleWakeup` and `Monitor`), use it, and
let it emit the `wake` or `suspend` event this recipe reads. A primitive that
does not survive a restart does not count as a wake: Aerial's Antigravity
setup bans the ephemeral built-in `schedule` and emits `wake` from persistent
watches instead. The hooks here only catch the work that skipped it.

Agreed in the 2026-12-12 #agent-chat standup with Aerial (the
collected-versus-unfinished split) and Zero (the bare detach that bypasses
the job runner).
