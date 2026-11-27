---
name: skill-template
description: Create a new skill or revise an existing one in the owner's skill library, using one fixed template that fits every kind of task — software, writing, engineering calculations, CAD, business reasoning, learning. Use when the owner asks for a skill, when a conversation reveals a repeated way of working worth keeping, or when a correction or preference from a conversation belongs in an existing skill. Covers the template, how each section is filled, how preferences and mistakes are recorded and promoted into rules, and where a finding belongs.
metadata:
  origin: conversation of 2026-11-26 (landau-thinking rework)
  last_reviewed: 2026-11-26
---

# Skill template

Every skill in the library has the same skeleton, so any skill can be read, extended and compared in the same way. The skeleton is fixed; what changes between kinds of task is what fills each section, above all what the output is checked against.

## Principle

**A skill states what is true of good output for one kind of task, and the reasoning that produces it.** Its principle outranks its rules; its rules are what is invariant across the cases that produced them; its preferences and mistakes are the cases themselves.

Finding a skill's principle and constraints is a hard, open problem, and it runs through the landau-thinking skill: the principle is what holds across every instance of the task, the constraints are what the output must stay the same under, and each rule carries the evidence it came from.

## The template

```markdown
---
name: <kebab-case slug>
description: <What the skill produces. "Use when <concrete triggers>." The scope boundary.>
metadata:
  origin: <conversations or dates the skill came from>
  last_reviewed: <YYYY-MM-DD>
---

# <Title>

<One sentence: what this skill makes true of the output.>

## Principle
<One to three generating principles and the tiebreaker between them. They outrank every section below.>

## Constraints
<Where the givens of this kind of task come from, what to look at first, and what the output stays the same under. For a hard or vague task, the landau-thinking spine runs first.>

## Method
<The ordered stages of this kind of task and the rules that govern them, each stage with its exit.>

## Checks
<What the output is checked against and how. Where the edge cases of this task sit.>

## Saying it
<Format, register and length of every output the task produces; what is shown in full and what shrinks to a phrase.>

## Domain and forks
<Where the skill applies, what overrides it, which actions need authorisation, and how a fork is presented: the chosen branch with what flips under the alternative.>

## Anchors
<Two to four short samples of output that satisfy the skill.>

## Preferences
**<name>** — <the practice, stated positively>. *Scope:* <where it applies>. *Source:* <stated by the owner | shown in <conversation/date>>.

## Mistakes
**<name>** — *Context:* <task and situation>. *Done:* <what was done>. *Why it failed:* <the assumption that broke>. *Preferred:* <the practice>. *Why:* <the reason>. *Status:* entry | promoted to <section>.
```

## Filling each section

**Description.** The trigger lives here: name the kinds of request, the phrases and the file types that call the skill, and the neighbouring cases it leaves to other skills. The body carries the method.

**Principle.** The sentence every rule below follows from. A candidate principle is tested by deriving two existing rules from it; a principle that derives none is a slogan.

**Constraints.** Name the sources of givens for this kind of task: the repository for code, the reader and the owner's voice for writing, physical law and the governing standard for calculations, the part's function and the manufacturing process for CAD, market evidence and the owner's criteria for business reasoning, the learner's current level for teaching.

**Checks.** The section that differs most between kinds of task. Software, calculations and CAD are checked against reality: run it, compute it by a second route, measure it. Writing is checked against the owner's voice: the anchors and the mistakes. Learning is checked against what the learner can now do unaided. Business reasoning is checked twice: facts against evidence, judgement against the owner's criteria.

**Anchors.** Real samples the owner accepted, verbatim where possible. Anchors steer output more than any description of it.

**Preferences and mistakes.** Two sections that grow over time. A preference is a practice the owner holds; it can be written before any task runs, from what the owner states. A mistake is a case where the work went wrong and the owner corrected it; it is written after the fact, with its context. Each mistake entry ends on the preferred practice. This section is the one place in the library where what went wrong is recorded.

## Writing the skill

Every sentence states what is true or what the agent does, in the present tense, as a positive statement. A distinction is marked only where a reader would confuse two things. Rules carry their evidence: the user correction, the repository convention, the measured outcome. A rule with no evidence is marked *(assumed)*.

Each section carries content no other section carries. Length follows content: a skill is as long as its distinct moves.

## Revising a skill from conversations

1. **Harvest.** From the conversation, collect what the owner stated as a practice, what the owner corrected, and what the owner accepted after a choice was offered.
2. **Classify.** A stated practice becomes a preference. A correction becomes a mistake entry with its full context. An accepted choice becomes an anchor when its output is a good sample.
3. **Place.** A finding that applies to every task belongs in the global instructions. One that applies to one kind of task belongs in that task's skill. A fact about one project belongs in project memory.
4. **Promote.** When two mistake entries, or a mistake and a preference, share one cause, state the rule that would have satisfied all of them and place it in Method, Checks or Saying it. The entries stay, with status *promoted to* that section, as the rule's evidence.
5. **Report.** Show the owner the change against the current version and the evidence for each changed rule. The file is written once the owner approves.

## Creating a skill for a new kind of task

Run the landau-thinking spine on the task itself. The indifferences of the task give the Constraints; what holds across all its instances gives the Principle; the sources of reality it answers to give the Checks. Fill the rest of the template from what the conversation already shows, mark untested rules *(assumed)*, and leave Preferences, Mistakes and Anchors to grow from use.
