# machine: what differs by computer

**Owns.** `Machine` (`machine.py`), a frozen record of drivers whose empty fields are features
Jarvis runs without; `this_machine(config)` (`this_machine.py`), the one reader of `sys.platform`;
and the Mac drivers in `machine/macos/`. Each protocol lives beside its user; `Machine` names them.

| Field | Protocol | Mac driver | Empty |
|---|---|---|---|
| `recognizer` | `audio/recognizer.py` | `audio.StreamingTranscriber` | voice mode ends, naming `--text`; transcription by itself ends |
| `embedder` | `memory/text_embedder.py` | `memory.Embedder` | a name counts as addressed, reflex off |
| `clipboard` | `contracts/ports/clipboard_port.py` | `clipboard.py` | no selection copy, no WhatsApp tools |
| `typer` | `audio/typer.py`, `mac/caret_typer.py` | `text_typer.py` | no transcription, Mail or screen tools |
| `keys` | `ui/keys.py` | `global_keys.py` | no global keys; transcription by itself ends |
| `badge` | `audio/badge.py` | `transcription_badge.py` | transcription runs unseen |
| `permissions` | `contracts/ports/permissions_port.py` | `permissions.py` | `init` leaves permissions out |

**Contract.** Only composition roots import `machine`: `cli`, `JarvisApp` and its builders,
`Preflight`, `ModelFetcher`, `Initializer`, `mac_mcp` and the tools. Building a `Machine` loads no
weights. An engine names its `Weights` (repository, revision, folder, whether needed), and
`ModelFetcher` and `Preflight` loop over those. A process builds one typer (`macos/caret.py`),
shared by transcription and the Mac tools.
`TranscriptionApp` is a composition root too: it takes `recognizer`, `keys` and `typer`
(all required), `badge` (optional); `Preflight` asks `permissions` for Accessibility.

**Keys.** `GlobalKeys` turns a helper's Carbon `RegisterEventHotKey` presses (virtual key codes,
exclusive, no Accessibility permission) into `StopRequested(source="hotkey")`,
`MuteToggleRequested` and `TranscriptionToggleRequested`. Settings name the keys
(`ui.global_keys`, parsed by `config/key_combination.py`); interrupt Option+Command+`, mute
Control+Command+M, transcribe Control+Command+Z. D-470.

**Badge.** `TranscriptionBadge` sends JSON state lines (`recording`, `finishing`, `pasted`,
`hidden`) and levels, at most 20 a second, to `badge_helper.py`, a non-activating AppKit panel on
every Space; its place is kept in `data/badge.json`.

## How to add a driver for another system

1. Pick one field and read its protocol; its docstrings are the contract.
2. Write one file, `machine/<system>/<driver>.py`, with a class that has those methods. Import
   the system's libraries inside the functions that use them.
3. In `this_machine.py`, under `sys.platform == "<system>"`, return `Machine(<field>=<driver>)`.
4. A recogniser or embedder also returns `Weights` from `weights`; `fetch-models` and the
   startup check follow.
5. A key or badge driver that needs its own process runs a module on `helpers.Helper`.
6. Test it over fakes in `tests/machine/`, then try `uv run jarvis` on that system.

**Decisions.** D-582.

**Tests.** `tests/machine/`, `tests/scenarios/test_machine.py`, `tests/app/test_platform_imports.py`.
Evidence: `r11_hotkeys.md`.
