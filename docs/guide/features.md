# Features

Everything here works by asking Jarvis in your own words. The example sentences show one way to
ask; any wording with the same meaning works.

Each feature ends with what it asks for: its switch in `config/local.yaml`
([Settings](settings.md) shows how to set one), the macOS permission it needs, and whether a
step waits for your yes. A macOS permission goes to the app Jarvis runs in, usually Terminal.
macOS asks the first time; you can also turn it on in System Settings, Privacy & Security, then
quit Terminal and open it again. The last section, [Safety and access](#safety-and-access),
explains what Jarvis may read, write and do.

Jarvis starts in `safe` mode: he reads, looks and remembers. Everything on this page that changes,
sends, deletes, runs or calls needs `claude.permissions: auto`.

## Conversation

Jarvis answers in place, acts through his tools, and hands longer work to Claude Code. Every voice
he hears is the owner's, yours, and a typed line is yours too. Every turn is kept in his turn log.

Jarvis speaks through one tool, `speak`, one paragraph per call: each sentence plays as he writes
it, and his transcript entry grows with the words as they sound. Text he writes outside `speak`
stays his own. When you start talking while he writes or speaks, he stops at once and his
session keeps exactly what happened: your words, the actions that finished and the speech you
heard. Paragraphs he had not yet said and calls that had not started are gone from it, and the
message that carries your next words tells him which words you heard of the reply you stopped.

A sound and a word count differently. While Jarvis prepares an answer, or between two of his
sentences, a sound holds him back: words take the floor and stop the reply, and a cough or a knock
lets him go on. While his voice plays, a voice above the room's sound for `audio.barge_in_ms` stops
him. He removes his own voice from what the microphone hears, and your music and calls keep their
volume.

Jarvis waits for you as long as you keep speaking. Each pause sends him everything you have said since his last committed turn, as one message, and what he started to write for the earlier pause is taken back. His tools wait: a tool he calls before your turn commits runs once it commits and never runs when you go on. Once his reply has started, your next words stop it the moment they arrive: a tool call that is running finishes and keeps its result, and a call that has not started never runs.

Your turn commits after `turns.commit_silence_s` (one second) of silence; his reply starts to play
then, and speech inside that second takes it back. With `reflex.enabled`, a small model on your
Mac reads your whole utterance at every pause and picks a short first line when one fits: a greeting for
the time of day ("Good morning, sir."), "Yes, sir." when you call him, "On it, sir." after a
request, "Understood, sir." after an instruction, "Good question, sir." before a quick answer,
"That's a lot to think through, sir. Give me a moment." before a long question, "You're welcome,
sir." after thanks, "Goodbye, sir." and "Good night, sir." when you leave. The line plays from a clip rendered at
startup, and he continues behind it without saying it again. The model reads your words
sentence by sentence together with his previous line, so "yeah" after "Shall I send it?" lets
him go ahead, "yeah" after a question gets "I see, sir.", and a trouble you share gets "I'm
sorry to hear that, sir." A closing "okay" after his result, a stray word and a thought you have
not finished get no first line; a typed line gets none either. `turns.commit_silence_s` sets the silence
before any reply starts. When the model is unsure which kind of words these are, the most likely
family plays a general line ("Mm, I see, sir.", "One moment, sir." or "Very well, sir."). The phrases live in
`config/presets/jarvis.reflex.yaml`.

While he is muted, his name wakes him when the sentence around it speaks to him ("Jarvis, what
time is it?", "Thanks, Jarvis.") and leaves him muted when it mentions him ("I told Jarvis
yesterday", "Hey Max, have you seen what Jarvis is doing?"). A small model on your Mac judges the
sentence, the same for any name you give him.

Asks for: the Microphone permission, asked at the first start. Always on.

## Your files

Jarvis reads everything inside his root folder, minus the closed places of the deny list
([Getting started](getting-started.md#2-give-jarvis-your-files) shows how to set both).

- "Find my notes on the garden." He finds files by name and reads their contents.
- "What's in my Downloads folder?" He lists it, newest first.

Asks for: `paths.wiki_dir`, the root folder. Changing files also needs `claude.permissions: auto`.

## Longer work

A larger piece of research, such as reading several documents or searching the web, goes to an
agent that Jarvis starts and that reports back to him when it is done. Code and other builds go
to a Claude Code session of yours.

- "Read the three reports in my Work folder and tell me where they disagree."

Asks for: nothing extra for reading. Writing files needs `claude.permissions: auto`.

## Things he says later

- "At five, remind me to call the bank." Jarvis says it aloud at five, while he runs.
- "When we talk about the garden, remind me about the seeds." He keeps it with that subject's
  thread and brings it up there.
- "What are you holding for later?" "Drop that reminder."

Asks for: nothing extra. For a reminder on your phone, use Reminders below.

## Calendar and Reminders

- "What's on Tuesday?" "Add dinner with Anna on Friday at eight."
- "Remind me on my phone to buy milk tomorrow." "Mark that reminder done." "Flag it."
- New calendars and reminder lists, renaming them, changing their colour.

Asks for: `automation.calendar: true`. The Calendars and Reminders permissions; flagging a
reminder also asks for Automation of Reminders.

## Mail

- "Any new mail?" "Read me the email from the bank."
- "Reply that I agree." "Move it to Archive." "Mark it read."
- "Show me my drafts." Mail rules, signatures and account options too.

Asks for: `automation.mail: true`. Automation of Mail, and Accessibility for writing in a Mail
window. A send shows you its preview and waits for your yes.

## Music and Spotify

- "Play some jazz." "Pause." "Next song." "Turn it down." "Play it on the kitchen speaker."
- "Make a playlist called Sunday and add this song." "Love this song."
- "Play this album on Spotify."

Asks for: `automation.music: true` for Apple Music, `automation.spotify: true` for Spotify, and
Automation of each app.

## Safari

- "Open the weather page." "Read me this article." "What tabs do I have open?"
- "Fill in the form with my address." "Find my bookmark for the bank."

Jarvis opens his pages in his own Safari window in the background, so your front window stays
yours.

Asks for: `automation.safari: true`. Automation of Safari, and in Safari itself "Allow
JavaScript from Apple Events" (in the Develop menu, which Safari shows once Settings, Advanced, "Show features for web
developers" is on, or Settings, Developer in recent versions).
Reading bookmarks asks for Full Disk Access. Submitting a form, and a click on a submit control,
wait for your yes.

Files go up through the page: "upload my CV to this form" reads the file under the read rules,
hands it to the page's file input (or drops it on a drop zone) and reads the input back to confirm.
Safari stays in the background; the form stays unsent until you say so.

## Terminal

- "Open a Terminal in the repo and run git status." "Start Claude in the thesis folder."
- "Type yes in that window." "What does that Terminal window say?"

Jarvis opens a Terminal tab in the folder in the background and runs the command in it, `claude`
included; your focus stays where it is, and the tab stays yours ("Bring up the Terminal" shows
it). Running a command needs `claude.permissions: auto`, where Claude Code's permission check
judges it first. He reads a window's text: the end of its scrollback,
up to 20,000 characters.

Asks for: `automation.terminal: true` and Automation of Terminal.

## Showing a window

- "Show me the Safari window." "Bring up the Terminal." "Show me the Pages document."

Jarvis brings forward the window he worked in: his own Safari window, the Terminal window he last
used, or the front window of Mail, WhatsApp, Pages, Keynote, Numbers, Books, Music, Calendar,
Reminders or Notes. The app's content stays as it is.

## WhatsApp

- "Read my last messages from Maria." "Which chats do I have?"
- "Send Maria: I'll be late." "Send her the photo from my Desktop." "Call Maria."

Asks for: `automation.whatsapp: true` and the WhatsApp desktop app. Accessibility, and
Automation of System Events. Every send shows you its preview and waits for your yes.

## Apple Books

- "What books do I have by Tolstoy?" "What's in chapter three?" "Read me chapter three."
- "Show my highlights from that book."

Jarvis reads the text of books you added yourself, EPUB and PDF. For a store-bought book he
reads its title, author, progress and your highlights.

Asks for: `automation.books: true`. macOS may ask to let Terminal read data of other apps; click
Allow.

## Pages, Keynote and Numbers

- "Read the presentation I have open." "What does the budget spreadsheet say for March?"
- "Make a new document in Projects." "Export the slides as PDF." "Save it as a Word file."

Asks for: `automation.iwork: true` and Automation of each app. Creating, saving and exporting
happen inside the root, so writing needs
`claude.permissions: auto`.

## Your screen

- "Look at my screen and help me with this form."
- "Type this where my cursor is." "Copy that to the clipboard."
- "Type 'see you at eight' into this field." Jarvis types the text at the cursor of the app in
  front.

Asks for: `automation.screen: true`. Screen & System Audio Recording for looking, Accessibility
for typing, and Automation of System Events.

## Transcription

Transcription is off until you bind its key: add `transcribe: ctrl+cmd+z` (or any combination)
under `ui.global_keys` in `config/local.yaml`.

- Press the key and speak; press it again when you are done.

The first press starts a recording: Jarvis mutes himself, the status bar reads `transcribing`, and
a small badge appears, three brass dots in a dark pill that rise with your voice and rest when you
are silent. While you speak, Parakeet transcribes in the background, and every sentence that has
held steady (it ends in `.`, `?` or `!`, another word follows it, and it reads the same in two
partials in a row) is kept and its audio let go, so the end comes quickly. The second press
transcribes what is left, puts the whole text on the clipboard and pastes it once with
Command-V into whatever holds the focus; the text stays on the clipboard. The badge runs a light
across its dots while the last part transcribes, gathers them when the text goes in, and hides.
Drag the badge anywhere on the screen outside the menu bar and the Dock; it comes back where you
left it (`data/badge.json`). Jarvis stays muted after a recording, and unmuting him ends one. The
on sound plays when a recording starts, and the off sound when the key ends it;
`listen.transcription_sound: false` silences both.

### Transcription without Jarvis

`uv run jarvis --transcription` gives you the transcription key on its own. Press it, speak,
press it again: the text is pasted where your cursor is and stays on the clipboard. Ctrl-C quits.
Nothing is sent to Claude, nothing is recorded to disk, and your word list
(`data/lexicon.yaml`) corrects the text as usual.

The microphone stays open while the program runs, and only what you say during a recording is
heard.

It needs, in `config/local.yaml`:

```yaml
ui:
  global_keys:
    transcribe: ctrl+cmd+z
```

It also needs the Parakeet weights (`uv run jarvis fetch-models parakeet`) and Accessibility for
your terminal (System Settings, Privacy & Security, Accessibility).

`listen.wake_sound` sets the start and stop sound, `listen.transcription_sound: false` silences
it, `audio.input_device` picks the microphone.

One Jarvis runs on a data folder at a time: voice, `--text` or `--transcription`.

Asks for: Accessibility for the terminal app that runs Jarvis, for the paste.


## Chrome

- Any job in Chrome: "Book the table on the restaurant's website."

Asks for: `automation.chrome: true` and the Claude in Chrome extension installed in Chrome.
Chrome opens in the background on the first use, and the first use waits until the extension
is connected.

## Your Claude Code sessions

When you run Claude Code yourself, in the terminal or in an editor, Jarvis can reach those sessions.

- "Which Claude sessions are open?"
- "Tell the session in my website folder to run the tests." The message goes out at once and
  runs after the session's current turn; sending only sends.
- "Tell me when that session replies" or "tell me when that session is done." `watch_session`
  holds one watch per session: `reply` says so once on the session's next reply text, busy or
  idle; `idle` says so once when the session turns idle, with its latest report, and at once
  when it is idle already. A new watch replaces the earlier one, and a closed session ends it.
- "What did that session last say?" Jarvis reads the session's latest message; a count and an
  offset page through earlier messages, and `from_start` counts from the session's first message.
- "Stop that session and tell it to fix the header instead."
- "Which Claude sessions did I work in lately?" Jarvis lists the stored sessions, open or closed,
  newest first, each with its title, folder, last activity, last prompt and the opening of its
  latest reply; a folder limits the list to one project. To continue one, he opens a Terminal in
  the session's folder and runs `claude --resume <id>` there.

Asks for: `sessions.enabled` (on by default).

## Skills

Jarvis and the agents he starts load skills from two plugin folders, each a folder that holds a
`skills` folder:

- The built-in `plugin/` in the repository holds Jarvis's own skills, `landau-thinking` and
  `skill-template`. The reflector never writes there.
- Your plugin folder, `skills.owner_plugin_dir`, defaults to `data/plugin` (`jarvis init` creates
  it with `skills/` and a manifest named `owner`; `--data-dir` moves it).

To use skills you already have, set `skills.owner_plugin_dir` in `config/local.yaml` to the plugin
root of your skills folder, a folder that holds `skills/`. To share `~/.claude/skills` and
nothing else from `~/.claude`, make a folder that holds one link, `skills`, to it:

```
mkdir -p ~/JarvisPlugin && ln -s ~/.claude/skills ~/JarvisPlugin/skills
```

Then set `skills.owner_plugin_dir` to `/Users/your-name/JarvisPlugin`. The reflector creates and
edits skills in this folder: it changes only skills Jarvis created, your own skills change on
your explicit instruction, and a git repository around the folder keeps the history. At each
session open the log holds one line, `Skills loaded: ...`, with the plugin roots and the skills.

- "Use my orchestrator skill for this."

Asks for: `skills.owner_plugin_dir` for your own skills; the bundled skills need nothing.

## Long work in the background

Quick things Jarvis does at once. Longer research, a search across many files, a calculation, he
hands to an agent, a Claude Code helper of his own that runs in the background while you
talk. Small changes Jarvis makes himself; a larger build goes to a Claude Code session of yours. He says it is running. A finished task is silent and he keeps the result until
you ask. When an agent asks a question, Jarvis answers it himself when the conversation or his
memory holds the answer; a question only you can answer reaches you as a chime, or as "do you
have a moment?" once the floor is free, and waits until you ask when you prefer that. Say "tell me
when it is done" and he tells you the result once the room is free; say "ping me" and you hear the
on sound, once `listen.wake_sound` names one.

- "Find the three newest PDFs in Downloads, in the background."
- "What did it find?"

## Agents

An agent is a Claude Code helper Jarvis opens for one task and holds himself. It finds,
reads, runs, writes inside Jarvis's folder under `claude.permissions: auto`, and reports. It works
on Sonnet at medium effort with Claude Code's Read, Glob, Grep, WebSearch, WebFetch, Skill and
ToolSearch, under `claude.permissions: auto` also Bash, Write, Edit and NotebookEdit, Jarvis's reading tools for Safari, Mail, Calendar, Reminders, Books and WhatsApp
chats, and your skills, and it knows your facts and standing preferences. Up to sixteen agents run
at once (`agents.max_running`), each holding one core (Core 1, Core 2, ...) and lighting its tile of the Brain's GPU. Jarvis starts, reads, messages, interrupts, stops and
deletes agents. An agent decides how to do its task when a wrong choice is cheap to undo and notes
the assumption in its report. For a question that needs what Jarvis or you hold it calls
`escalate`: a question that blocks nothing carries a default the agent continues on, and a
blocking question ends the agent's turn, so the answer wakes it. Agents and their reports and open questions are kept in
`data/agents/agents.json`. An agent holds its core while it runs and for ten minutes after it finishes
(`agents.keep_s`), then moves to Recent on the Tasks page and frees the core; with every core held,
a new agent takes the core of the finished agent idle longest. A message to an agent that finished, stopped,
failed or sits in Recent wakes it, from you in its view or from Jarvis through `agent_message`: it
takes the lowest free core; while every core runs an agent, Jarvis says how many run, and you
wait or stop one. Agents work in `data/run/agents`, so their Claude
Code sessions stay out of your `claude --resume` lists, and they read anywhere under Jarvis's root. Every agent tool takes
`Core 3`, the agent's name or its id, and `agent_list` shows the agents with a core as
`Core N · title · status` and the recent ones as `recent · title · finished <time> ago`. A reload or restart stops the agents that were working; they return as stopped agents that
wake from their sessions on a message, and Jarvis hears at start which ones stopped mid-work.

A message or an answer waits in the agent's inbox until the agent takes it up, whatever the agent
is doing then; a working agent takes it in its running turn. When the agent's session cannot open
(usage spent, no connection) or its query ends in an error, Jarvis says so, and what waits goes
along with your next message, after a restart too. A question stays open until the agent has its
answer, and a newer answer replaces one that still waits.

## Memory

Jarvis remembers you through one file, `data/memory/MEMORY.md`, which he reads whole at the start
of every session and after each handover. His reflector, a Sonnet session beside him that
holds the bundled plugin's `landau-thinking` and `skill-template` skills, reads the conversation at each quit, each
handover and each normal start, and replies with edits: it replaces, appends to a section,
deletes or rewrites a section of the file, and writes its threads and skills in the same reply. A reload runs no pass; its turns wait for the next
quit, handover or start. The file has four sections (`config/prompts/memory_shape.md` is the
source): Facts (what stays true until it changes), Standing preferences (each with its scope,
recorded when you say "from now on", "always" or "I prefer", or when it recurs), Recent (at most
15 dated lines on what is going on lately; its oldest lines fold into Facts when they became
standing, or merge with their neighbours), Mistakes (corrections outside every skill, each with
its context). A request for the moment ends with its
conversation, and Jarvis acts first unless a standing preference says otherwise. The first start
without the file writes it with its four headings and no entries.

Each subject you discuss keeps its own thread: a file under `data/memory/threads/open/` while the
subject stands unsettled, or under `closed/` once it ended clear with its next step known. A
thread opens with a one-line subheading and a Summary, then holds what the subject is, why you care,
how it is done when known, the edge cases you settled, where it stands, what is still open, and
your words verbatim with their date and time. Jarvis sees the thread index in every session and
loads a thread whole with `recall_thread` when you return to its subject. A wish or a defect you
raise is a thread too, marked under `## Kind` as `wish` or `defect`. A thread closes when its discussion ends with the next step known, when its action is done, or when the next step is yours alone. A reply you expect by a date keeps its thread open until that date; when silence should prompt Jarvis, it holds a timed intention for that date.

The manner of speech lives in the Standing preferences section as well.
`config/presets/<preset>.preferences.md` holds the defaults, one line per scope. Each prompt reads
the defaults under `# How you speak and act by default`, then MEMORY.md whole under `# What you
remember about <owner>`: your Standing preferences refine the defaults and decide wherever they
differ.
The defaults read each part of your turn as a task, a question or thinking aloud: a task gets
the act, a question gets its answer first, and thinking aloud gets a partner who says back what
he hears or pushes on the weakest point. When you correct how he read a turn, the correction
joins your Standing preferences and refines the reading.

The same pass forms a skill, in your skill template in your plugin folder's `skills/` folder
(see [Skills](#skills)), when a kind of task recurs across conversations (`config/prompts/reflector.md`
holds the rule). Corrections of that kind enter the skill as mistake entries.
The reflector reads each preference and mistake against three fixed texts sent in its message: the
character preset `config/presets/<preset>.md` under `# The character`, the responder prompt
`config/prompts/responder.md` under `# The responder brief`, and the default preferences
`config/presets/<preset>.preferences.md` under `# How you speak and act by default`. A lesson those texts
already state is written as a reference to them, and your line for a default's scope refines that
default. A lesson that contradicts a fixed text is marked `[Overrides: ...]` in the file.
When `skills.owner_plugin_dir` sits inside a git repository you already have, each pass first commits your uncommitted edits as
`Owner edits`, then commits every skill it writes as its own commit by `Jarvis <jarvis@localhost>`
with a one-line summary; the history shows who changed what. Jarvis creates no repository.

- "No, address Ben by his first name and sign with just Denis."
- "Add to my writing style skill: short sentences."

The pass keeps a list of the skills it created in `data/memory/skills.json` and edits those
freely; your own skills change only when you tell Jarvis to change one by name. [Skills](#skills)
shows how his sessions load them.

Asks for: nothing; `memory_file.enabled` switches it off.

### Interpretations (experimental)

With `experimental.interpretation.enabled: true` Jarvis thinks about how the two of you work
together: every night at 22:00, while he is running and your Mac is awake, and when you ask. He
picks the subjects worth thought and writes an interpretation on each, under `data/memory/interpretations/`.
He knows them in every session, brings one up when the moment suits, opens one for you to read and
write into, and closes a subject when you say it is settled. Talk goes on while he thinks. He
tells you how far a run is and stops it when you ask; a stop, a reload or a quit keeps the interpretations
saved by then. It uses Opus
([Settings](settings.md)).

- "Think about how we work together." / "What's on your mind?"
- "How far are you?" / "Stop thinking about it."
- "Open it." / "That one does not matter."

Asks for: `experimental.interpretation.enabled`.

### Off the record

- "Off the record." / "Forget what I just said." / "Back on the record."

Jarvis takes the conversation off the record: from your word until you go back on, Jarvis
or the conversation ends, every turn, yours and his, stays in the
conversation and out of his memory.
"Forget what I just said" takes your last remark and his reply to it off the record too. Speech
that Jarvis answers with nothing, meant for someone else, stays out of memory as well.

## Hearing names right

- Say how he heard a word and what you meant ("you heard nation, I said Knightian"); Jarvis teaches
  the transcript the word, and every later sentence carries the right spelling.
- What you teach him lives in `data/lexicon.yaml`, one `term` each, with the misheard forms under
  `aliases` and the forms that stay as heard under `blocked`. Jarvis adds each correction as a new
  entry at the end and keeps the rest of the file as you wrote it. Entries of one term add up, and
  where two disagree about a word, the lower one wins.
- Edit the file as you like; it is read at start. An entry he cannot read is left out and named on
  the screen with its line. While the file as a whole is unreadable, he hears with the shipped
  words and tells you a correction is not saved. Your word wins over `config/lexicon.yaml`.
- One word a line in `data/lexicon_known.txt` keeps that spelling as heard.

Telling Jarvis your name ("I'm Tavros") records it as the owner's name through the `owner_name`
tool; every prompt carries it from the next session, after a reload or a handover.

## The screen and its keys

Every hint line names the fold key as `ctrl+o fold/unfold`. The Transcript and the agent view hold a text column of up to 160 cells. Text selected with the mouse in any view is copied to the macOS clipboard and the status bar shows a dim `copied` for a second; in the Transcript and the agent view the copy holds the content of the selected rows, lines that wrapped on screen joined into one line with single spaces, real line and paragraph breaks kept, and the labels and times left out.

The screen opens on the Brain (Ctrl-B), the first view, to the left of the Transcript (Ctrl-T). The
Transcript shows the whole conversation under the labels You and Jarvis, one line per speaker
until a pause of five seconds or another speaker, with a blank line before each change of speaker and before the tool blocks that follow a turn, with the words being heard and spoken at the
bottom. Each tool call Jarvis makes shows as a one-line block, a triangle,
the tool's name and its arguments, from the moment Jarvis calls the tool: the block carries `●`
while the tool runs and takes `✓` or `✕` when the result returns; a click opens a block to show its result and collapses it
again, and Ctrl-O opens every block, or collapses every block when all are open; the scroll
position stays where it is. With the Transcript focused (Esc) Tab and Shift-Tab choose another
block and Enter opens it. The Tasks page (Ctrl-G, the third tab) shows each agent with a core as a framed card one slot tall. The top edge
carries `Core N · title` on the left and the status on the right (`● running 1m12s`, `◐ asks 40s`, `✓ done`); the
inside holds the agent's latest thought or, once it is done, the first sentences of its result, then its current
action (`▸ Tool  object`). From 120 cells wide the cards of odd cores stack in the left column and those of even cores in
the right column, each column laid out on its own; below that one column holds them all. Ctrl-O doubles the selected
card to two slots, showing the last steps and the whole thought or result, which scrolls inside the card. The frame
brightens on hover, turns brass while the agent asks and bright ink on the selected card. A click selects a card and a
double-click or Enter opens the agent. The agents that finished more than ten minutes ago sit under the heading Recent as
an inbox grouped by Earlier today, Yesterday, This week and Older, newest first; an item holds the status mark, the
title, the finish time and the first sentence of the result, and
Ctrl-O shows the whole result. A click selects an item, a double-click or Enter opens it, and typing in its view wakes it.
Esc moves focus between the prompt and the page; Up and Down select within a column of cards and then
the items, Left and Right move to the card at the same height in the neighbouring column, Ctrl-X interrupts the
selection, Ctrl-K stops it and Delete or Backspace deletes it after a second press. One dim hint line names the keys.
An open agent fills the page: a header line (a `← Back` button, then Core N, title, status, model, time), a `Now` block
with its current activity, a `Brief` block with its task (a click on it unfolds and folds the Brief alone; Ctrl-O unfolds and folds it with the tool blocks), the live conversation
under the labels Core N, You and Jarvis, the agent's text as markdown with its LaTeX formulas as Unicode, and the input
line `type to Core N`. An interruption of a turn draws as the dim line `✕ interrupted` without a label. A turn of the agent that opens with tool calls shows its first tool line on the label's row. The
prompt writes to the agent; Ctrl-X interrupts it, Ctrl-K stops it and Esc or the `← Back` button returns to the page.
Every agent has a title, a few words in your terms that Jarvis writes when he starts it (`agent_start` takes `task`,
`title` and `name`); cards, Recent items, the agent view's header, the Transcript and `agent_list` show it, and an agent
stored without one shows its name with spaces and a capital.
The Tasks tab turns brass while an agent runs. In the
Transcript an agent shows as its `agent_start` block, headed with its core and title, which turns to
`Core N finished`, `asks`, `stopped` or `failed` as the agent proceeds. The status bar reads
`working` while agents run and `asks N` while N wait for an answer. Speech goes to Jarvis. The prompt `❯` sits at the bottom. The Brain is a drawing of a chip whose
blocks (performance cores, GPU, system cache, enclave, audio ADC and DAC, power manager) light up
as the parts of Jarvis work; click the voice or ear block to open the Transcript. The ← and →
keys move between views while the input line is empty, Esc moves between the input line and the
view, and M in a view mutes him. Speaking over Jarvis stops him. Option+Command+` stops him from any app and Control+Command+M
toggles his mute.

The transcript shows your words as soon as Jarvis starts on them, dim until they are final. Your
words stay on screen when Jarvis sets the reply aside while the live line shows the words after
them; the cut point "…" on Jarvis's line shows a reply that your voice or the key cut. The status bar shows three slots joined by "·": the audio (`listening`, `speaking`, `typing`,
`closing`, `transcribing` while a transcription recording runs, or `quiet`, which a
muted microphone also shows beside the MUTED mark; that mark reads TRANSCRIBING while transcription
is on), the mind (`thinking` while Jarvis generates and no audio plays) and the hands (`working`
while a tool runs). Three empty slots read `idle`, and slots combine, as in `listening ·
thinking` or `speaking · working`.

Ctrl-R, or "Jarvis, reload", restarts him with the newest code once the room is quiet, and the
conversation carries on. Ctrl-R resumes quietly; a reload Jarvis asked for himself resumes with
him speaking. Ctrl-D, or "Jarvis, shut down", closes him.

## Safety and access

**Reading.** Jarvis reads files inside one folder, the root, set in `paths.wiki_dir`. Every
subfolder of the root is open to him. The deny list, `access.deny_read`, keeps places closed
even inside the root: by default your passwords and keys, `.env` files and the shell settings
files. Add a folder there to keep it private. His file tools and his Mac tools follow the same
root and deny list.

**Writing.** Jarvis changes files anywhere in his root outside the deny list, under the
permission mode `auto`:

- `claude.permissions: safe`, the default, makes every part of Jarvis read-only: he reads, opens
  and scrolls, and keeps his own memory and reminders to you. Changing and sending tools are
  absent, as are Chrome and external MCP servers.
- `claude.permissions: auto` gives him every tool and lets him write wherever he reads.

**His workspace.** Jarvis keeps what he makes in `data/workspace/`, readable always and writable
under `auto`. The rest of `data/` stays closed to him.

**What waits for your yes.** Every send: emails, WhatsApp messages and files, and Safari form
submits (all under `auto`; `safe` has no send). Jarvis shows you the send in full, with its recipient, account, subject, text and attachments.
Your yes, typed or spoken, makes him call the tool again with its one-time code, and the send
goes out; the code lapses after 10 minutes. Under `claude.permissions: auto`, Claude Code's permission
check judges each terminal command, page script, page click, send, delete and call before it runs,
and an act it declines comes back to Jarvis with its reason. Every other step runs when you ask for it.

**What stays on your Mac.** Hearing, speech and the judging of a
sentence that names him run on the Mac. The log and
his state live in the `data/` folder inside `jarvis`. What he thinks and says goes through Claude
on your Claude subscription, so the words of the conversation and the files he reads travel to
Claude to be answered. Each Mac app joins only when you switch it on.
