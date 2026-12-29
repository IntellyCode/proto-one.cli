# agents: Jarvis's own Claude Code sessions

**Owns.** `Agents`: Claude Code sessions Jarvis opens for long work (research helpers, D-507),
each an `Agent` (`start`, `message`, `interrupt`, `stop`; status starting, running,
idle, stopped, failed), opened by `AgentOpener` through `ClaudeGateway.open_agent` with the Mac tools marked
`agents=True`, `escalate` and the `ToolFence` hook over every `SEND` name; under `safe` an agent
holds no shell, file write or changing tool; prompt `config/prompts/agent.md`; store `data/agents/agents.json`; System 1's
eight `agent_*` tools; `AgentCores` (a GPU-core metaphor the UI draws; `agents.max_running` 16
is a runaway guard; with every core running, `start`, `message` and `answer` refuse).

**Questions.** `escalate` returns at once. A blocking question ends the agent's turn: its notice
is the question alone, and `agent_answer` delivers the answer as a message that wakes the agent
(D-583).

**Contract.** `AgentChanged`, `AgentFinished`, `AgentAsked` (for the UI) and `Notice` on the bus. A
finished or failed run, a question and an agent stopped by a restart each reach System 1 once as
an `[Agent <name>]` line; Jarvis never breaks
the owner's flow (chime, ask when free, or wait).

**Decisions.** D-505, D-506, D-507, D-511, D-514, D-516, D-523, D-528 (work kept in
`data/workspace`), D-580, D-583.

**Mistake.** The cap was set to 2 after Denis asked for fewer agents (round 13): a cap is a guard;
the prompt carries how many agents a task deserves.

**Tests.** `tests/agents/`.
