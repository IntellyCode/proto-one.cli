# Features

Everything here works by asking Jarvis in your own words. The example sentences show one way to
ask; any wording with the same meaning works.

Each feature ends with what it asks for: its switch in `config/local.yaml`
([Settings](settings.md) shows how to set one), the macOS permission it needs, and whether a
step waits for your yes. A macOS permission goes to the app Jarvis runs in, usually Terminal.
macOS asks the first time; you can also turn it on in System Settings, Privacy & Security, then
quit Terminal and open it again. The last section, [Safety and access](#safety-and-access),
explains what Jarvis may read, write and do.

## Conversation and memory

Jarvis remembers your conversations as short notes: what was discussed, who said it, why it
mattered. He brings them up when they fit.

- "Remember that the meeting moved to Thursday." He keeps your exact words.
- "What do you remember about Anna?"
- "Forget what I said about the trip." He can bring it back: "Restore that memory."
- "That's wrong, the meeting is on Friday." He corrects the memory and keeps the old version.
- "Why do you think that?" He names the memories and pages his belief comes from.
- "What's on your mind?" He tells you the thoughts that wait for a good moment.
- "This is off the record." The following conversation stays out of his memory until you say
  "back on the record" or the conversation ends.

While he speaks, any voice above the room's sound stops him, from the first moment of a reply:
he removes his own voice from what the microphone hears, and your music and calls keep their
volume. When you repeat his name before it works, the garbled forms he heard join his lexicon as aliases of his name at the next
curation pass; a single-word form may sound up to 0.8 from his name, and a phrase of several
words keeps the ordinary limit.

Asks for: the Microphone permission, asked at the first start. Always on.

## People

Jarvis knows people by their voice. The first voice he hears for about six seconds is you, the
owner. He tells speakers apart sentence by sentence; a sentence he cannot place carries the label
Unknown, and a sentence under a second long, such as "Jarvis.", joins the speaker of a longer
sentence spoken with it, keeping Unknown when no such sentence is there. His reply starts at once, and each check of whether the owner is speaking waits up to
1.5 seconds for the speaker labels to settle. A short reply such as "Yes." takes the voice
of the sentence spoken with it in one breath, or, right after he spoke to someone, that person's
voice when it sounds like theirs.

- "I'm Anna." He calls you by that name.
- "This is my daughter, Maria." He creates a new person and learns her voice.
- Guests he hears without a name are temporary; he forgets them after the conversation.
- "That was me, not Maria." He moves those words to the right person.
- "Forget my voice." He learns it afresh from new speech.
- "Forget me." He deletes that person.

Asks for: the Microphone permission. Always on.

## Your files

Jarvis reads everything inside his root folder, minus the closed places of the deny list
([Getting started](getting-started.md#2-give-jarvis-your-files) shows how to set both).

- "Find my notes on the garden." He searches file names and contents through the Mac's own
  search.
- "What's in my Downloads folder?" He lists it, newest first.
- "Remember that the tax papers are in Documents/Taxes." Next time he finds them at once.

Asks for: `paths.wiki_dir`, the root folder. Changing files also needs `claude.permissions: auto`
and the folder named in your request.

## Background jobs

A larger piece of work runs as a background job, a worker, while you keep talking: reading
documents, research on the web, writing code or documents, and work in your Mac apps. The result
comes back the moment the room is quiet. While you speak, it rides with your turn, so Jarvis
answers you and adds the news; when you start speaking before Jarvis's first word, Jarvis stays
silent and raises it at the next natural moment.

- "Read the three reports in my Work folder and tell me where they disagree."
- "Look this up and tell me only when I ask." He keeps the result until you ask for it.
- "Stop that job." "Do it again, more thoroughly."
- "Stay with me while I work on this presentation." A companion job stays open and waits for
  your next words.

Each job gets a name on screen, Core 1, Core 2 and so on. Press Ctrl-W for the Work view: it
lists the jobs, and Enter opens one so you see each step live. Type in the input line there to
send that job a message; it reads it at its next step. Esc goes back. In the Recent list (Tab),
`r` resumes an ended job.

Asks for: nothing extra for reading. Web search is on through `workers.allow_web`. A job that
changes files needs `claude.permissions: auto` and your own words naming the folder.

## Reading on his own

Between conversations Jarvis reads in his root folder on his own and tells you when he finds
something worth saying.

- "Read more about solar panels." He turns part of his reading toward that idea.
- "What are you reading about?"
- "Stop reading for now." "Start reading again."

Asks for: `heartbeat.enabled` (on by default). He reads nothing in the quiet hours,
`heartbeat.quiet_start` to `heartbeat.quiet_end`, 22:00 to 06:00 by default.

## Overnight and the morning briefing

- "Sleep on this question." A worker thinks it over during the quiet hours.
- "What's in my briefing?" The morning briefing holds what he read and noticed overnight, the
  answers to the night's questions, and what is due today.

A pass whose slot came while he was stopped runs in the background at the next start. A restart in
the middle of a pass runs only the jobs still missing.

Asks for: Jarvis running overnight. Always on.

## Things he says later

- "At five, remind me to call the bank." Jarvis says it aloud at five, while he runs.
- "When we talk about the garden, remind me about the seeds." He brings it up with the topic.
- "What are you holding for later?" "Drop that reminder."

Asks for: nothing extra. For a reminder on your phone, use Reminders below.

## Calendar and Reminders

- "What's on Tuesday?" "Add dinner with Anna on Friday at eight."
- "Remind me on my phone to buy milk tomorrow." "Mark that reminder done." "Flag it."
- New calendars and reminder lists, renaming them, changing their colour.

Asks for: `automation.calendar: true`. The Calendars and Reminders permissions; flagging a
reminder also asks for Automation of Reminders. Deleting an event, a reminder, a calendar or a
list waits for your yes.

## Mail

- "Any new mail?" "Read me the email from the bank."
- "Reply that I agree." "Move it to Archive." "Mark it read."
- "Show me my drafts." Mail rules, signatures and account options too.

Asks for: `automation.mail: true`. Automation of Mail, and Accessibility for writing in a Mail
window. Sending and deleting wait for your yes.

## Music and Spotify

- "Play some jazz." "Pause." "Next song." "Turn it down." "Play it on the kitchen speaker."
- "Make a playlist called Sunday and add this song." "Love this song."
- "Play this album on Spotify."

Asks for: `automation.music: true` for Apple Music, `automation.spotify: true` for Spotify, and
Automation of each app. Deleting a playlist or removing a song from one waits for your yes.

## Safari

- "Open the weather page." "Read me this article." "What tabs do I have open?"
- "Fill in the form with my address." "Find my bookmark for the bank."

Jarvis opens his pages in his own Safari window in the background, so your front window stays
yours.

Asks for: `automation.safari: true`. Automation of Safari, and in Safari itself "Allow
JavaScript from Apple Events" (in the Develop menu, which Safari shows once Settings, Advanced, "Show features for web
developers" is on, or Settings, Developer in recent versions).
Reading bookmarks asks for Full Disk Access. Submitting a form, a click that buys, sends, posts
or deletes, closing your own tabs and running page scripts wait for your yes.

## WhatsApp

- "Read my last messages from Maria." "Which chats do I have?"
- "Send Maria: I'll be late." "Send her the photo from my Desktop." "Call Maria."

Asks for: `automation.whatsapp: true` and the WhatsApp desktop app. Accessibility, and
Automation of System Events. Every send and every call waits for your yes.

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
happen only in the folders you named for the job, so writing also needs
`claude.permissions: auto`. Moving a document to the Trash waits for your yes.

## Your screen

- "Look at my screen and help me with this form."
- "Type this where my cursor is." "Copy that to the clipboard."
- "Paste what I say into this field." Jarvis types your words at the cursor of the app in front,
  so he works as a transcriber in any text field.

The screen job stays with you while you work, and its tools stay open for ten minutes after you
last spoke.

Asks for: `automation.screen: true`. Screen & System Audio Recording for looking, Accessibility
for typing, and Automation of System Events.

## Transcription

- Press Control+Command+Z, or say "Jarvis, transcribe what I say from now on."

Jarvis mutes himself, the status bar reads `transcribing`, and everything the microphone hears is
typed at your cursor in the app in front, one piece at each pause, each followed by a space. When
something other than text clearly holds the focus, such as a button, a list or a Finder window, the
pieces collect on the clipboard instead, for you to paste later; after `listen.transcribe_collect_s`
quiet seconds (30) the next words start a fresh collection. Press Control+Command+Z again to end it:
what you collected goes in at the cursor when a field holds the focus, and he stays muted. Say his
name with a comma ("Jarvis, fix that sentence") and transcription ends, he listens again, and those
words go to him. The on sound plays when it starts, and the off sound when the key ends it.

Asks for: `automation.screen: true` and Accessibility for typing.

## Chrome

- Any job in Chrome: "Book the table on the restaurant's website."

Asks for: `automation.chrome: true` and the Claude in Chrome extension installed in Chrome.
Chrome opens in the background on the first use.

## The show panel

A job can show you something in a small floating window: a picture, a chart, a web page or a 3D
model. The window keeps its place and size, and the content scales as you resize it. Esc or the
close button puts it away; "show that again" brings it back. Jobs can save what they show, open
it again later and export it as a file.

Asks for: nothing extra. Always on; `show.area` sets the panel's size.

## Your Claude Code sessions

When you run Claude Code yourself, in the terminal or in an editor, Jarvis can reach those sessions.

- "Which Claude sessions are open?"
- "Tell the session in my website folder to run the tests." The message runs after the
  session's current turn, and Jarvis tells you when the session replies. A session with
  background agents or commands still running gets a second notice when all its work is done.
  A message you asked for goes out at once. A message that started elsewhere, such as an idea of
  Jarvis's own, a line from a task's result, or a second thought that reached the reply, is read
  back to you first and goes out after your yes.
- "Tell me when that session is done." Jarvis watches any session, whoever started its turn, and
  says so once when the session turns idle, when it closes, or that it finished without a reply.
- "What did that session last say?" Jarvis reads the session's latest message; a count and an
  offset page through earlier messages, and `from_start` counts from the session's first message.
- "Stop that session and tell it to fix the header instead."

Asks for: `sessions.enabled` (on by default). `sessions.poll_s`, `sessions.resync_s`,
`sessions.debounce_s`, `sessions.start_wait_s`, `sessions.idle_grace_s` and
`sessions.read_max` tune it; see [Settings](settings.md).

## Skills

Your own Claude Code skills are Jarvis's skills. He lists them in his menu, names the ones a
task needs when he starts it, and hands a worker the skill's text. When you ask him to change one
of them, a worker edits it.

- "Use my orchestrator skill for this."
- "Change my weekly report skill to open with the figures."

Asks for: `skills.owner_plugin_dir` set to your plugin folder.

## Hearing names right

- "I said Klibanoff, not Klee." He hears it right from then on.
- "That was Jarvis, not Narvis." A misheard form of his own name joins his lexicon at once, however
  far it sounds from the name.
- For many names at once, add them to `config/lexicon.yaml`, one `term` each, with the misheard
  forms under `aliases`.

## The screen and its keys

The screen has three views. Ctrl-B opens the Brain, a drawing of a chip whose blocks light up as
the parts of Jarvis work; click a block to open its view. Ctrl-T opens the Transcript, the whole
conversation, one line per speaker until a pause of five seconds or another speaker, with the words being heard and spoken at the bottom. Ctrl-W opens the Work view
with the jobs. The ← and → keys move between views while the input line is empty, Esc moves
between the input line and the view, and M in a view mutes him. Speaking over Jarvis stops him. Option+Command+` stops him from any app and Control+Command+M
toggles his mute.

The transcript shows your words as soon as Jarvis starts on them, dim until they are final. Your
words stay on screen when Jarvis sets the reply aside while the live line shows the words after
them; the cut point "…" on Jarvis's line shows a reply that your voice or the key cut. The status bar shows three slots joined by "·": the audio (`listening`, `speaking`, `typing`,
`closing`, `transcribing` while transcription types your words into a field, or `quiet`, which a
muted microphone also shows beside the MUTED mark; that mark reads TRANSCRIBING while transcription
is on), the mind (`thinking` while Jarvis generates and no audio plays) and the hands (`working`
while a tool or a worker runs). Three empty slots read `idle`, and slots combine, as in `listening ·
thinking` or `speaking · working`.

Ctrl-R, or "Jarvis, reload", restarts him with the newest code once the room is quiet, and the
conversation carries on. Ctrl-R resumes quietly; a reload Jarvis asked for himself resumes with
him speaking. Ctrl-D, or "Jarvis, shut down", closes him.

## Safety and access

**Reading.** Jarvis reads files inside one folder, the root, set in `paths.wiki_dir`. Every
subfolder of the root is open to him. The deny list, `access.deny_read`, keeps places closed
even inside the root: by default your passwords and keys, `.env` files and the shell settings
files. Add a folder there to keep it private.

**Writing.** Jarvis changes files only through a background job, and only in the folders you
name for that job in your own words, inside the root or a folder in `workers.trusted_folders`.
This needs the permission mode `auto`:

- `claude.permissions: safe`, the default, makes every part of Jarvis read-only.
- `claude.permissions: auto` lets a job you ask for write in the folders you named. His talking
  mind, his second thought and his own reading stay read-only. A job Jarvis starts himself stays
  read-only.

A typed "yes" confirms a waiting action as well as a spoken one.

**What waits for your yes.** Every send, call and delete: emails, WhatsApp messages and calls,
deleted events, reminders, calendars, lists and playlists, documents moved to the Trash, Safari
form submits and weighty clicks, closing your Safari tabs, and page scripts. Jarvis reads the
step back to you in full and acts on your yes. Without a yes within ten minutes
(`automation.approval_s`) he drops it.

**What stays on your Mac.** Hearing, speech, voice recognition and the memory search run on the
Mac. His memory, his notes and the log live in the `data/` folder inside `jarvis`. What he
thinks and says goes through Claude on your Claude subscription, so the words of the
conversation and the files a job reads travel to Claude to be answered. Each Mac app joins only
when you switch it on.
