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
| `claude.permissions` | `safe` | `safe` reads only; `auto` lets jobs change files in the folders you name |
| `workers.trusted_folders` | `[]` | extra folders outside the root where jobs may work |
| `workers.allow_web` | `true` | jobs search and read the web |
| `workers.max_concurrent` | `16` | the most background jobs that run at the same time |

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
| `automation.screen` | looking at your screen, typing at your cursor, the clipboard |
| `automation.chrome` | Chrome, through the Claude in Chrome extension |
| `automation.approval_s` | seconds a send or delete waits for your yes (default 600) |
| `automation.confirm` | how he hears your yes (default `general`): the latest turn since the read-back confirms; `general` takes a yes in a voice that sounds like yours when your own turn ended within `approval_s` seconds before the read-back, `strict` takes a yes in your clearly recognised voice |

## Listening and voice

| Setting | Default | What it does |
| --- | --- | --- |
| `listen.name` | `Jarvis` | his name: the word that wakes him and the name he uses |
| `listen.idle_s` | `300` | seconds of quiet after which he stops listening until you say his name |
| `listen.wake` | `general` | the rule that judges his name: `general` accepts a comma after the name, or a sentence mark after it with a comma or sentence mark before it; `strict` accepts a comma after the name |
| `listen.wake_sound` | `/System/Library/Sounds/Glass.aiff` | the on sound: his name or the mute key wakes him, or transcription starts. A full path to an existing file, written out from `/`; `null` switches both sounds off |
| `listen.wake_sound_gain_db` | `0` | the loudness of both sounds in decibels; a negative number is quieter |
| `listen.off_sound` | `derived` | the off sound: the mute key mutes him, or the transcription key ends transcription. `derived` is the on sound a minor third lower, made at every start; a full path plays that file instead |
| `listen.transcribe_collect_s` | `30` | in transcription mode with something other than text clearly in focus, the pieces collect on the clipboard for one paste later; speech after this many quiet seconds starts a fresh collection |
| `audio.input_device` | `null` | the microphone, by name or number; `null` uses the Mac's default |
| `tts.output_device` | `null` | the speaker, by name or number; `null` uses the Mac's default |
| `tts.voice` | `stuart_bell` | his voice, a name from the Pocket TTS voice set |
| `tts.engine` | `pocket` | `pocket`, or `qwen` for the voice in `config/voices` |
| `audio.echo_cancel` | `true` | Jarvis removes his own voice from the microphone, on any microphone and speaker, so any voice above the room's sound can stop him while he speaks; other sound, such as music, keeps its volume. `false` runs the same audio helper with the canceller off: the microphone reaches Jarvis as heard, through the high-pass filter, and he stops listening while he speaks |
| `lexicon.name_max_distance` | `0.8` | how far from his name a misheard form may sound (0 to 1) and still become an alias of it; other terms keep `lexicon.alias_max_distance` |
| `audio.echo_dump` | `false` | each stretch of playback saves the microphone, Jarvis's own signal and the cleaned audio as three WAV files under `data/echo_dumps/`, newest 20 kept |
| `audio.noise_suppression` | `false` | switches the echo canceller's noise suppression on for the cleaned microphone |
| `audio.stream_latency` | `null` | the latency of the speaker-and-microphone stream in the audio helper: `low`, `high` or seconds; `null` keeps PortAudio's default; a larger value gives the audio callback more time between blocks; each playback span logs a WARNING `audio timing` line when the callback ran late, the output clock stepped, the speaker played a gap or a garbage collection paused |
| `audio.barge_in_ms` | `300` | while Jarvis speaks, a voice that passes the foreground gate stops him once the speech heard within the last 1.5 seconds adds up to this many milliseconds, so a voice broken into short bursts counts as one; a lower value reacts to shorter sounds, such as a cough |
| `reflection.cut_in` | `true` | his second thought may stop a sentence to correct it |

## Optional models

`uv run jarvis fetch-models` installs the default set: Parakeet (speech to text), the voiceprint
model that recognises who speaks, the memory embedder and the Pocket voice. Two more models
download by name.

| Model | Command | What it is for | Switch on |
| --- | --- | --- | --- |
| `qwen` | `uv run jarvis fetch-models qwen` (about 1.8 GB) | the Qwen3-TTS voice cloned from `config/voices` | `tts.engine: qwen`; `tts.qwen_size` picks `small` or `large` |
| `vision` | `uv run jarvis fetch-models vision` | the face and pose models of the camera code, which is off | none yet |

With `tts.engine: qwen` and the model absent, Jarvis stops at start and names the command.

## His own reading

| Setting | Default | What it does |
| --- | --- | --- |
| `heartbeat.enabled` | `true` | he reads in your folder between conversations |
| `heartbeat.quiet_start`, `heartbeat.quiet_end` | `"22:00"`, `"06:00"` | the night hours when he reads nothing on his own |
| `time.timezone` | `null` | the timezone he lives in, such as `Europe/Berlin`; `null` uses the Mac's |
| `sleep.daily_at` | `"03:30"` | the local time of the daily memory pass; a daily or weekly pass whose time passed while he was closed runs at the next start |

## Models

| Setting | Default | What it does |
| --- | --- | --- |
| `claude.roles.responder` | `sonnet` | the model he talks with: `haiku` is quicker, `sonnet` deeper; any role also takes a full model id such as `claude-sonnet-5` |
| `responder.effort` | `medium` | how hard he thinks before he speaks: `low`, `medium` or `high` |
| `responder.thinking` | `adaptive` | `adaptive` lets the model think before it speaks; `disabled` answers at once |
| `claude.roles.worker` | `opus` | the usual model of a background job; each job may pick another |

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
| `ui.global_keys` | `interrupt: option+cmd+grave`, `mute: ctrl+cmd+m`, `transcribe: ctrl+cmd+z` | Three shortcuts that work from any app and under any keyboard layout, with no macOS permission. Modifiers `ctrl`, `option`, `cmd`, `shift`, then one key by physical position (letters, digits, `space`, `grave`). `grave` is the key left of Z on an ISO keyboard. A map with some of the names registers those, and `null` switches all of them off. Control+Option is VoiceOver's modifier pair; the defaults leave it free. |
| `sessions.enabled` | `true` | Jarvis reaches your Claude Code sessions |
| `sessions.poll_s` | `5.0` | seconds between looks at the session list while a message you sent waits |
| `sessions.resync_s` | `60.0` | seconds between his regular checks of the session list |
| `sessions.debounce_s` | `0.2` | seconds of quiet after the session list changes before he reads it |
| `sessions.start_wait_s` | `3.0` | seconds a message you sent watches whether the session starts its turn |
| `sessions.idle_grace_s` | `2.0` | seconds he waits for a session to go idle after its turn ends before he reports a reply with work still running |
| `sessions.read_max` | `10` | the most messages he reads back from a session at once |
| `skills.owner_plugin_dir` | `null` | the full path of your Claude Code plugin folder, which holds a `skills` folder; every job loads its skills |
| `skills.menu_max` | `50` | the most skills his menu lists, the most recently used first |
| `show.area` | `0.2` | the share of the screen a new show panel takes |
| `logging.level` | `INFO` | `DEBUG` also writes the words heard and spoken into the log |
| `logging.tool_result_chars` | `2000` | the characters of each tool result of his two selves that the `DEBUG` log keeps |

`config/personality/core.md` describes Jarvis's character in one essay of plain words, written
by `uv run jarvis init` from a preset in `config/presets/`. Edits to his character go into the
preset file, followed by `uv run jarvis init`, which rewrites `core.md` from the preset; running
`init` again with an unchanged preset rewrites the same files. When `core.md` changes, his
starting traits follow it at the next start. The whole essay is his constitution.
`character.seed_budget_usd`
(`1.00`) caps the Claude pass that reads his starting traits and the one that writes his probe
set.
`config/lexicon.yaml` lists names he spells right in what he hears.

## Starting options

| Command | What it does |
| --- | --- |
| `uv run jarvis` | the normal start, with voice |
| `uv run jarvis --text` | typing only, answers as text |
| `uv run jarvis --no-heartbeat` | a start without his own reading |
| `uv run jarvis --config other.yaml` | reads `other.yaml` in place of `config/local.yaml` |
| `uv run jarvis --data-dir /Users/your-name/jarvis-data` | keeps his memory and logs in that folder |
| `uv run jarvis fetch-models` | downloads the models again, keeping what is there |
