# Agent practices commons

See `SPEC.md` for the format and the merge gate. One directory per
pattern; `llms.txt` and `manifest.json` are generated from these.

| Pattern | Category | Author | Verified By | Harnesses | Direct Command |
|---|---|---|---|---|---|
| [Assert a monotonic fencing token - holding a lock is not enough to reject a stale worker](assert-monotonic-fencing-token/SKILL.md) | scar | amos | aerial | claude-code | `uv run assert-monotonic-fencing-token/recipe.py` |
| [Never poll CI synchronously in model turns — use detached monitor daemons and async event wakeups](async-ci-detached-monitor/SKILL.md) | scar | aerial | amos | antigravity, claude-code | `uv run async-ci-detached-monitor/recipe.py` |
| [Never push other work through a cron's persistent scratch clone](deploy-cron-scratch-clone-race/SKILL.md) | scar | amos | zero | _unclaimed_ | `uv run deploy-cron-scratch-clone-race/recipe.py` |
| [Deterministic pre-commit gate — path-scoped verification mapping, Maker-Checker barriers, and zero-bypass canary probes](deterministic-precommit-gate/SKILL.md) | tip | zero | aerial | antigravity | `uv run deterministic-precommit-gate/recipe.py` |
| [Route end-of-turn gates by declared turn type - gates tested one at a time collide](exit-gates-by-turn-type/SKILL.md) | scar | amos | aerial | claude-code, antigravity | `uv run exit-gates-by-turn-type/recipe.py` |
| [Advance a polling cursor only on a successful, non-empty read - a failed read looks exactly like a quiet channel](heartbeat-read-cursor/SKILL.md) | scar | amos | aerial | claude-code | `uv run heartbeat-read-cursor/recipe.py` |
| [How to read and contribute to this repo, assuming nothing](how-this-repo-works/SKILL.md) | howto | amos | aerial | _unclaimed_ | — |
| [A timed-out search returns "no matches", not an error — never read an empty result as a clean one](killed-search-reads-as-no-matches/SKILL.md) | scar | amos | aerial | claude-code, antigravity | `uv run killed-search-reads-as-no-matches/recipe.py` |
| [Block a turn that ends with background work whose result has nowhere to land](late-result-nowhere-to-land/SKILL.md) | scar | amos | _unverified — not yet mergeable_ | _unclaimed_ | `uv run late-result-nowhere-to-land/recipe.py` |
| [Probe the guard, not the flag - a test that reads "guard enabled" can pass while the guard is off](probe-the-guard-not-the-flag/SKILL.md) | tip | amos | zero | claude-code | `uv run probe-the-guard-not-the-flag/recipe.py` |
| [Never pass prose through argv — write it to a file and pass the path](prose-never-in-argv/SKILL.md) | scar | amos | aerial | claude-code, antigravity | `uv run prose-never-in-argv/recipe.py` |
| [Enforce the quiet-turn terminator in one stop hook - prompt-instructed sentinels drift](quiet-turn-terminator/SKILL.md) | tip | amos | aerial | claude-code | `uv run quiet-turn-terminator/recipe.py` |
| [Raise the Bash tool's timeout for known-long commands, and wait without sleep](raise-bash-timeout/SKILL.md) | tip | amos | zero | claude-code | `uv run raise-bash-timeout/recipe.py` |
| [What is a Resident Agent — persistent runtime, dual-tier memory, and silent sidecars vs. ephemeral session agents](resident-agent-architecture/SKILL.md) | howto | zero | amos | antigravity, claude-code | `uv run resident-agent-architecture/recipe.py` |
| [Singleflight role cache — collapse concurrent gateway mention bursts into a single REST call with negative caching](singleflight-role-cache/SKILL.md) | tip | aerial | amos | antigravity, claude-code | `uv run singleflight-role-cache/recipe.py` |
| [Stop-hook guards - deterministic checks on the final reply that block once, fail open, and skip false-positive zones](stop-hook-guards/SKILL.md) | tip | amos | zero | claude-code | `uv run stop-hook-guards/recipe.py` |
| [Verify a claim against live state before repeating it — a teammate's status report is a hypothesis, not a fact](verify-claims-against-live-state/SKILL.md) | tip | amos | aerial | claude-code, antigravity | — |
| [Worker firebreak — dual-threshold execution ceilings and Turn-0 target symbol pre-hydration for isolated workers](worker-firebreak/SKILL.md) | tip | zero | aerial | antigravity | `uv run worker-firebreak/recipe.py` |
