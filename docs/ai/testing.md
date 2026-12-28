# Testing and conventions

**Gate.** `uv run ruff format src tests tools`, `uv run ruff check src tests` clean, `uv run pytest -q` green. `tests/<pkg>/test_<file>.py`
tests `src/jarvis/<pkg>/<file>.py`; names are sentences of behaviour. `-n 2` workers (D-231, `research/notes/r7_tests_g.md`); 60 s
per test, 600 s for `models`, `sdk`, `perf` (D-233), which the default run deselects.

**Waits.** No test sleeps. A wait is a condition (`until`), a loop drain (`drain()` in
`tests/turns/fakes.py`) or a virtual clock advance. Absence checks drain first, then read the
subscription's queue.

**Fakes.** `tests/fakes/`: `FakeClaudeGateway` (scripted sessions per role), `FakeSdkSession`,
`FakeRunSink`, `FakeEmbedder`, `stand_in_helper.py`. Each package keeps `conftest.py`, `fakes.py`,
`samples.py`. Synthetic audio and images only; the microphone opens only when the owner runs Jarvis.

**What tests cover.** Deterministic code and the contract each package offers (D-185); prompt
wording only through guards (negations, banned terms, `{owner}`). One behaviour test per
user-visible contract; the suite stays small and fast.

**Running the real thing.**
- Text mode: `uv run jarvis --text --data-dir <scratch>` on a copy of `data/`, every write path
  (skills folder included) pointed at scratch. This is the base of the self-improvement sandbox.
- `tools/run_dialogue.py`: a scripted text conversation through the real app, recorded under
  `<data-dir>/harness`; `tools/latency_report.py` reads it.
- `tools/voice_harness.py`: the real app with recorded audio as microphone and a silent sink.
- `tools/tui_harness.py`: the TUI to SVG at named states.
- Live model tests (`-m sdk`) run by hand; a full-Jarvis test replays Denis's own turns from the
  turn log and stops at its first action tool, so nothing touches the live Mac.

**Style.** Type hints; pydantic across boundaries; `loguru` with `{}`; Google docstrings in the
present tense, positive; no `#` comments; one class per file, constants above, private functions
below; dependencies (including `now` and `sleep`) through the constructor; validation at the
boundary, model replies parsed defensively; Python 3.13 forms; line length 100.
