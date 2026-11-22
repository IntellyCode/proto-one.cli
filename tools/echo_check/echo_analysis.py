import asyncio
from pathlib import Path

import numpy as np
import soundfile as sf
from loguru import logger
from parakeet_mlx import BaseParakeet, from_pretrained

from jarvis.audio.name_gate import NameGate
from jarvis.audio.speech_input import PARAKEET_DIR
from jarvis.config import JarvisConfig
from jarvis.lexicon.lexicon_matcher import LexiconMatcher
from jarvis.lexicon.ordinary_words import OrdinaryWords
from jarvis.memory.database import Database
from jarvis.memory.kv_store import KvStore
from jarvis.memory.lexicon_store import LexiconStore
from jarvis.memory.person_store import OWNER, PersonStore
from jarvis.memory.voice_profile_store import VoiceProfileStore
from jarvis.people.speaker_embedder import MODEL_FILE, SpeakerEmbedder
from jarvis.people.voice_gallery import VoiceGallery
from jarvis.speech.windowed_pass import WindowedPass
from tools.echo_check.echo_canceller import Backend, EchoCanceller
from tools.echo_check.echo_metrics import EchoMetrics
from tools.echo_check.echo_session import WAVS, EchoSession

SAMPLE_RATE = 16000
SPEAK_WINDOW_S = 2.5
BACKENDS: tuple[Backend, ...] = ("pywebrtc", "livekit")
SHARED = "shared"


class EchoAnalysis:
    """Turns a recorded echo session into the three numbers that decide the echo path.

    `run` reads `session.json`, the WAV files and the database copy of a session folder and
    returns a Markdown report of two tables. The echo table covers the playback span of the
    echo-only runs: the plain microphone, each AEC3 backend of `EchoCanceller` fed the plain
    microphone and the played samples, and the voice-processed microphone, each with its RMS
    level, its energy ratio to the plain microphone (ERLE), and its level above the room floor of
    run 1 beside the `foreground_margin_db` that a residual must stay under; the figures repeat
    for the second half of the span, where AEC3 has converged. The talk table covers the SPEAK
    window of `SPEAK_WINDOW_S` seconds in the talking runs: the Parakeet transcript, whether
    `NameGate` finds the name under the live wake mode, and the cosine to the owner's centroid in
    the gallery of the database copy with its change from the voice-alone run. A backend whose
    wheel fails to import is named in the report with its error and its rows are left out.
    """

    def __init__(self, config: JarvisConfig):
        self._config = config

    def run(self, out_dir: Path) -> str:
        """Returns the report of the session in `out_dir`."""
        session = EchoSession.model_validate_json((out_dir / "session.json").read_text())
        signals = {name: _read(out_dir / file) for name, file in WAVS.items()}
        metrics = EchoMetrics(session.floor_percentile)
        notes: list[str] = []
        cancelled: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        for backend in BACKENDS:
            canceller = EchoCanceller(backend)
            try:
                cancelled[backend] = (
                    canceller.cancel(signals["echo_plain"], signals["echo_ref"], 0),
                    canceller.cancel(signals["talk_plain"], signals["talk_ref"], 0),
                )
            except ImportError as error:
                notes.append(f"Backend {backend} unavailable: {error}")
        echo = self._echo_table(session, signals, cancelled, metrics)
        talk = self._talk_table(session, signals, cancelled, out_dir)
        floor = metrics.floor_dbfs(signals["room"])
        lines = [
            "# Echo check",
            "",
            f"Session started {session.started}. Room floor {floor:.1f} dBFS "
            f"(percentile {session.floor_percentile:g}). "
            f"Hardware lag {session.lag_s * 1000:.0f} ms (DAC time minus ADC time, run 3). "
            "Delay hint given to both AEC3 backends: 0 ms, AEC3 estimates the delay; "
            "neither wheel reports the delay it settled on.",
            f"Voice processing: ducking {session.ducking}, advanced ducking "
            f"{session.advanced_ducking}, AGC {session.agc}.",
            *notes,
            "",
            "## Echo only, playback span",
            "",
            f"A residual more than {session.foreground_margin_db:g} dB above the room floor "
            "is heard as speech.",
            "",
            *echo,
            "",
            f"## Talking over Jarvis, SPEAK window of {SPEAK_WINDOW_S:g} s",
            "",
            f"Wake mode {session.wake}, name {session.name}.",
            "",
            *talk,
            "",
        ]
        return "\n".join(lines)

    def _echo_table(
        self,
        session: EchoSession,
        signals: dict[str, np.ndarray],
        cancelled: dict[str, tuple[np.ndarray, np.ndarray]],
        metrics: EchoMetrics,
    ) -> list[str]:
        rate = SAMPLE_RATE
        start = round(session.lead_s * rate)
        end = start + round(session.playback_s * rate)
        half = (start + end) // 2
        floor = metrics.floor_dbfs(signals["room"])
        rows = {
            "Plain microphone": signals["echo_plain"],
            **{f"AEC3 {backend}": pair[0] for backend, pair in cancelled.items()},
            "macOS voice processing": signals["echo_processed"],
        }
        plain = signals["echo_plain"]
        lines = [
            "| Signal | Level dBFS | ERLE dB | Above floor dB | Level dBFS, 2nd half "
            "| ERLE dB, 2nd half | Above floor dB, 2nd half |",
            "|---|---|---|---|---|---|---|",
        ]
        for label, samples in rows.items():
            cells = []
            for lo in (start, half):
                span, reference = samples[lo:end], plain[lo:end]
                level = metrics.level_dbfs(span)
                cells += [
                    f"{level:.1f}",
                    f"{metrics.erle_db(reference[: len(span)], span):.1f}",
                    f"{level - floor:.1f}",
                ]
            lines.append(f"| {label} | " + " | ".join(cells) + " |")
        return lines

    def _talk_table(
        self,
        session: EchoSession,
        signals: dict[str, np.ndarray],
        cancelled: dict[str, tuple[np.ndarray, np.ndarray]],
        out_dir: Path,
    ) -> list[str]:
        rows = {
            "Run 2, voice alone": (signals["voice"], session.speak_at["2"]),
            "Run 4, plain microphone": (signals["talk_plain"], session.speak_at["4"]),
            **{
                f"Run 4, AEC3 {backend}": (pair[1], session.speak_at["4"])
                for backend, pair in cancelled.items()
            },
            "Run 6, macOS voice processing": (signals["talk_processed"], session.speak_at["6"]),
        }
        parakeet, embedder = self._models()
        gallery, names = asyncio.run(self._people(out_dir))
        windowed = WindowedPass(
            parakeet, SAMPLE_RATE, self._config.audio.final_window_s,
            self._config.audio.final_overlap_s,
        )
        lines = [
            "| Signal | Transcript | Name found | Owner cosine | Change from run 2 |",
            "|---|---|---|---|---|",
        ]
        baseline: float | None = None
        for label, (samples, at_s) in rows.items():
            lo = round(at_s * SAMPLE_RATE)
            window = np.ascontiguousarray(samples[lo : lo + round(SPEAK_WINDOW_S * SAMPLE_RATE)])
            text, _, tokens = windowed.run(window, 0.0)
            found = names.match(tokens, "batch") is not None
            cosine = (
                gallery.scores(embedder.embed(window))[OWNER] if gallery.knows(OWNER) else None
            )
            if baseline is None:
                baseline = cosine
            change = "-" if cosine is None or baseline is None else f"{cosine - baseline:+.2f}"
            score = "-" if cosine is None else f"{cosine:.2f}"
            lines.append(
                f"| {label} | {text.strip().replace('|', '/') or '(nothing)'} "
                f"| {'yes' if found else 'no'} | {score} | {change} |"
            )
        return lines

    def _models(self) -> tuple[BaseParakeet, SpeakerEmbedder]:
        models_dir = self._config.paths.models_dir
        logger.info("Echo analysis loads Parakeet and the speaker model from {}", models_dir)
        return (
            from_pretrained(str(models_dir / PARAKEET_DIR)),
            SpeakerEmbedder(models_dir / MODEL_FILE),
        )

    async def _people(self, out_dir: Path) -> tuple[VoiceGallery, NameGate]:
        config = self._config
        database = Database()
        await database.open(out_dir / "jarvis.db", out_dir / "backups")
        try:
            gallery = VoiceGallery(VoiceProfileStore(database), KvStore(database), config.people)
            await gallery.load()
            lexicon = LexiconStore(database)
            people = await PersonStore(database).persons()
            matcher = LexiconMatcher(config.lexicon, OrdinaryWords(config.paths.models_dir))
            aliases = [
                alias
                for person_id in dict.fromkeys([OWNER, *(person.person_id for person in people)])
                for alias in await lexicon.aliases(person_id, ["active", "blocked"])
            ]
            matcher.load(await lexicon.terms(SHARED, ["known", "active"]), aliases)
        finally:
            await database.close()
        return gallery, NameGate(config.listen, matcher)


def _read(path: Path) -> np.ndarray:
    samples, _ = sf.read(path, dtype="float32")
    return samples
