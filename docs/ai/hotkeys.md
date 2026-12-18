# hotkeys: global keys

**Owns.** `GlobalKeys`: the hot-key helper process (Carbon `RegisterEventHotKey`, by virtual key
code, exclusive, no Accessibility permission) turning keys into `StopRequested(source="hotkey")`,
`MuteToggleRequested`, `TranscriptionToggleRequested`. Interrupt Option+Command+`, mute
Control+Command+M, transcribe Control+Command+Z (`ui.global_keys`). D-470.

**Tests.** `tests/hotkeys/` (4 files). Evidence: `r11_hotkeys.md`.
