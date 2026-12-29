# Decisions

The key decisions in force, one file per subject. Before changing a part, find its lines below and
open that file; its first lines are the rules that hold there. Numbers never change, and code and
dossiers cite them. A new entry goes at the end of its file and gets a line here. The next free
number is **D-597**. Paths under `research/`, `plans/` and `.claude/` name the private record.

```
## D-NNN <the decision as a statement>
**Status:** accepted, <date>, <who decided>.
**Amends:** <ids>. (and in each of those, **Amended by:** this id, with the dead clause marked)
**Decision:** what holds now. **Why:** the measurement or the owner's words.
**Answers:** the mistake it prevents a repeat of. **Dropped:** what was tried and left.
```

**What Jarvis is**
- D-477 The lean Jarvis: [product.md](product.md) (amended by D-488, D-505, D-506, D-514, D-527, D-574)
- D-594 What Jarvis is, and which models he runs on: [product.md](product.md) (amended by D-595)

**Hearing: microphone, speech to text, wake, transcription**
- D-009 Half-duplex is the fallback with echo cancellation off: [hearing.md](hearing.md)
- D-048 One listening gate, awake by name: [hearing.md](hearing.md) (amended by D-542)
- D-049 The muted path transcribes speech segments with the shared Parakeet: [hearing.md](hearing.md) (amended by D-542)
- D-068 The wake reads punctuation (the comma rule): [hearing.md](hearing.md) (replaced by D-542)
- D-092 Constant work per audio block: [hearing.md](hearing.md) (amended by D-584)
- D-093 Long speech is transcribed in bounded windows: [hearing.md](hearing.md) (amended by D-584)
- D-094 System 1 mutes itself with the `mute` tool: [hearing.md](hearing.md)
- D-463, D-465, D-472 Echo cancellation on a plain microphone, in its own process: [hearing.md](hearing.md) (amended by D-473, D-529, D-543, D-561)
- D-469 A voice over Jarvis stops him: [hearing.md](hearing.md)
- D-476 Transcription mode: [hearing.md](hearing.md) (amended by D-536, D-591)
- D-490 Transcription v2: the collection, the caret, sessions, joins and the key tap: [hearing.md](hearing.md) (replaced by D-536)
- D-502 The collection always arrives; joins run only where text is replaced in place: [hearing.md](hearing.md) (replaced by D-536)
- D-529 The echo canceller renews at the first reply after an audio slip: [hearing.md](hearing.md)
- D-536 Transcription records and pastes once: [hearing.md](hearing.md) (amended by D-591)
- D-539 A muted Jarvis wakes when the address classifier judges the sentence speaks to him: [hearing.md](hearing.md) (amended by D-542)
- D-542 The address classifier ships in the repository and is the only judge of an addressing name: [hearing.md](hearing.md) (amended by D-559, D-578, D-582, D-584)
- D-543 The cue never trains the echo canceller: [hearing.md](hearing.md) (amended by D-561)
- D-555 Utterance dump records each utterance's audio and timing: [hearing.md](hearing.md) (amended by D-584)
- D-556 The final pass leads at a pause: [hearing.md](hearing.md)
- D-561 The echo reference is the played block less the cue; the reflex's phrases address the owner as "sir": [hearing.md](hearing.md) (amended by D-564)
- D-591 Transcription runs by itself, one Jarvis per data folder, two cutting rules stay: [hearing.md](hearing.md)

**Turns: drafts, commit, rewind**
- D-448 System 1 starts at every pause: [turns.md](turns.md) (amended by D-563, D-570, D-574)
- D-475 Jarvis follows the conversation in real time: [turns.md](turns.md) (amended by D-563, D-574)
- D-491 Tool calls are never held: [turns.md](turns.md) (replaced by D-563)
- D-492 An unheard reply leaves the session by a fork rewound at the owner's onset: [turns.md](turns.md) (amended by D-508, D-573, D-575)
- D-501 The sentence count belongs to the floor; queued pieces wait for a boundary: [turns.md](turns.md) (replaced by D-563)
- D-540 Drafts grow to a unit of three sentences, then anchor: [turns.md](turns.md) (replaced by D-563, D-573)
- D-563 Every submission is a draft of the whole utterance; tool calls wait for the commit: [turns.md](turns.md) (amended by D-569, D-570, D-573, D-574, D-575, D-581)
- D-569 New words stop a committed reply at its next step boundary; the anchor moves with each completed step: [turns.md](turns.md) (amended by D-570, D-575)
- D-570 The session holds exactly what happened in the world: [turns.md](turns.md) (amended by D-573, D-575, D-578, D-579, D-583)
- D-573 A reply the owner did not hear leaves by one rewind: [turns.md](turns.md) (amended by D-574, D-575)
- D-574 A draft is the whole utterance, and a joke is spoken untagged: [turns.md](turns.md) (amended by D-575)
- D-575 One query path, and the conversation's lines join when the reply is over: [turns.md](turns.md) (amended by D-576, D-577, D-579)

**The floor: who speaks, stops and typed lines**
- D-098 Typed in, typed out: [floor.md](floor.md) (amended by D-578)
- D-576 One reply task holds each of Jarvis's replies: [floor.md](floor.md)
- D-577 `[Said aloud]` reaches System 1 only where its session cannot know: [floor.md](floor.md) (amended by D-579)
- D-578 A typed line stops Jarvis, and a reply waits while he speaks: [floor.md](floor.md) (amended by D-579)
- D-579 A sound holds a reply, a word takes the floor, and a typed line ends his turn: [floor.md](floor.md) (amended by D-581)
- D-581 A sound holds the reply's next tool call: [floor.md](floor.md)

**Speech: Jarvis's voice and what reaches it**
- D-067 Model output reaches the speaker whole; prompts state positive rules: [speech.md](speech.md) (amended by D-574)
- D-077 Pocket TTS stays after the listening test: [speech.md](speech.md)
- D-427 One predicate for "Jarvis is speaking": [speech.md](speech.md)
- D-531 Pocket TTS heteronyms vary from run to run: [speech.md](speech.md)
- D-554 Speech groups queued sentences per engine call and pauses between paragraphs: [speech.md](speech.md) (amended by D-558, D-584)
- D-558 System 1 speaks through the `speak` tool and learns the fate of each line by id: [speech.md](speech.md) (amended by D-560, D-563, D-570, D-573, D-575, D-577)

**System 1: session, gateway, caps, skills**
- D-012 The Claude CLI uses the owner's login: [mind.md](mind.md)
- D-016 claude.ai connectors stay out of every session: [mind.md](mind.md)
- D-039 Rolling context window for System 1: [mind.md](mind.md) (amended by D-533)
- D-040 Cost caps are runaway guards sized from measured costs: [mind.md](mind.md) (amended by D-583)
- D-466 A role runs on any Claude model id: [mind.md](mind.md)
- D-483 The owner's skills and external MCP servers reach System 1: [mind.md](mind.md) (amended by D-522, D-580, D-584)
- D-508 System 1 keeps one session transcript on disk: [mind.md](mind.md) (amended by D-509, D-510, D-533, D-573)
- D-515 Every System 1 tool call records its action: [mind.md](mind.md)
- D-521 A resumed session skips the warm-up: [mind.md](mind.md)
- D-533 The conversation lasts as long as System 1's session: [mind.md](mind.md)
- D-544 The always-loaded tools carry the SDK's alwaysLoad flag: [mind.md](mind.md) (amended by D-584)

**Prompts and character**
- D-065 The paradigm: lines of `[tag]: text`, and `<|nothing|>` for silence: [prompts.md](prompts.md) (amended by D-512, D-558)
- D-090 Language judgement belongs to the models: [prompts.md](prompts.md)
- D-296 One assistant name: [prompts.md](prompts.md)
- D-461 The owner's skills are the one source of skills: [prompts.md](prompts.md) (amended by D-499, D-522)
- D-471 The character is one essay from a preset: [prompts.md](prompts.md) (amended by D-548, D-549, D-550)
- D-484 Acknowledge, report progress rarely, close with the result: [prompts.md](prompts.md) (amended by D-506, D-550, D-558)
- D-512 The prompt tree, the resume seed and the free Recent section: [prompts.md](prompts.md) (amended by D-545, D-571, D-587)
- D-525 The prompt rework of round 13c: [prompts.md](prompts.md) (amended by D-545, D-548)
- D-545 The defaults and the owner's memory are two named sections of the prompt: [prompts.md](prompts.md) (amended by D-557)
- D-548 A preset is a name; its files load directly: [prompts.md](prompts.md) (amended by D-545)
- D-550 Conversation style: three kinds of turn, read from the words and learned: [prompts.md](prompts.md)
- D-596 He speaks of himself as people do, and explains the mechanism when asked: [prompts.md](prompts.md)

**Agents, Claude Code sessions, news**
- D-451 The session bridge reaches the owner's Claude Code sessions: [agents.md](agents.md) (amended by D-527, D-541, D-572)
- D-453, D-459 Jarvis's sessions carry the entrypoint `sdk-py-jarvis`; session messages follow the owner's words: [agents.md](agents.md) (amended by D-527)
- D-457 Items reach System 1 once and wait for the room: [agents.md](agents.md) (replaced by D-572)
- D-482 Background subagents and the turns the CLI runs by itself: [agents.md](agents.md) (replaced by D-505, D-506, D-523)
- D-505 Jarvis's agents are Claude Code sessions Jarvis opens and holds: [agents.md](agents.md) (amended by D-507, D-509, D-511, D-514, D-516, D-523, D-583, D-589)
- D-506 System 1 holds Jarvis's agents in place of the CLI `Agent` tool: [agents.md](agents.md) (amended by D-507, D-509, D-516, D-523, D-572, D-580)
- D-507 Agents are research helpers: [agents.md](agents.md) (amended by D-509, D-511, D-514, D-523, D-580)
- D-509 Round 13 verification fixes: [agents.md](agents.md) (amended by D-523, D-563, D-572, D-589)
- D-511 Agents as GPU cores, `show_app`: [agents.md](agents.md) (amended by D-514)
- D-514 Agents hold cores; the Tasks page shows them as cards: [agents.md](agents.md) (amended by D-515, D-516, D-517, D-583)
- D-516 A message resumes an agent; selecting and opening are separate; agents work in the run folder: [agents.md](agents.md) (amended by D-517, D-583, D-589)
- D-527 Messages to the owner's Claude Code sessions go at once: [agents.md](agents.md) (amended by D-541)
- D-541 One tool sends, one tool watches: [agents.md](agents.md) (amended by D-572)
- D-572 One `Notices` records what System 1 has been told: [agents.md](agents.md) (amended by D-575)
- D-583 Agents answer at once and Claude is opened three ways: [agents.md](agents.md) (amended by D-589)
- D-589 What is said to Jarvis waits until it is taken, and his word list is appended to: [agents.md](agents.md) (amended by D-593)

**Database, word list, off the record, embedder**
- D-021 Lexicon: greedy decoding plus a post-hoc matcher: [memory.md](memory.md) (amended by D-585, D-589, D-593)
- D-027 Schema migration with a verified snapshot: [memory.md](memory.md) (amended by D-585)
- D-046 Every store reads back what it wrote before commit: [memory.md](memory.md) (replaced by D-585)
- D-051 The owner's repeat activates a lexicon alias at once: [memory.md](memory.md) (amended by D-585, D-589)
- D-162, D-180 Off the record is a span; kept turns are one condition: [memory.md](memory.md) (amended by D-500, D-533, D-585)
- D-211 The lexicon holds no fillers: [memory.md](memory.md)
- D-500 Off the record, taught words and silent turns stay out of memory: [memory.md](memory.md) (amended by D-546, D-576, D-585)
- D-559 EmbeddingGemma on MLX is the one embedding model: [memory.md](memory.md) (amended by D-582, D-585)
- D-568 The Embedder owns its worker thread: [memory.md](memory.md)
- D-585 The database holds what is read, and the owner's words are files: [memory.md](memory.md) (amended by D-589, D-593)
- D-593 A term is its written form, and a stop holds until his next message: [memory.md](memory.md)

**Notes: the reflector, skills, intentions**
- D-125, D-128 Intentions: what Jarvis holds to do later: [reflector.md](reflector.md) (amended by D-557, D-572, D-587)
- D-498 One memory file, read whole, kept by a memory pass: [reflector.md](reflector.md) (amended by D-500, D-510, D-512, D-513, D-545, D-557, D-571, D-587)
- D-499 Learned skills in the shared skills folder, owned by a manifest: [reflector.md](reflector.md) (amended by D-510, D-512, D-522, D-571)
- D-510 The memory pass edits, runs on Haiku and skips reloads: [reflector.md](reflector.md) (amended by D-498, D-512, D-513, D-571, D-587)
- D-513 The memory pass runs on Sonnet: [reflector.md](reflector.md)
- D-546 The memory pass reads the earliest turns and the exchange summaries, and keeps wishes in a problem file: [reflector.md](reflector.md) (amended by D-557, D-571, D-585)
- D-557 The reflector keeps threads, and intentions hold by time: [reflector.md](reflector.md) (amended by D-571, D-587)
- D-565 The reflector keeps agreed text and closes threads by the next step; the character defends or concedes in two shapes; Mail reads the box first: [reflector.md](reflector.md)
- D-571 Memory and threads carry principles, their sources and their records: [reflector.md](reflector.md) (amended by D-585, D-587)
- D-587 The notes have one owner: [reflector.md](reflector.md) (amended by D-593, D-595)
- D-595 Jarvis thinks how the two of them work together through, in interpretations: [reflector.md](reflector.md)

**Safe, auto, paths, sends**
- D-111 The session policy travels in a settings file: [permissions.md](permissions.md) (amended by D-580)
- D-224 Credentials stay closed: [permissions.md](permissions.md)
- D-275 One access rule: [permissions.md](permissions.md) (amended by D-528, D-580)
- D-479 One read boundary, writes under auto, the foreground gate for barge-in: [permissions.md](permissions.md) (amended by D-523, D-580)
- D-488 The send tools check in two steps themselves: [permissions.md](permissions.md) (amended by D-553, D-580, D-586, D-592)
- D-504 System 1 holds every default Claude Code tool under `auto`: [permissions.md](permissions.md) (amended by D-509, D-523, D-580)
- D-523 System 1 and the agents hold the tools for work beside the owner: [permissions.md](permissions.md) (amended by D-580)
- D-526 Jarvis's one-way tools reach the permission classifier: [permissions.md](permissions.md) (amended by D-580)
- D-528 Jarvis keeps what it makes in its workspace: [permissions.md](permissions.md) (amended by D-580, D-589)
- D-580 A tool states what it does, one object answers for paths, and `safe` changes nothing: [permissions.md](permissions.md)
- D-592 A Mac call acts on what the owner approved and was shown, and a stopped act says what left: [permissions.md](permissions.md)

**The Mac apps as tools**
- D-286, D-308 The `mac` package covers the apps' scripting surface: [mac.md](mac.md) (amended by D-586, D-588, D-590)
- D-292 The focus keeper gives the front back: [mac.md](mac.md) (amended by D-592)
- D-301 `--` follows every osascript script: [mac.md](mac.md)
- D-478 System 1 carries the full Mac set behind ToolSearch: [mac.md](mac.md) (amended by D-488, D-544, D-580, D-586)
- D-485 The Mac tools as a stdio MCP server: [mac.md](mac.md) (amended by D-488, D-580, D-586)
- D-486 The Terminal tools: [mac.md](mac.md) (amended by D-526, D-538, D-586)
- D-487 Safari upload through the page: [mac.md](mac.md) (amended by D-588)
- D-524 Chrome is ready when its extension is on the bridge: [mac.md](mac.md) (amended by D-584)
- D-538 terminal_run opens its tab in the background: [mac.md](mac.md) (amended by D-586)
- D-551 Mail drafts: open, add text, close saved or unsaved, list, delete by id: [mac.md](mac.md) (amended by D-553, D-588, D-590)
- D-552 Mail mailboxes read like a file; threads from headers: [mac.md](mac.md) (amended by D-588, D-590, D-592)
- D-553 Mail sends only a listed draft: [mac.md](mac.md) (amended by D-588, D-592)
- D-586 A Mac tool states its arguments once, and a Mac app is one folder: [mac.md](mac.md) (amended by D-588, D-590)
- D-588 Mail and Safari are declared apps: [mac.md](mac.md) (amended by D-590)
- D-590 Every Mac app is a declared app: [mac.md](mac.md)

**The screen**
- D-458 The submitted turn shows when System 1 starts on it: [ui.md](ui.md) (amended by D-578)
- D-495 The transcript is the main view; tool calls are collapsible blocks: [ui.md](ui.md) (amended by D-496, D-503, D-514, D-578)
- D-496 The Brain view draws the parts that remain: [ui.md](ui.md) (amended by D-514)
- D-503 The transcript draws the owner as You and the owner's name comes from the owner: [ui.md](ui.md) (amended by D-578)
- D-517 The redesigned views; agents carry a title: [ui.md](ui.md) (amended by D-518)
- D-518 Selection copies to the clipboard; interruptions draw as a line: [ui.md](ui.md)
- D-534 Tool rows appear as System 1 calls the tool: [ui.md](ui.md)

**Start, reload, settings, machine, helpers, logging, tests**
- D-091 Every loop ends, and the loop watch reports a stall: [app.md](app.md) (amended by D-584)
- D-103 The log records events; words live at DEBUG: [app.md](app.md) (amended by D-547)
- D-104 Downloads and dependencies are pinned: [app.md](app.md) (amended by D-582)
- D-185 Tests check deterministic code: [app.md](app.md)
- D-201 Builders and a lifecycle compose the application: [app.md](app.md)
- D-204 Control events stay; telemetry drops its oldest: [app.md](app.md)
- D-231, D-233 The suite runs on two workers, each test time-limited: [app.md](app.md)
- D-298 `config/local.yaml` loads by itself: [app.md](app.md) (amended by D-584)
- D-470 Global keys for interrupt and mute: [app.md](app.md) (amended by D-582)
- D-473 One toolkit for helper processes: [app.md](app.md) (amended by D-582)
- D-520 A bundled plugin and one `jarvis init` for new installs and upgrades: [app.md](app.md) (amended by D-522, D-549, D-582)
- D-522 One skills folder, the owner's plugin; init asks before touching CLAUDE.md: [app.md](app.md)
- D-535 One `jarvis` command starts the clone from any folder: [app.md](app.md)
- D-547 Logging: a health log and a debug record: [app.md](app.md) (amended by D-584)
- D-549 `jarvis init` holds the folders, the section and the checks: [app.md](app.md) (amended by D-587)
- D-582 What differs by computer is one record: [app.md](app.md)
- D-584 Settings are what one may want to set: [app.md](app.md)

**The reflex: the first sound of a reply**
- D-560 The reflex: a content-free opener that plays first when the turn commits: [reflex.md](reflex.md) (amended by D-561, D-563, D-564, D-566, D-567, D-584)
- D-564 The reflex is a speak gate and a class head; a family fallback plays when the class is unsure: [reflex.md](reflex.md) (amended by D-566, D-567, D-584)
- D-566 Reflex v3: sentence segments, the assistant's previous line and a sympathy class: [reflex.md](reflex.md) (amended by D-567, D-584)
- D-567 Reflex v3.1: MLP heads, backchannel silence, sharp labels, twins and long turns: [reflex.md](reflex.md) (amended by D-584)
