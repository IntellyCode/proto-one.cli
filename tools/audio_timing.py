"""Measure Jarvis speech-to-text and text-to-speech latency on this machine.

The rig streams an utterance from `data/pause_audio/` through `StreamingTranscriber` in the way
`SpeechInput` feeds it, then loads `PocketTtsEngine` with the configured voice and measures the
engine and the `SpeechOutput.say` path over three runs. The utterance is the largest FLAC file in
`data/pause_audio/`, or a synthetic tone when that directory is empty. Samples come from the
audio and from the engine in memory; the rig runs without audio devices.

Run from the project root:

    uv run python tools/audio_timing.py
"""

import asyncio
import platform
import queue
import subprocess
import threading
import time
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile
from loguru import logger

from jarvis.audio.mic_stream import BLOCK_SIZE, SAMPLE_RATE
from jarvis.audio.streaming_transcriber import StreamingTranscriber
from jarvis.config.jarvis_config import JarvisConfig
from jarvis.contracts import SpokenClause
from jarvis.speech import SpeechOutput, speech_output
from jarvis.speech.pocket_tts_engine import PocketTtsEngine

PARAKEET_DIR = "parakeet-tdt-0.6b-v3"
TTS_SAMPLE_RATE = 24_000
RUNS = 3
DEVICE_LATENCY_MS = 55.0
WARMUP_AUDIO_S = 2.0
MIN_CLIP_BYTES = 1024
SYNTHETIC_AUDIO_S = 5.0
SYNTHETIC_PITCH_HZ = 220.0
TTS_CLAUSE = "Let me check your calendar and get back to you in a moment."


@dataclass(frozen=True)
class SttRun:
    """One streamed utterance through Parakeet."""

    first_partial_ms: float
    final_ms: float
    first_partial: str
    final: str


@dataclass(frozen=True)
class TtsRun:
    """One synthesis of the measured clause."""

    first_audio_ms: float
    synthesis_ms: float
    audio_s: float
    frames_per_s: float


@dataclass(frozen=True)
class VoiceRun:
    """One pass from clause text through `SpeechOutput.say` to the first sample."""

    first_audio_ms: float


class InstantEngine:
    """Synthesises one chunk per clause with no delay and records the texts it receives."""

    def __init__(self, _voice: str, _frames_after_eos: int | None) -> None:
        self.texts: list[str] = []

    def load(self) -> None:
        """Records the load call."""

    def synthesize(self, text: str, stop: threading.Event) -> Iterator[np.ndarray]:
        """Yields one chunk of a tenth of a second for `text`."""
        self.texts.append(text)
        yield np.ones(TTS_SAMPLE_RATE // 10, np.float32)


class RecordingPlayer:
    """Records the first audio block it receives and reports every clause played."""

    def __init__(self, _device: int | str | None, _blocksize: int) -> None:
        self.first_ts: float | None = None
        self._clauses: set[str] = set()

    def enqueue(self, _lane: str, clause_id: str, samples: np.ndarray, final: bool) -> None:
        """Records the first audio block and the clause id."""
        if not final and self.first_ts is None:
            self.first_ts = time.perf_counter()
        self._clauses.add(clause_id)

    def progress(self) -> dict[str, float]:
        """Returns every recorded clause as fully played."""
        return {clause_id: 1.0 for clause_id in self._clauses}

    def active(self) -> bool:
        """Returns False."""
        return False

    def stop(self) -> None:
        """Returns None."""
        return None

    def close(self) -> None:
        """Releases nothing."""


def main() -> None:
    """Measures both speech stages and prints the machine, the inputs and the table."""
    config = _load_config()
    audio, source, synthetic = _stt_input(_project_root() / "data" / "pause_audio")
    machine = _machine_name()
    print("Jarvis audio timing rig")
    print(f"machine: {machine}")
    print(f"python: {platform.python_version()}")
    print(f"STT input: {source}, {SAMPLE_RATE} Hz mono float32, {len(audio) / SAMPLE_RATE:.3f} s")
    print(f"STT warm-up: {WARMUP_AUDIO_S:.1f} s of the same audio, excluded from the table")
    print("TTS warm-up: one clause, excluded from the table")

    stt_runs = _measure_stt(config, audio)
    print(f'STT transcript: "{stt_runs[-1].final}"')

    tts_runs, clause, load_s = _measure_tts(config)
    print(f"TTS clause: \"{clause}\" (voice {config.tts.voice})")
    print(f"Pocket TTS load (import and weights): {load_s * 1000:.0f} ms")
    voice_runs = asyncio.run(_measure_voice_path(config))

    _print_table(stt_runs, tts_runs, voice_runs, machine, synthetic)


def _load_config() -> JarvisConfig:
    return JarvisConfig.load(_project_root() / "config" / "jarvis.yaml")


def _project_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _pick_clip(directory: Path) -> Path | None:
    """Returns the largest FLAC file over `MIN_CLIP_BYTES`, or None for an empty directory."""
    clips = [path for path in directory.glob("*.flac") if path.stat().st_size > MIN_CLIP_BYTES]
    if not clips:
        return None
    return max(clips, key=lambda path: (path.stat().st_size, path.name))


def _stt_input(directory: Path) -> tuple[np.ndarray, str, bool]:
    """Returns the STT audio, the label of its source and whether the audio is synthetic."""
    clip = _pick_clip(directory)
    if clip is None:
        return _synthetic_audio(), "synthetic tone, generated in process", True
    return _read_clip(clip), str(clip.relative_to(_project_root())), False


def _synthetic_audio() -> np.ndarray:
    """Returns a synthetic utterance-like tone at 16 kHz mono float32."""
    t = np.arange(round(SYNTHETIC_AUDIO_S * SAMPLE_RATE)) / SAMPLE_RATE
    envelope = np.hanning(len(t))
    return (0.2 * envelope * np.sin(2 * np.pi * SYNTHETIC_PITCH_HZ * t)).astype(np.float32)


def _read_clip(path: Path) -> np.ndarray:
    audio, rate = soundfile.read(path, dtype="float32")
    assert rate == SAMPLE_RATE, f"{path} is {rate} Hz"
    return audio


def _machine_name() -> str:
    chip = subprocess.run(
        ["sysctl", "-n", "machdep.cpu.brand_string"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    return f"{platform.node()} ({chip})"


def _measure_stt(config: JarvisConfig, audio: np.ndarray) -> list[SttRun]:
    transcriber = StreamingTranscriber(
        config.paths.models_dir / PARAKEET_DIR, config.audio.stt_chunk_s, config.audio.stt_context
    )
    partials: queue.SimpleQueue[tuple[float, str]] = queue.SimpleQueue()
    transcriber.start(lambda text, _words, _tokens: partials.put((time.perf_counter(), text)))
    _drain(partials)
    warmup_samples = int(WARMUP_AUDIO_S * SAMPLE_RATE)
    _stream_utterance(transcriber, audio[:warmup_samples], partials)
    _drain(partials)
    runs = []
    for index in range(RUNS):
        run = _stream_utterance(transcriber, audio, partials)
        runs.append(
            SttRun(
                first_partial_ms=run[0],
                final_ms=run[1],
                first_partial=run[2],
                final=run[3],
            )
        )
        logger.info(
            "STT run {}: first partial {:.0f} ms, final {:.0f} ms", index + 1, run[0], run[1]
        )
    transcriber.stop()
    return runs


def _stream_utterance(
    transcriber: StreamingTranscriber,
    audio: np.ndarray,
    partials: queue.SimpleQueue[tuple[float, str]],
) -> tuple[float, float, str, str]:
    _drain(partials)
    transcriber.begin("U-timing", time.time())
    first_sample_ts = time.perf_counter()
    last_sample_ts = first_sample_ts
    for offset in range(0, len(audio), BLOCK_SIZE):
        block = audio[offset : offset + BLOCK_SIZE]
        due = first_sample_ts + (offset + len(block)) / SAMPLE_RATE
        delay = due - time.perf_counter()
        if delay > 0:
            time.sleep(delay)
        transcriber.feed(block)
        last_sample_ts = time.perf_counter()
    future = transcriber.finish(audio)
    final = future.result()
    final_ts = time.perf_counter()
    first_partial_ts, first_partial = partials.get()
    return (
        (first_partial_ts - first_sample_ts) * 1000,
        (final_ts - last_sample_ts) * 1000,
        first_partial,
        final.text,
    )


def _drain(partials: queue.SimpleQueue[tuple[float, str]]) -> None:
    while True:
        try:
            partials.get_nowait()
        except queue.Empty:
            return


def _measure_tts(config: JarvisConfig) -> tuple[list[TtsRun], str, float]:
    engine = PocketTtsEngine(config.tts.voice, config.tts.frames_after_eos)
    load_start = time.perf_counter()
    engine.load()
    load_s = time.perf_counter() - load_start
    stop = threading.Event()
    clause = TTS_CLAUSE
    for _chunk in engine.synthesize(clause, stop):
        pass
    runs = []
    for index in range(RUNS):
        start = time.perf_counter()
        chunks = engine.synthesize(clause, stop)
        first = next(chunks)
        first_ts = time.perf_counter()
        samples = len(first)
        for chunk in chunks:
            samples += len(chunk)
        end_ts = time.perf_counter()
        audio_s = samples / TTS_SAMPLE_RATE
        runs.append(
            TtsRun(
                first_audio_ms=(first_ts - start) * 1000,
                synthesis_ms=(end_ts - start) * 1000,
                audio_s=audio_s,
                frames_per_s=samples / (end_ts - start),
            )
        )
        logger.info(
            "TTS run {}: first audio {:.0f} ms, {} frames/s",
            index + 1,
            runs[-1].first_audio_ms,
            round(runs[-1].frames_per_s),
        )
    return runs, clause, load_s


async def _spoken() -> AsyncIterator[SpokenClause]:
    yield SpokenClause(text=TTS_CLAUSE, lane="answer")


async def _measure_voice_path(config: JarvisConfig) -> list[VoiceRun]:
    speech_output.ENGINES = {"pocket": InstantEngine}
    speech_output.AudioPlayer = RecordingPlayer
    output = SpeechOutput(config.tts)
    await output.start()
    player = output._player
    runs = []
    try:
        for index in range(RUNS):
            player.first_ts = None
            start = time.perf_counter()
            await output.say(_spoken(), "U-timing")
            runs.append(VoiceRun(first_audio_ms=(player.first_ts - start) * 1000))
            logger.info(
                "Voice path run {}: first audio {:.0f} ms", index + 1, runs[-1].first_audio_ms
            )
    finally:
        await output.close()
    return runs


def _print_table(
    stt: list[SttRun], tts: list[TtsRun], voice: list[VoiceRun], machine: str, synthetic: bool
) -> None:
    rows = [
        (
            "STT: first sample -> first partial",
            [run.first_partial_ms for run in stt],
            "how soon streamed partials can feed the bridge",
        ),
        (
            "STT: last sample -> final transcript",
            [run.final_ms for run in stt],
            "STT add-on after the last sample; commit waits 289-365 ms first",
        ),
        (
            "TTS: clause text -> first audio sample",
            [run.first_audio_ms for run in tts],
            "TTS share of the reply path from the first clause",
        ),
        (
            "TTS: full clause synthesis",
            [run.synthesis_ms for run in tts],
            "throughput; frames per second and real-time factor below",
        ),
        (
            "Voice path: clause text -> first audio sample",
            [run.first_audio_ms for run in voice],
            "`SpeechOutput.say` to the tts thread, engine instant",
        ),
        (
            f"Voice path -> sound at speaker (+{DEVICE_LATENCY_MS:.0f} ms, modelled)",
            [run.first_audio_ms + DEVICE_LATENCY_MS for run in voice],
            "first audible sample; device latency modelled",
        ),
    ]
    headers = ("stage", "run 1 (ms)", "run 2 (ms)", "run 3 (ms)", "meaning for a turn")
    rendered = [
        (stage, *(f"{value:.1f}" for value in values), meaning) for stage, values, meaning in rows
    ]
    widths = [max(len(row[column]) for row in [headers, *rendered]) for column in range(5)]
    print()
    print(" | ".join(header.ljust(widths[index]) for index, header in enumerate(headers)))
    print("-+-".join("-" * width for width in widths))
    for cells in rendered:
        print(" | ".join(cell.ljust(widths[index]) for index, cell in enumerate(cells)))

    print()
    for index, run in enumerate(tts, 1):
        rtf = run.synthesis_ms / (run.audio_s * 1000)
        print(
            f"Pocket TTS run {index}: {run.audio_s:.3f} s of audio at {TTS_SAMPLE_RATE} Hz, "
            f"{run.frames_per_s:,.0f} frames/s of synthesis, real-time factor {rtf:.3f}"
        )
    print()
    input_note = (
        "a synthetic tone generated in process"
        if synthetic
        else "a FLAC file of a recorded utterance"
    )
    print(
        f"Measured on {machine}: every row above except the {DEVICE_LATENCY_MS:.0f} ms "
        "output-device term, which is modelled from the PortAudio figure in "
        f"research/BOARD.md [2026-11-06 20:04]. The rig reads {input_note} and the loaded "
        "engine; the microphone, speaker and camera stay closed."
    )
    print(
        "For a full turn, add the Claude reply stage ahead of the first clause: Haiku's first "
        "text delta measured 1075 ms median in research/BOARD.md [2026-11-06 19:32]."
    )


if __name__ == "__main__":
    main()
