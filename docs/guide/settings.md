# Settings

All defaults live in `config/jarvis.yaml`, each with a short comment. Your own settings go in
`config/local.yaml`, which Jarvis reads at every start on top of the defaults. Write only what
you want different, with the section name on its own line and the setting indented under it:

```yaml
listen:
  idle_s: 600
tts:
  voice: alba
```

`config/local.yaml` overrides `config/jarvis.yaml` key by key: each setting you write replaces
that one default, and every setting you leave out keeps its default. Only the exact keys listed
on this page count. A misspelled or unknown key is ignored without a message, so check each
name against this page. Save the file and start Jarvis again for a change to take effect. A
list, such as `access.deny_read`, replaces the default list whole.

## Files and permissions

| Setting | Default | What it does |
| --- | --- | --- |
| `paths.wiki_dir` | `~/Documents` | the root folder Jarvis reads, as a full path or beginning with `~` |
| `access.deny_read` | passwords, keys, `.env` and shell files | folders and files Jarvis never reads; `~` is your home folder, `**` everything inside |
| `claude.permissions` | `safe` | `safe` reads only; `auto` lets System 1 and the agents change files anywhere in the root outside the deny list |
| `claude.tool_timeout_s` | `60` | seconds one tool call of System 1 or an agent may run; a longer call is stopped, answers that it stopped, and the reply goes on |
| `responder.mcp_servers` | `{}` | external MCP servers Jarvis holds beside his own tools, by name; Fusion 360's add-in is `fusion360: {type: http, url: "http://127.0.0.1:27182/mcp"}`, and its tools are his while Fusion runs |

## Mac apps

Each switch is `false` by default. Set it to `true` to use that app.

| Setting | App |
| --- | --- |
| `automation.calendar` | Calendar and Reminders |
| `automation.mail` | Mail |
| `automation.music` | Apple Music |
| `automation.spotify` | Spotify |
| `automation.safari` | Safari |
| `automation.whatsapp` | WhatsApp |
| `automation.books` | Apple Books |
| `automation.iwork` | Pages, Keynote and Numbers |
| `automation.terminal` | Terminal: windows opened in a folder, lines entered in a window, a window's text read (`automation.terminal_read_chars` bounds one read) |
| `automation.screen` | looking at your screen, typing at your cursor, the clipboard |
| `automation.chrome` | Chrome, through the Claude in Chrome extension |

## The Mac tools in Claude Code

`jarvis-mac-mcp` serves the Mac tools of the section above to any Claude Code session over stdio,
under the server name `jarvis-mac`. Register it once from the repository folder:

```
claude mcp add --scope user jarvis-mac -- uv run --project /Users/your-name/jarvis jarvis-mac-mcp
```

Every app is on except Chrome and the screen tools. A YAML file passed as `--config <file>`
changes the defaults; it names only the keys it changes:

```yaml
owner: Alex
timezone: Europe/Berlin
read_folders: [~/Documents]
write_folders: [~/Documents/Work]
deny: ["~/.ssh/**", "**/.env"]
automation:
  mail: false
  whatsapp: false
```

The send tools check in two steps, in Jarvis and in this server alike. A call without
`confirm` stages the send: it returns the full preview (recipient, account, subject, text,
attachments; for Safari the form and its fields) and a one-time code bound to exactly that
content, valid for 10 minutes. The client shows you the preview, and after your yes it calls the
same tool with the same arguments and `confirm` set to the code. A wrong, expired or used code,
or changed content, refuses with a line that says which.

The server marks `mail_send`, `mail_redirect`, `whatsapp_send`, `whatsapp_send_file`,
`safari_submit` and `safari_click` with the MCP hints `destructiveHint` and `openWorldHint`.
`safari_click` sends only when the click submits a form. Every other tool, delete included, runs
at once. `terminal_run` and `terminal_type` run any command; `ask` is the `permissions.ask` list in
the client's Claude Code settings, and a tool named there prompts before each call, so add them
to `ask` when a session should check with you first.

## Listening and voice

| Setting | Default | What it does |
| --- | --- | --- |
| `listen.name` | `Jarvis` | his name: the word that wakes him and the name he uses |
| `listen.idle_s` | `300` | seconds of quiet after which he stops listening until you say his name |
| `listen.wake_threshold` | `0.5` | the address classifier's probability (0 to 1) at which a sentence holding his name speaks to him: it wakes him from mute, and a typed line during his reply cuts in. Higher wakes him less often by mistake and misses more calls |
| `listen.wake_sound` | `/System/Library/Sounds/Glass.aiff` | the on sound: his name or the mute key wakes him, or transcription starts. A full path to an existing file, written out from `/`; `null` switches both sounds off |
| `listen.wake_sound_gain_db` | `0` | the loudness of both sounds in decibels; a negative number is quieter |
| `listen.transcription_sound` | `true` | `true` plays the on sound when a recording starts and the off sound when the key ends it; `false` plays no sound there, and his listening sounds stay as set |
| `listen.off_sound` | `derived` | the off sound: the mute key mutes him, or the transcription key ends transcription. `derived` is the on sound a minor third lower, made at every start; a full path plays that file instead |
| `turns.step_wait_s` | `60.0` | the longest your new words wait for a tool call that is executing in the reply they interrupt; past it the call is cancelled |
| `turns.commit_silence_s` | `1.0` | the silence after your last word at which your turn commits and his reply starts to play; speech inside it takes the reply back; raise it to give a slow speaker more room before his reply starts, lower it for a quicker reply |
| `reflex.enabled` | `false` | a short fitting first line ("Good morning, sir.", "Yes, sir.") chosen from your whole utterance at every pause, played first when the turn commits |
| `reflex.gate_threshold` | `0.605` | how sure the gate must be that your words want a reply before a first line plays; the shipped value is the lowest at which the gate fires on at most 5% of the real silence turns in cross-validation by conversation, each fold trained on four fifths of the real turns and scored on the held-out fifth (`uv run python tools/train_reflex.py` prints the value and the table). Raise it for fewer first lines, lower it for more |
| `reflex.class_threshold` | `0.4` | how sure the class head must be of the kind of your words before its phrase plays; below it, the fallback of the most likely family plays ("Mm, I see, sir.", "One moment, sir.", "Very well, sir.") |
| `reflex.long_words` | `30` | an utterance of at least this many words draws the long phrase of its class ("That's a lot to think through, sir. Give me a moment.") where the class has one |
| `reflex.window_words` | `350` | the number of words of an utterance the model reads: its first 175 and last 175 words, or the whole utterance at 350 words or fewer; `null` reads the whole utterance |
| `reflex.window` | `head_tail` | which words the model reads when `window_words` cuts an utterance: `tail` the last words, `head_tail` the first and the last halves |
| `audio.input_device` | `null` | the microphone, by name or number; `null` uses the Mac's default |
| `tts.output_device` | `null` | the speaker, by name or number; `null` uses the Mac's default |
| `tts.voice` | `stuart_bell` | his voice, a name from the Pocket TTS voice set |
| `tts.engine` | `pocket` | `pocket`, or `qwen` for the voice in `config/voices` |
| `speech.speak_queue_s` | `30.0` | the most audio, in seconds estimated from characters, that his queued spoken paragraphs hold; his next paragraph waits until playback has made room |
| `audio.echo_cancel` | `true` | Jarvis removes his own voice from the microphone, on any microphone and speaker, so any voice above the room's sound can stop him while he speaks; other sound, such as music, keeps its volume. `false` runs the same audio helper with the canceller off: the microphone reaches Jarvis as heard, through the high-pass filter, and he stops listening while he speaks |
| `audio.echo_dump` | `false` | each stretch of playback saves the microphone, Jarvis's own signal and the cleaned audio as three WAV files under `data/echo_dumps/`, newest `audio.echo_dump_keep` kept |
| `audio.echo_dump_keep` | `100` | the echo dump folders kept: diagnostic recordings, about 1 MB per span |
| `audio.utterance_dump` | `false` | each utterance saves its audio, its speech start and stop times, its partial transcripts and its final text under `data/utterance_dumps/`, for turn-taking measurements |
| `audio.utterance_dump_keep` | `500` | the utterance dump folders kept |
| `audio.noise_suppression` | `false` | switches the echo canceller's noise suppression on for the cleaned microphone |
| `audio.stream_latency` | `null` | the latency of the speaker-and-microphone stream in the audio helper: `low`, `high` or seconds; `null` keeps PortAudio's default; a larger value gives the audio callback more time between blocks; each playback span logs a WARNING `audio timing` line when the callback ran late, the output clock stepped, the speaker played a gap or a garbage collection paused |
| `audio.barge_in_ms` | `300` | while Jarvis speaks, a voice that passes the foreground gate stops him once the speech heard within the last 1.5 seconds adds up to this many milliseconds, so a voice broken into short bursts counts as one; a lower value reacts to shorter sounds, such as a cough |

## Optional models

`uv run jarvis fetch-models` installs the default set: Parakeet (speech to text), the memory
embedder and the Pocket voice. One more model downloads by name.

| Model | Command | What it is for | Switch on |
| --- | --- | --- | --- |
| `qwen` | `uv run jarvis fetch-models qwen` (about 1.8 GB) | the Qwen3-TTS voice cloned from `config/voices` | `tts.engine: qwen`; `tts.qwen_size` picks `small` or `large` |

With `tts.engine: qwen` and the model absent, Jarvis stops at start and names the command.

## Time

| Setting | Default | What it does |
| --- | --- | --- |
| `time.timezone` | `null` | the timezone he lives in, such as `Europe/Berlin`; `null` uses the Mac's |

## Models

| Setting | Default | What it does |
| --- | --- | --- |
| `claude.roles.responder` | `sonnet` | the model he talks with: `haiku` is quicker, `sonnet` deeper; any role also takes a full model id such as `claude-sonnet-5` |
| `responder.effort` | `medium` | how hard he thinks before he speaks: `low`, `medium` or `high` |
| `responder.thinking` | `adaptive` | `adaptive` lets the model think before it speaks; `disabled` answers at once |
| `responder.tool_search` | `true` | his tools load on demand through `ToolSearch`, each when he first reaches for it |
| `responder.always_loaded` | `mute`, `chime`, `reload`, `lexicon_correct`, `hold_intention`, `drop_intention`, `recall_thread` and the 14 `safari_*` tools | these tools' schemas load with every session, beside the rest of his tools, which load through `ToolSearch` |
| `claude.roles.memory` | `sonnet` | the model of the reflector |
| `claude.roles.exchange` | `haiku` | the model that summarises the tool calls of each exchange |

## Memory

| Setting | Default | What it does |
| --- | --- | --- |
| `memory_file.enabled` | `true` | the reflector runs at each quit, at each handover, and at a normal start in the background; a reload runs none |
| `memory_file.shutdown_timeout_s` | `300` | seconds the quit waits for the last pass, a guard against a hung connection |
| `memory_file.max_chars` | `160000` | the size guard of `data/memory/MEMORY.md` (about 40k tokens); a pass result over it is refused |
| `memory_file.max_turns` | `400` | the most recent turns one pass reads |
| `memory_file.budget_usd` | `1.0` | the usage cap of one pass |

To run System 1 on Sonnet 5 without thinking, put these lines in `config/local.yaml`:

```yaml
claude:
  roles:
    responder: claude-sonnet-5
responder:
  thinking: disabled
```

## Screen, sessions and log

| Setting | Default | What it does |
| --- | --- | --- |
| `ui.mode` | `plate` | `plate` for the full screen with the chip drawing, `lines` for plain lines of text |
| `ui.typed_as_spoken` | `false` | in `--text`, each typed line reaches System 1 as a spoken turn: the same framing and context lines, and the voice tool set with `mute`, which in text mode records the request and does nothing else |
| `ui.global_keys` | `interrupt: option+cmd+grave`, `mute: ctrl+cmd+m` | Shortcuts that work from any app and under any keyboard layout, with no macOS permission. Modifiers `ctrl`, `option`, `cmd`, `shift`, then one key by physical position (letters, digits, `space`, `grave`). `grave` is the key left of Z on an ISO keyboard. `transcribe` has no default: binding it (for example `transcribe: ctrl+cmd+z`) switches transcription on. A map with some of the names registers those, and `null` switches all of them off. Control+Option is VoiceOver's modifier pair; the defaults leave it free. |
| `sessions.enabled` | `true` | Jarvis reaches your Claude Code sessions |
| `sessions.poll_s` | `5.0` | seconds between looks at the session list while a message you sent waits |
| `sessions.resync_s` | `60.0` | seconds between his regular checks of the session list |
| `sessions.debounce_s` | `0.2` | seconds of quiet after the session list changes before he reads it |
| `sessions.start_wait_s` | `3.0` | seconds a message you sent watches whether the session starts its turn |
| `sessions.read_max` | `10` | the most messages he reads back from a session at once |
| `agents.max_running` | `16` | the most agents that start or run at once, a guard against runaway parallelism, and the number of cores; each runs a Claude Code process of about 210 MB |
| `agents.keep_s` | `600` | seconds a finished agent keeps its card and its core before it moves to Recent on the Tasks page |
| `agents.model` | `sonnet` | the model of every agent |
| `agents.effort` | `medium` | the effort of every agent |
| `agents.tool_search` | `true` | an agent's Jarvis tools load on demand |
| `agents.read_count` | `5` | the entries Jarvis reads from an agent by default |
| `agents.read_max` | `30` | the most entries he reads from an agent at once |
| `agents.read_chars` | `2000` | the characters of one agent entry he reads |
| `skills.owner_plugin_dir` | `null` | the plugin folder that holds your skills in its `skills` folder, every session loads it and the reflector writes the skills it learns into it; `null` selects `data/plugin` (created by `jarvis init`), a full path points at your own plugin root; a git repository around it keeps the history of the pass's writes; see [Skills](features.md#skills) |
| `logging.debug` | `false` | `true` adds `debug.log` beside `jarvis.log`, with every DEBUG line of the run |
| `logging.keep_days` | `14` | a log file whose last write is older is deleted, at rotation and at start |
| `logging.max_total_mb` | `2048` | `data/logs/` is trimmed oldest first to this size |
| `logging.file_mb` | `50` | each log file rotates at this size and when the local date changes; `max_total_mb` holds at least four files of this size |
| `logging.heartbeat_min` | `15` | minutes between the `Health:` lines of `jarvis.log` |

`jarvis.log` holds the health of each run at INFO: its start, the readiness of each system, a `Health:` line every `logging.heartbeat_min` minutes, and its stop. `debug.log` holds the decisions with the values they compared, state changes, model calls with their sizes and timings, and each tool's name, outcome and duration. The only text in `debug.log` is the transcript that speech recognition returns for what you said. Replies, tool arguments and results, and memory text stay out of both files; your conversation is kept in the turn log. Both files are readable only by you.

`personality.preset` names the character preset, `jarvis` by default. The preset is
`config/presets/<preset>.md`: front matter holding the aliases of his name, then one essay of
plain words, which is his constitution. Jarvis reads that file at each session, so an edit reaches
the next one. The default standing preferences are `config/presets/<preset>.preferences.md`, read
beside it.
`config/lexicon.yaml` lists names he spells right in what he hears.

## Starting options

| Command | What it does |
| --- | --- |
| `uv run jarvis` | the normal start, with voice |
| `uv run jarvis --text` | typing only, answers as text |
| `uv run jarvis --config other.yaml` | reads `other.yaml` in place of `config/local.yaml` |
| `uv run jarvis --data-dir /Users/your-name/jarvis-data` | keeps his database and logs in that folder |
| `uv run jarvis fetch-models` | downloads the models again, keeping what is there |
| `uv run jarvis fetch-models --list` | prints each model's state, folder and source; downloads nothing |
| `uv run jarvis init --data-dir PATH` | runs the first-install steps against the data folder `PATH` |

Ctrl-D or Ctrl-C closes Jarvis.
