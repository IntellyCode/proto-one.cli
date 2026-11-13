"""Render delivery samples for the listening test (E8) and time-stretch timings (E9).

E8 renders four short sentences with Pocket TTS in the `stuart_bell` voice: a neutral rendering and
one file per delivery variant of `docs/PLAN_ROUND3.md` (temperature per clause, `frames_after_eos`,
spliced pause before the line, punctuation shaping, an Expresso voice state). E9 renders clauses of
5, 13 and 25 words and time-stretches each at four factors with `rubberband` R2, `rubberband` R3
and `librosa`, recording the processing time of every call. The rig writes WAV files and a JSON
timing table into the output directory and opens no audio device.

Run from the project root:

    uv run python tools/delivery_samples.py <output_dir>
"""

import argparse
import json
import statistics
import subprocess
import time
from pathlib import Path

import librosa
import numpy as np
import soundfile
import torch
from loguru import logger
from pocket_tts import TTSModel

VOICE = "stuart_bell"
EXPRESSO_VOICES = ("cosette",)
TEMP_LOW = 0.2
TEMP_NEUTRAL = 0.3
TEMP_HIGH = 0.6
FRAMES_NEUTRAL = 2
FRAMES_SHORT = 1
FRAMES_LONG = 6
PAUSE_SHORT_MS = 200
PAUSE_LONG_MS = 500

SENTENCES = {
    "q1_statement": "Morgan wrote that paper last spring.",
    "q2_question": "Do you want me to read the summary first?",
    "q3_uncertain": "I think the second result might be the one you mean.",
    "q4_pleased": "Found it, and the numbers match what you expected.",
}

CLAUSES = {
    5: "Here is the short answer.",
    13: "I checked the wiki and found three papers on that topic from March.",
    25: (
        "The first paper describes the method in detail, the second one compares it against two "
        "baselines, and the third reports results on a larger dataset."
    ),
}
FACTORS = (0.85, 0.92, 1.08, 1.15)
REPEATS = 5


def render(
    model: TTSModel, state: dict, text: str, temp: float, frames_after_eos: int
) -> np.ndarray:
    """Synthesises `text` as one float32 array at the model's sample rate."""
    model.temp = temp
    chunks = model.generate_audio_stream(state, text, frames_after_eos=frames_after_eos)
    return torch.cat(list(chunks)).numpy()


def reshape_ending(text: str, ending: str) -> str:
    """Replaces the final punctuation mark of `text` with `ending`."""
    return text.rstrip(".?!") + ending


def render_sentence_variants(
    model: TTSModel, states: dict[str, dict], text: str
) -> dict[str, np.ndarray]:
    """Renders the neutral clause and each delivery variant of `text`, keyed by variant name."""
    sample_rate = model.sample_rate
    state = states[VOICE]
    neutral = render(model, state, text, TEMP_NEUTRAL, FRAMES_NEUTRAL)
    variants = {
        "neutral": neutral,
        "temp-low": render(model, state, text, TEMP_LOW, FRAMES_NEUTRAL),
        "temp-high": render(model, state, text, TEMP_HIGH, FRAMES_NEUTRAL),
        "eos-short": render(model, state, text, TEMP_NEUTRAL, FRAMES_SHORT),
        "eos-long": render(model, state, text, TEMP_NEUTRAL, FRAMES_LONG),
        "pause-short": np.concatenate(
            [np.zeros(PAUSE_SHORT_MS * sample_rate // 1000, dtype=np.float32), neutral]
        ),
        "pause-long": np.concatenate(
            [np.zeros(PAUSE_LONG_MS * sample_rate // 1000, dtype=np.float32), neutral]
        ),
        "punct-ellipsis": render(
            model, state, reshape_ending(text, "..."), TEMP_NEUTRAL, FRAMES_NEUTRAL
        ),
    }
    if not text.endswith("?"):
        variants["punct-question"] = render(
            model, state, reshape_ending(text, "?"), TEMP_NEUTRAL, FRAMES_NEUTRAL
        )
    for name in EXPRESSO_VOICES:
        variants[f"voice-{name}"] = render(model, states[name], text, TEMP_NEUTRAL, FRAMES_NEUTRAL)
    return variants


def write_listening_test(model: TTSModel, states: dict[str, dict], out_dir: Path) -> None:
    """Writes every E8 variant of every sentence into `out_dir`."""
    for label, text in SENTENCES.items():
        for variant, audio in render_sentence_variants(model, states, text).items():
            soundfile.write(out_dir / f"{label}_{variant}.wav", audio, model.sample_rate)
            logger.info("{} {}: {:.2f} s", label, variant, len(audio) / model.sample_rate)


def timed_rubberband(source: Path, target: Path, engine_flag: str, factor: float) -> float:
    """Runs one rubberband call and returns its wall time in seconds."""
    start = time.perf_counter()
    subprocess.run(
        ["rubberband", "--quiet", engine_flag, "--tempo", str(factor), str(source), str(target)],
        check=True,
    )
    return time.perf_counter() - start


def timed_librosa(audio: np.ndarray, factor: float) -> tuple[float, np.ndarray]:
    """Runs one librosa phase-vocoder stretch and returns its wall time and the result."""
    start = time.perf_counter()
    stretched = librosa.effects.time_stretch(audio, rate=factor)
    return time.perf_counter() - start, stretched


def write_stretch_timings(model: TTSModel, states: dict[str, dict], out_dir: Path) -> None:
    """Stretches each E9 clause with every engine and factor and writes `e9_timings.json`."""
    sample_rate = model.sample_rate
    rows = []
    for words, text in CLAUSES.items():
        assert len(text.split()) == words
        audio = render(model, states[VOICE], text, TEMP_NEUTRAL, FRAMES_NEUTRAL)
        source = out_dir / f"e9_{words}w_original.wav"
        soundfile.write(source, audio, sample_rate)
        duration_s = len(audio) / sample_rate
        for factor in FACTORS:
            for engine, flag in (("rubberband-R2", "-2"), ("rubberband-R3", "-3")):
                target = out_dir / f"e9_{words}w_{engine}_x{factor}.wav"
                timed_rubberband(source, target, flag, factor)
                times = [timed_rubberband(source, target, flag, factor) for _ in range(REPEATS)]
                rows.append(row(words, duration_s, engine, factor, times))
            timed_librosa(audio, factor)
            results = [timed_librosa(audio, factor) for _ in range(REPEATS)]
            soundfile.write(
                out_dir / f"e9_{words}w_librosa_x{factor}.wav", results[-1][1], sample_rate
            )
            rows.append(row(words, duration_s, "librosa", factor, [t for t, _ in results]))
    (out_dir / "e9_timings.json").write_text(json.dumps(rows, indent=2))
    for r in rows:
        logger.info(
            "{words}w {clause_s:.2f} s {engine} x{factor}: median {median_ms:.1f} ms",
            **r,
        )


def row(words: int, duration_s: float, engine: str, factor: float, times: list[float]) -> dict:
    """Builds one timing record from the repeated wall times of a stretch call."""
    return {
        "words": words,
        "clause_s": round(duration_s, 3),
        "engine": engine,
        "factor": factor,
        "median_ms": round(statistics.median(times) * 1000, 1),
        "min_ms": round(min(times) * 1000, 1),
        "max_ms": round(max(times) * 1000, 1),
        "runs": len(times),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("output_dir", type=Path)
    out_dir = parser.parse_args().output_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    model = TTSModel.load_model()
    states = {name: model.get_state_for_audio_prompt(name) for name in (VOICE, *EXPRESSO_VOICES)}
    write_listening_test(model, states, out_dir)
    write_stretch_timings(model, states, out_dir)


if __name__ == "__main__":
    main()
