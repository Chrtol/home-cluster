# CLAUDE.md

@AGENTS.md

## Claude Code only

Rules for every agent go in `AGENTS.md`, not here.

- The guard on big output is a Bash hook, `.claude/hooks/ctx-guard.sh`. It refuses the usual offenders.
- The session-start hook injects the memini briefing. Call `memory_briefing` only when no
  `<memini-context>` block arrived.
- Standing rules and working agreements go in file memory (`MEMORY.md`); app and incident facts go to
  memini.
