# badge: the transcription badge

**Owns.** `TranscriptionBadge`: a helper process (`badge_helper.py`) running a non-activating
AppKit panel on every Space while a transcription records; JSON state lines (`recording`,
`finishing`, `pasted`, `hidden`) and levels, at most 20 a second; position remembered in
`data/badge.json`.

**Tests.** `tests/badge/` (5 files).
