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
that one default, and every setting you leave out keeps its default. A list, such as
`access.deny_read`, replaces the default list whole. Save the file and start Jarvis again for a
change to take effect.

This page lists every setting. A key Jarvis does not know, or a value it refuses, stops the start
with one line naming the key, the file and the nearest known key. A key of an earlier version that
no setting answers to any more gets one line at start and is ignored.

## Files and permissions

| Setting | Default | What it does |
| --- | --- | --- |
| `paths.wiki_dir` | `~/Documents` | the root folder Jarvis reads in, as a full path or beginning with `~` |
| `paths.data_dir` | `data` | the folder of his database, memory and logs; a relative path starts at the Jarvis folder |
| `paths.models_dir` | `models` | the folder of the local model weights |
| `paths.config_dir` | `config` | the folder of prompts, presets and voices |
| `access.deny_read` | passwords, keys, `.env` and shell files | folders and files Jarvis never reads; `~` is your home folder, `**` everything inside |
| `claude.permissions` | `safe` | `safe` reads and moves views, and changes or sends nothing of yours; `auto` serves every tool and lets System 1 and the agents change files anywhere in the root outside the deny list |
| `claude.config_dir` | `null` | the folder of the Claude login; `null` uses the Claude CLI's own |
| `claude.request_timeout_s` | `5` | seconds a reply waits for Anthropic before the request is given up |
| `claude.request_retries` | `1` | how many times such a request is tried again |
| `claude.tool_timeout_s` | `60` | seconds one tool call of System 1 or an agent may run; a longer call is stopped and the reply goes on |
| `responder.mcp_servers` | `{}` | external MCP servers Jarvis holds beside his own tools, by name; Fusion 360's add-in is `fusion360: {type: http, url: "http://127.0.0.1:27182/mcp"}` |

## Mac apps

Each switch is `false` by default. Set it to `true` to use that app.

| Setting | Default | What it does |
| --- | --- | --- |
| `automation.calendar` | `false` | Calendar and Reminders |
| `automation.mail` | `false` | Mail |
| `automation.music` | `false` | Apple Music |
| `automation.spotify` | `false` | Spotify |
| `automation.safari` | `false` | Safari |
| `automation.whatsapp` | `false` | WhatsApp |
| `automation.books` | `false` | Apple Books |
| `automation.iwork` | `false` | Pages, Keynote and Numbers |
| `automation.terminal` | `false` | Terminal: windows opened in a folder, lines entered in a window, a window's text read |
| `automation.screen` | `false` | looking at your screen, typing at your cursor, the clipboard |
| `automation.chrome` | `false` | Chrome, through the Claude in Chrome extension |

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
| `listen.wake_sound` | `null` | the on sound, played when he wakes or a recording starts: a full path such as `/System/Library/Sounds/Glass.aiff`; `null` switches both sounds off |
| `listen.wake_sound_gain_db` | `0` | the loudness of both sounds in decibels; a negative number is quieter |
| `listen.off_sound` | `derived` | the off sound: `derived` is the on sound a minor third lower; a full path plays that file |
| `listen.transcription_sound` | `true` | `true` plays the on and off sounds around a recording too |
| `turns.start_silence_s` | `0.4` | seconds of silence after which he starts to think about his reply |
| `turns.commit_silence_s` | `1.0` | seconds of silence after your last word at which your turn commits and his reply plays; speech inside it takes the reply back |
| `turns.silent_close_s` | `8.0` | seconds of silence after which an utterance he answers with nothing closes |
| `turns.backchannel_ms` | `800` | while he prepares a reply, a sound running this long counts as you speaking; a shorter one, such as "mm-hm", is judged once it stops |
| `turns.step_wait_s` | `60.0` | the longest your new words wait for a tool call of the reply they interrupt; then the call is cancelled |
| `reflex.enabled` | `false` | a short fitting first line ("Good morning, sir.", "Yes, sir.") chosen from your whole utterance and played first |
| `audio.input_device` | `null` | the microphone, by name or number; `null` uses the Mac's default |
| `audio.echo_cancel` | `true` | Jarvis removes his own voice from the microphone, so your voice stops him while he speaks; `false` stops him listening while he speaks |
| `audio.barge_in_ms` | `300` | milliseconds of your speech, within 1.5 seconds, that stop him while he speaks; lower reacts to shorter sounds |
| `audio.foreground_margin_db` | `10.0` | how far above the room's noise a voice stands to interrupt or wake him, in decibels; lower for a quiet voice |
| `audio.min_speech_dbfs` | `-55.0` | the quietest level that counts for the same, in decibels below full scale |
| `audio.noise_suppression` | `false` | switches the echo canceller's noise suppression on |
| `audio.stream_latency` | `null` | the latency of the audio stream: `low`, `high` or seconds; larger helps against gaps in his speech |
| `audio.echo_dump` | `false` | saves microphone, speaker and cleaned audio of each playback under `data/echo_dumps/`, newest 100 kept |
| `audio.utterance_dump` | `false` | saves each utterance's audio and transcripts under `data/utterance_dumps/`, newest 500 kept |
| `tts.engine` | `pocket` | `pocket`, or `qwen` for the voice in `config/voices` |
| `tts.voice` | `stuart_bell` | his voice with `pocket`, a name from the Pocket TTS voice set |
| `tts.output_device` | `null` | the speaker, by name or number; `null` uses the Mac's default |
| `tts.pocket_volume_db` | `+12` | the loudness of the Pocket voice in decibels |
| `tts.qwen_volume_db` | `0` | the loudness of the Qwen voice in decibels |
| `tts.qwen_size` | `small` | the Qwen model: `small` or `large` |
| `tts.qwen_voice` | `jarvis` | the voice the Qwen model clones, a name in `tts.voices_dir` |
| `tts.voices_dir` | `config/voices` | the folder of voice clips and their words |
| `tts.qwen_small_model` | a folder in `models` | the folder of the small Qwen model |
| `tts.qwen_large_model` | a folder in `models` | the folder of the large Qwen model |
| `speech.paragraph_pause_s` | `1.0` | seconds of silence between two paragraphs of one reply, on average |
| `speech.speak_queue_s` | `30.0` | the most seconds of speech he queues ahead of what you hear |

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
| `time.timezone` | `null` | the timezone you live in, such as `Europe/Berlin`; `null` uses the Mac's |

## Models

| Setting | Default | What it does |
| --- | --- | --- |
| `claude.roles` | `responder`, `summary`, `memory`: `sonnet`; `exchange`, `probe`: `haiku`; `interpretation`: `opus` | the model of each role: the one he talks with, the handover summary, the reflector, the tool-call summaries, the usage check, the interpretations of `experimental.interpretation`; `haiku`, `sonnet`, `opus` or a full id such as `claude-sonnet-5` |
| `responder.effort` | `medium` | how hard he thinks before he speaks: `medium` or `high` |
| `responder.thinking` | `adaptive` | `adaptive` lets the model think before it speaks; `disabled` answers at once |
| `responder.tool_search` | `true` | his tools load on demand through `ToolSearch` |
| `responder.read_files` | `true` | he reads and searches files in his folder |
| `responder.warm_at_start` | `true` | one small request at start, so your first reply comes sooner |
| `responder.connection_line` | two lines | what he says when the connection to Claude drops; `{owner}` is your name |
| `responder.handover_at` | `500000` | conversation size in tokens at which he moves to a fresh session with a summary |
| `responder.force_at` | `800000` | size in tokens at which the move happens without a new summary |
| `responder.carry_verbatim` | `128000` | tokens of the latest conversation carried over word for word |
| `responder.context_window` | `1000000` | the context window of the responder's model, in tokens |
| `responder.summary_budget_usd` | `20.0` | the usage cap of one handover summary |
| `responder.exchange_budget_usd` | `0.10` | the usage cap of one tool-call summary |
| `usage.pause_line_until` | a line | what he says while your usage limit is spent and the reset time is known; `{owner}`, `{when}` |
| `usage.pause_line_unknown` | a line | the same while the reset time is unknown |
| `usage.probe_min_interval_s` | `600` | seconds before he first checks whether usage is back |
| `usage.probe_max_interval_s` | `3600` | the longest wait between two checks, which double up to it |
| `usage.probe_budget_usd` | `0.01` | the usage cap of one check |

To run System 1 on Sonnet 5 without thinking, put these lines in `config/local.yaml`:

```yaml
claude:
  roles:
    responder: claude-sonnet-5
responder:
  thinking: disabled
```

## Experimental

Features under trial, each off by default.

Interpretation: every night at a set time, and when you ask, Jarvis reads how the two of you work
together, picks subjects worth thought and writes an interpretation on each for you to talk over. It uses
Opus. To switch it on:

```yaml
experimental:
  interpretation:
    enabled: true
```

| Setting | Default | What it does |
| --- | --- | --- |
| `experimental.interpretation.enabled` | `false` | switches the feature on |
| `experimental.interpretation.at` | `22:00` | the local time of the nightly run |
| `experimental.interpretation.max_running` | `4` | the most interpretations written at once |
| `experimental.interpretation.budget_usd` | `15.0` | the usage cap of one session; a run opens one per interpretation and one to pick the subjects |

## Memory and word list

| Setting | Default | What it does |
| --- | --- | --- |
| `memory_file.enabled` | `true` | the reflector runs at each quit, at each handover, and at a normal start in the background |
| `memory_file.shutdown_timeout_s` | `300` | seconds the quit waits for the last pass |
| `memory_file.max_chars` | `160000` | the size guard of `data/memory/MEMORY.md`; a pass result over it is refused |
| `memory_file.max_turns` | `2000` | the most turns one pass reads, oldest first; the next pass reads on from there |
| `memory_file.budget_usd` | `1.0` | the usage cap of one pass |
| `memory.embed_model` | `mlx-community/embeddinggemma-300m-bf16` | the text embedding model that judges who a sentence speaks to |
| `lexicon.enabled` | `true` | corrects misheard names from your word list |
| `lexicon.seed` | `config/lexicon.yaml` | the file of names he spells right |
| `lexicon.max_window` | `3` | the most words one correction spans |
| `lexicon.min_chars` | `4` | the shortest word he corrects |
| `lexicon.threshold` | `0.30` | how close a word sounds and reads to a name before it is corrected; higher corrects more |
| `lexicon.common_threshold` | `0.12` | the same for everyday words |
| `lexicon.max_spelling` | `0.50` | the furthest a corrected word's spelling is from the name |
| `lexicon.margin` | `0.04` | how clearly the best name beats the next |
| `lexicon.w_spell` | `0.55` | the weight of spelling in the match |
| `lexicon.w_sound` | `0.45` | the weight of sound in the match |
| `lexicon.same_first_sound` | `true` | a correction keeps the word's first sound |

## Screen, sessions, agents and log

| Setting | Default | What it does |
| --- | --- | --- |
| `ui.mode` | `plate` | `plate` for the full screen with the chip drawing, `lines` for plain lines of text |
| `ui.show_partials` | `true` | your words appear while you speak |
| `ui.status_line` | `true` | the status line is shown |
| `ui.color_system` | `auto` | the colours of the screen: `auto`, `truecolor` or `256` |
| `ui.global_keys` | `interrupt: option+cmd+grave`, `mute: ctrl+cmd+m` | shortcuts that work from any app: modifiers `ctrl`, `option`, `cmd`, `shift`, then one key by position; bind `transcribe` to switch dictation on; `null` switches them off |
| `ui.typed_as_spoken` | `false` | in `--text`, each typed line reaches System 1 as a spoken turn |
| `sessions.enabled` | `true` | Jarvis reaches your Claude Code sessions |
| `sessions.registry_dir` | `~/.claude/sessions` | the folder where Claude Code lists its open sessions |
| `sessions.projects_dir` | `~/.claude/projects` | the folder of Claude Code's session transcripts |
| `agents.max_running` | `16` | the most agents that start or run at once |
| `agents.keep_s` | `600` | seconds a finished agent keeps its card before it moves to Recent |
| `agents.model` | `sonnet` | the model of every agent |
| `agents.effort` | `medium` | the effort of every agent |
| `agents.tool_search` | `true` | an agent's Jarvis tools load on demand |
| `skills.owner_plugin_dir` | `null` | the plugin folder with your skills in its `skills` folder, where the reflector writes too; `null` is `data/plugin`; see [Skills](features.md#skills) |
| `personality.preset` | `jarvis` | the character preset, `config/presets/<preset>.md` |
| `logging.debug` | `false` | `true` adds `debug.log` beside `jarvis.log` |
| `logging.keep_days` | `14` | a log file older than this is deleted |
| `logging.max_total_mb` | `2048` | `data/logs/` is trimmed oldest first to this size |
| `logging.file_mb` | `50` | each log file rotates at this size and at midnight; at most a quarter of `logging.max_total_mb` |

`jarvis.log` holds the health of each run at INFO: its start, the readiness of each system, a `Health:` line every 15 minutes, and its stop. `debug.log` holds the decisions with the values they compared, state changes, model calls with their sizes and timings, and each tool's name, outcome and duration. The only text in `debug.log` is the transcript that speech recognition returns for what you said. Replies, tool arguments and results, and memory text stay out of both files; your conversation is kept in the turn log. Both files are readable only by you.

The character preset is `config/presets/<preset>.md`: front matter holding the aliases of his
name, then one essay of plain words, which is his constitution. Jarvis reads that file at each
session, so an edit reaches the next one. The default standing preferences are
`config/presets/<preset>.preferences.md`, read beside it.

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
