# skills: plugins every session loads

**Owns.** `Skills`: the bundled plugin `plugin/` (`landau-thinking`, `skill-template`) and the
owner's plugin root `skills.owner_plugin_dir` (default `data/plugin`); `listing` writes the
`## Your skills` section of System 1's and the agents' prompts. The reflector writes learned
skills into the owner's plugin; an owner's skill changes only on his instruction.

**Decisions.** D-461, D-499, D-520, D-522.

**Mistake.** Skills the memory pass created were accepted unread (round 13): a skill holds a
recurring, context-dependent task; facts, preferences and mistakes go to memory.

**Tests.** `tests/skills/` (2 files).
