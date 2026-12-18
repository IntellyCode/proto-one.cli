# personality: character and prompts

**Owns.** `CoreCharacter` (the essay of `config/presets/<preset>.md`, `{owner}` and `{name}`
filled at each read), `Preset` (front matter of name aliases, then the essay), the default
preferences file beside it, `StandingSections` (the defaults whole under `# How you speak and act
by default`, then `MEMORY.md` whole under `# What you remember about <owner>`), `OwnerName`,
`display`, `TimeSense`, and `PromptLibrary` (`{include: <name>}` lines, `{owner}`/`{name}`).

**Decisions.** D-471, D-548 a preset is a name, one essay; D-545 defaults and the owner's memory
are two named sections; D-296 one assistant name; D-512 the prompt tree; D-067 positive rules.

**Rule.** Shipped prompts and presets carry no owner preferences; Denis's memory ranks above every
default. Examples use `{owner}` and invented names, never real people.

**Leak.** `PromptLibrary` and `TimeSense` serve every role; they are prompt infrastructure, not
character.

**Tests.** `tests/personality/` (11 files); `test_prompt_phrasing.py` fails on a new negation in
`config/prompts/`.
