# Decisions: What Jarvis is

- One listening, speaking System 1 session that acts through Mac tools, with agents for long work
  (D-477, D-594).
- Claude through the Agent SDK is the only language model; local models hear and speak, within 6 GB
  (D-594).

## D-477 The lean Jarvis
**Status:** accepted, 2026-11-26.
**Amended by:** D-488, D-505, D-506, D-514, D-527, D-574.

**Decision:** Jarvis is one listening, speaking System 1 session on the owner's Mac that acts
through the Mac tools and hands long work to Claude Code subagents. **(to Jarvis's own agents,
D-505, D-506)** The packages `reflection`,
`workers`, `cores`, `panel`, `show`, `heartbeat`, `lessons`, `character`, `sleep`, `night`,
`findings`, `places`, `wiki`, `vision` and `people` leave with their wiring, config sections,
prompts, contracts, tests and documentation; the UI holds the brain and transcript views. **(a Tasks
view joins, D-514)** Every
voice is the owner's: `SpeakerRuns` makes each final one run of the owner. `OwnerTurn` reads the
owner's answer to a read-back as the latest user turn since it. **(`SpeakerRuns` left with D-574,
`OwnerTurn` with D-527)** `intentions/` stays and carries
Jarvis's own reminders beside the Reminders app. The full design lives at the tag
`full-jarvis-2026-11-26`.

**Why:** a day of real work showed the instant answers in place as the value and System 2, the
workers, the panel and the passes as interruptions and tokens; the owner chose subtraction on a
branch with the full version tagged.

## D-594 What Jarvis is, and which models he runs on
**Status:** accepted; Denis's standing choices, gathered from CLAUDE.md on 2026-12-29.
**Amended by:** D-595 (the interpretations' prompt has him look at the hour before he speaks of news).
**Decision, the product:** Jarvis runs on macOS on Apple silicon and starts with one command
(`uv run jarvis`, or `jarvis` once installed, D-535). Denis talks to him, aloud or by typing in his
terminal; mobile apps, messaging gateways and chat interfaces are out of scope. System 1 generates
every reply he speaks. The fixed spoken lines are the connection and usage lines from the settings,
and the reflex's preset phrases (shipped off, D-560). Jarvis takes every voice he hears as the
owner's. Prompts carry no timing logic: the turn layer decides when. Features are designed for
sources and conversations in general; the research wiki is the first deployment, and nothing is
wiki-only. Code for another system is a driver behind `Machine` (D-582), and a system without a
recogniser runs text mode.
**Decision, the models:** Claude through the Claude Agent SDK is the only language model, on the
owner's subscription login; the SDK's dollar figures are estimates of usage. Local models serve
hearing (voice detection, speech to text), the judging of a sentence that names him, the reflex and
speech, together within 6 GB of memory. System 1 is one model as mind and voice; its model and
effort are settings (`claude.roles.responder`, `responder.effort`), Sonnet at medium by default.
Quick tasks he does himself; long research goes to his agents, and larger builds to the owner's
Claude Code sessions (D-507).
**Why:** one mind means one memory and one character; local models that only hear and speak keep
the Mac free and the answers Claude's.
