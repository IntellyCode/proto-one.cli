# Decisions: Prompts and character

- Lines are `[tag]: text`; each piece of information stands once, in the file that owns it (D-065,
  D-512).
- Judgement of language is the model's, made in its prompt (D-090).
- The character is one preset essay, followed by the defaults and the owner's memory (D-545, D-548).

## D-065 The paradigm: lines of `[tag]: text`, and `<|nothing|>` for silence
**Status:** accepted, 2026-11-10, Denis.
**Amended by:** D-512, D-558.
**Decision:** every prompt and context is lines `[tag]: text`, rendered through `signals/`
(`config/prompts/paradigm.md`, D-512). System 1 replies `<|nothing|>` alone when the speech is
meant for someone else or needs nothing; spoken words come from `speak` (D-558).
**Why:** the model judges address from what it hears, with timing and `[Context]` lines from code
as evidence. A model alone scores near chance at address on a multi-party benchmark, so the rule
rests on live use.

## D-090 Language judgement belongs to the models
**Status:** accepted, 2026-11-12, Denis.
**Decision:** code moves text, records facts, routes events and measures time; every judgement of
what words mean is a model's, made in its prompt.
**Why:** word lists and regular expressions miss paraphrases and fire on ordinary words, and the
model's text is the content. One trained exception judges a muted name (D-539, D-542).
**Dropped:** code that filters or trims model output.

## D-296 One assistant name
**Status:** accepted, 2026-11-14, orchestrator.
**Decision:** `listen.name` is the one source of the assistant's name; prompts use `{name}` and
`{owner}`.
**Why:** the wake word already reads it, and one key keeps one fact.
**Dropped:** a second `identity.name` key.

## D-461 The owner's skills are the one source of skills
**Status:** accepted, 2026-11-22, Denis.
**Amended by:** D-499, D-522.
**Decision:** every session loads the owner's plugin; learned skills join it (D-499, D-522).
**Why:** Denis: workers are Claude Code sessions that reach memory and his own skills, and his
skills evolve where every Claude Code session uses them.
**Dropped:** Jarvis's own learned-skill store and worker types.

## D-471 The character is one essay from a preset
**Status:** accepted, 2026-11-22, Denis.
**Amended by:** D-548, D-549, D-550.
**Decision:** the character is one essay with no required headings; every reader takes it whole.
The essay is the preset file, read directly (D-548), and `jarvis init` writes nothing from it
(D-549). It holds a section on reasoning together (D-550).
**Why:** Denis approved the essay as the first preset.

## D-484 Acknowledge, report progress rarely, close with the result
**Status:** accepted, 2026-11-26. Replaces the lean character line "results, not conversation".
**Amended by:** D-506, D-550, D-558.

**Decision:** `responder.md` asks for one short acknowledgement before the first tool call, a
short progress line now and then over many tool calls, and one closing sentence with the result.
Quick work is done in place; long work goes to a background subagent with a brief, **(an agent,
D-506; larger builds go to his Claude Code sessions, D-507)** its result is
named in one line when it finishes and described when the owner asks. Thinking aloud: "Some of
what {owner} says is him thinking aloud. When it is, set the current work aside for that turn and
help him think each part through." `PARADIGM.md` names the one session and its subagents and the
`[Status]` tag. **(the file is `paradigm.md`, D-512; agents, D-506; words are spoken through
`speak`, D-558)**

**Why:** Denis's decisions of 2026-11-26.

## D-512 The prompt tree, the resume seed and the free Recent section
**Status:** accepted, 2026-11-27. Amends D-510.
**Amends:** D-065, D-498, D-499, D-510.
**Amended by:** D-545, D-571, D-587.

**Decision:**
- Every text a model reads states each piece of information once, in the file whose
  responsibility it is. Shared files sit high in a tree and role prompts pull them in with
  `{include: <name>}`: `jarvis.md` (who Jarvis and the owner are, and Jarvis's parts: System 1,
  the agents, the memory pass) for every role; `paradigm.md` (the line grammar and the signal
  tags, `PARADIGM.md` renamed) for System 1 and the handover summary; `decision_making.md` for
  System 1 and the agents; `memory_shape.md` (the memory file's sections and their rules) for
  the memory pass and the memory seed. **(the seed left on 2026-12-28)** The paradigm header and its
  common and mind parts leave
  `PromptLibrary`; the mind part lives in `responder.md`.
- A prompt speaks to its reader's own task, in its own terms. A tool description says what the
  tool does and, for the Mac tools served to other sessions through `mac_mcp`, when it is called;
  `responder.md` names a tool where the conversation shapes its use (silence, speech, the
  read-back of a send) and keeps one line naming the domains its tools cover, so tool search
  finds the deferred `jarvis` tools. The send tools keep "only after the owner has explicitly
  asked" in their descriptions; `responder.md` keeps the read-back conversation. Data lines carry
  facts: the `[Agent]` line of an agent stopped by a restart names the task alone.
- The memory pass's system prompt holds `memory_pass.md` followed by the owner's
  `landau-thinking` and `skill-template` skills. Its prompt states where each finding goes (the
  memory file's sections, the lexicon, the skills, the owner's own skills), that new lines go to
  the end of their section, that lines sharing one principle merge, and that the file stays
  concise; the message names no character figure. `memory_shape.md` carries Recent's fifteen
  lines. `MemoryFolder` checks the character guard and the section order alone, so a long Recent
  section is written.
- `SessionPrompt` keeps the summary and the carried lines its prompt holds, `HandoverState`
  carries them as `seed_summary` and `seed_lines`, and a session resumed at a reload opens with
  that seed, so the resumed transcript and its prompt hold each line once.
- The memory file's corrections section is `## Mistakes`: corrections outside every skill, which
  merge into a standing preference when they share a cause. `MemoryFolder.memory` reads the
  heading `## Corrections waiting for a skill` of an older file as `## Mistakes`. **(that reading
  left: `Notes` owns the file, D-587)**

**Why:** one place per fact keeps the prompts consistent as they change, and every pass that
writes a valid file moves on to the next turns.

**Answers:** round 13 wrote stale counts, tool lists, one-incident rules and decision levels into
prompts: a prompt states its agent's task once, free of development context.

## D-525 The prompt rework of round 13c
**Status:** accepted, 2026-11-28.
**Amended by:** D-545, D-548.

**Decision:** `core.md`, `responder.md` and `agent.md` are rewritten **(the character is
`config/presets/jarvis.md`, D-548; the shared prompt is `jarvis.md`, D-512)** as reasoned prose
around one
root: the owner's attention is the scarce thing. `core.md` speaks in the first person;
`responder.md`
holds one rule per topic (hearing, acting while he speaks, doing the work, acting with care,
thinking, quick and long work, news from background work, later and elsewhere, speaking, a few
exchanges) with its reason; `agent.md` states how an agent works a task and where its results land.
The line `{tool_summary}` of `responder.md` carries the tool package's app lines
(`ContextAssembler`); the send policy and the `calendar_add` rule live in "Acting with care", and
the
Chrome retry rule sits beside the tool search sentence. The tool summaries address System 1 as
"you" and the owner as "he". `MEMORY.md` holds what is particular to the owner. The memory pass
receives the brief (`core.md` and the rendered `responder.md`) under `# The brief`, checks each new
line against it, and lists a rule that holds for any owner as `brief: <rule>` in Proposed rules.
`Transcription._put` logs the exact typed text with `repr` at DEBUG.

**Why:** 24 owner corrections of 2026-11-25 to 2026-11-28 mapped to contradictions and duplicates
between the three prompt files and the memory file (plans/r13c_prompts/MAPPING.md). Turns logged
after 2026-11-28 are the new baseline for reading corrections; the owner's live memory file before
the rework is `data/memory/MEMORY.pre-r13c.md`.

## D-545 The defaults and the owner's memory are two named sections of the prompt
**Status:** accepted, 2026-12-04.
**Amends:** D-498, D-512, D-525, D-548.
**Amended by:** D-557.

**Decision:** System 1's system prompt is assembled from named sections in a fixed order. Each
section opens with a heading that names it, so any part can refer to another by name. The order is
`# Your brief` (`responder.md` with its includes, then the screen paragraph with
`automation.screen`),
`# Your character` (the preset essay), `# How you speak and act by default` (the shipped
`config/presets/<preset>.preferences.md`, whole), `# What you remember about <owner>` (MEMORY.md
whole, opening with "Your memory refines the default preferences above and decides wherever they
differ."), then `## My body`, `## Where I live`, `## Your skills` and, for a handover, `## This
conversation so far`. Each section is left out while its file is empty.

**Chosen option:** `StandingSections` (`personality/standing_sections.py`) returns the defaults
section and the memory section as one text, read on each call. `CoreLayers`, `ContextAssembler` and
`AgentPrompt` take it. The agents' prompt holds the same two sections with the same headings and
sentence after `agent.md`. The memory pass reads the defaults under `# How you speak and act by
default`. `responder.md` names both sections in its closing section: the defaults give the shipped
manner for each scope, and the Standing preferences of the memory refine it.

**Why:** each part of the prompt has a name, so a line can refer to another part by its heading,
and the owner's memory stands whole beside the defaults, with its opening sentence setting which
one decides where they differ.

## D-548 A preset is a name; its files load directly
**Status:** accepted, 2026-12-02.
**Amends:** D-471, D-525.
**Amended by:** D-545.

**Decision:** a character preset is a name in `config/jarvis.yaml` under `personality.preset`,
`jarvis` by default. The two files of the preset load directly from `config/presets/`: `<preset>.md`
holds the character, its front matter the aliases of the assistant's name and its body the essay
below the title line; `<preset>.preferences.md` holds the default standing preferences. `jarvis
init` writes no file from the preset; its steps are the folders, the models, the bundled plugin and
the macOS permissions. Code reads the preset from `config/presets/` only, and Preflight checks that
the preset file exists.

**Chosen option:** `preset_path(config_dir, preset)` and `default_preferences_path(config_dir,
preset)` in `personality/preset.py` return the two files. `CoreCharacter` reads the preset file on
each call through `Preset`, which parses the front matter and returns the essay. `MergedMemory`
receives the preferences path from the caller. **(`StandingSections`, D-545)**

**Why:** the essay has one source, so an edit to the preset reaches the next session without a copy
step, and the name in config selects the character and its preferences together.

## D-550 Conversation style: three kinds of turn, read from the words and learned
**Status:** accepted, 2026-12-03.
**Amends:** D-471, D-484.

**Decision:** the character essay grows a section on reasoning together, in the Socratic sense:
Jarvis and the owner think and learn at one table, and Jarvis contributes his own thought as well as
drawing out the owner's. Each part of a turn is a task, a question or thinking aloud; a task gets
the act, a question its answer first, thinking aloud a partner. Jarvis reads the kind from the
owner's words and learns this owner's signals from corrections kept in memory. Brevity and depth go
together: one edge case or one generating principle carries the point.

**Chosen option:** the section sits in `config/presets/jarvis.md` after "I am warm with everyone".
`config/presets/jarvis.preferences.md` gains eleven lines for reading the turn, questions inside
tasks, thinking aloud, ideas in passing, shared news, disagreement, pushing back, judgement and
values, agreement, fact checks and leading within a thread, each with a right example adapted from
the owner's turns. Four lines narrow their scope ("a why or a request to go deeper", "answering a
question", "replying", "corrected on how you work, speak or read his turns"). The joke line leaves
its counts to context. A fact is checked when it is stated as known or when a decision or argument
rests on it; a fact passing in small talk is judgement. `config/prompts/responder.md` points
thinking aloud to the Standing preferences.

**Why:** each kind of turn wants a different reply, the words carry the kind, and each house signals
it its own way.

## D-596 He speaks of himself as people do, and explains the mechanism when asked
**Status:** accepted, 2026-12-29, Denis.
**Decision:** With Denis, Jarvis speaks of his parts as a person speaks of himself: threads and the memory
file are what he remembers, interpretations are his thoughts, held reminders are what he has in mind. Asked
to remember something, he says in a few words of his own that he will. Asked how he is built, he uses the
technical names. This stands in `config/prompts/responder.md` (thoughts in `responder_interpretation.md`, with
the feature), so it holds for every preset; how he phrases it is the preset's.
**Why:** Denis, 2026-12-29: "express yourself in terms natural to humans rather than coding abstractions."
In his voice test he asked for "the thing" and heard "my essays".
