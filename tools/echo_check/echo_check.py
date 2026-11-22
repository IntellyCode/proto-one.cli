import sqlite3
import threading
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import numpy as np
import sounddevice as sd
import soundfile as sf

from jarvis.config import JarvisConfig
from jarvis.speech.pocket_tts_engine import PocketTtsEngine
from tools.echo_check.duplex_recorder import PLAY_RATE, DuplexRecorder
from tools.echo_check.echo_analysis import EchoAnalysis
from tools.echo_check.echo_session import WAVS, EchoSession
from tools.echo_check.empty_recording_error import EmptyRecordingError
from tools.echo_check.processed_recorder import ProcessedRecorder

SENTENCE = (
    "I am reading the second paper now, and I will tell you what it says about the regime "
    "switching model when I reach the end of the method section."
)
FALLBACK_RATE = 48000
ROOM_S = 5.0
TALK_S = 5.0
SPEAK_AT_S = 1.0
OVERLAP_SPEAK_AT_S = 3.0
LEAD_S = 0.5
TAIL_S = 1.5
SAMPLE_RATE = 16000
INTRO = (
    "Echo check. Stop Jarvis first. Keep your usual volume and sit where you usually sit. "
    "This takes about two minutes. Press Enter to start."
)
SAY = "Jarvis, what time is it."
STEPS = (
    "1/6 Stay quiet. Jarvis speaks one sentence.",
    f"2/6 Jarvis speaks. When you see SPEAK, say at your normal voice: {SAY}",
    "3/6 Stay quiet for five seconds.",
    f"4/6 When you see SPEAK, say at your normal voice: {SAY}",
    "5/6 Stay quiet. Jarvis speaks one sentence.",
    f"6/6 Jarvis speaks. When you see SPEAK, say at your normal voice: {SAY}",
)


class EchoCheck:
    """The echo measurement: one recorded session of six runs and its offline analysis.

    `record` writes into `out_dir` a copy of `data/jarvis.db` as `jarvis.db` and `session.json`
    (`EchoSession`, rewritten with the lag after run 3), then one 16 kHz WAV per signal (`WAVS`)
    the moment its run finishes, and runs `analyse` at the end. A run that captures no audio
    raises `EmptyRecordingError` naming the run; the finished runs stay on disk. The six runs show
    their prompt through `show`, and each waits for Enter through `prompt` after the first. The
    voice-processing runs come first, before any other audio stream has opened in the process:
    run 5, the Jarvis sentence alone, and run 6, the owner's voice over it, through
    `VoiceProcessingEngine` as the app configures it. Then runs 1 to 4 on one duplex stream on
    the default devices, which also records the exact played samples: the room alone, the
    owner's voice alone, the sentence alone, and the owner's voice over the sentence. Run
    numbers name the signals; the prompts count the steps in the order they run. `analyse` runs
    `EchoAnalysis` on the files of `out_dir`, writes `report.md` and returns its text.
    """

    def __init__(
        self,
        config: JarvisConfig,
        prompt: Callable[[str], str] = input,
        show: Callable[[str], None] = print,
    ):
        self._config = config
        self._prompt = prompt
        self._show = show

    def record(self, out_dir: Path) -> str:
        """Records a session into `out_dir`, analyses it and returns the report text."""
        config = self._config
        out_dir.mkdir(parents=True, exist_ok=True)
        _copy_database(config.paths.data_dir / "jarvis.db", out_dir / "jarvis.db")
        engine = PocketTtsEngine(config.tts.voice, config.tts.frames_after_eos)
        engine.load()
        spoken = np.concatenate(list(engine.synthesize(SENTENCE, threading.Event())))
        gain = 10 ** (config.tts.pocket_volume_db / 20)
        sentence = np.clip(spoken * gain, -1.0, 1.0).astype(np.float32)
        duplex = DuplexRecorder(_common_rate())
        processed = ProcessedRecorder(config.audio)
        silence = np.zeros(round(ROOM_S * PLAY_RATE), np.float32)
        overlap_at = LEAD_S + OVERLAP_SPEAK_AT_S
        listen, audio = config.listen, config.audio
        session = EchoSession(
            started=datetime.now().isoformat(timespec="seconds"),
            sentence=SENTENCE,
            playback_s=len(sentence) / PLAY_RATE,
            lead_s=LEAD_S,
            tail_s=TAIL_S,
            lag_s=0.0,
            speak_at={"2": SPEAK_AT_S, "4": overlap_at, "6": overlap_at},
            ducking=audio.ducking,
            advanced_ducking=audio.advanced_ducking,
            agc=audio.agc,
            floor_percentile=audio.floor_percentile,
            foreground_margin_db=audio.foreground_margin_db,
            owner_margin_db=audio.owner_margin_db,
            wake=listen.wake,
            name=listen.name,
        )
        self._save_session(out_dir, session)
        self._prompt(INTRO)

        def speak():
            self._show("SPEAK")

        self._show(STEPS[0])
        echo_processed = processed.record(sentence, LEAD_S, TAIL_S)
        self._keep(out_dir, 5, {"echo_processed": echo_processed})
        self._next(1)
        talk_processed = processed.record(sentence, LEAD_S, TAIL_S, [(overlap_at, speak)])
        self._keep(out_dir, 6, {"talk_processed": talk_processed})
        self._next(2)
        room, _, _ = duplex.record(silence, 0.0, 0.0)
        self._keep(out_dir, 1, {"room": room})
        self._next(3)
        voice, _, _ = duplex.record(silence, 0.0, 0.0, [(SPEAK_AT_S, speak)])
        self._keep(out_dir, 2, {"voice": voice})
        self._next(4)
        echo_plain, echo_ref, lag_s = duplex.record(sentence, LEAD_S, TAIL_S)
        self._keep(out_dir, 3, {"echo_plain": echo_plain, "echo_ref": echo_ref})
        self._save_session(out_dir, session.model_copy(update={"lag_s": lag_s}))
        self._next(5)
        talk_plain, talk_ref, _ = duplex.record(sentence, LEAD_S, TAIL_S, [(overlap_at, speak)])
        self._keep(out_dir, 4, {"talk_plain": talk_plain, "talk_ref": talk_ref})
        self._show(f"Done. The recordings are in {out_dir}/. Analysing...")
        return self.analyse(out_dir)

    def analyse(self, out_dir: Path) -> str:
        """Analyses the session in `out_dir`, writes `report.md` there and returns its text."""
        report = EchoAnalysis(self._config).run(out_dir)
        (out_dir / "report.md").write_text(report)
        return report

    def _keep(self, out_dir: Path, run: int, signals: dict[str, np.ndarray]):
        """Writes the WAVs of a finished run; a run with no microphone audio raises."""
        if any(len(samples) == 0 for samples in signals.values()):
            raise EmptyRecordingError(
                f"Run {run} captured no audio; check the macOS microphone permission for this "
                f"terminal or whether another app holds the device. The finished runs are saved "
                f"in {out_dir}/."
            )
        for name, samples in signals.items():
            sf.write(out_dir / WAVS[name], samples, SAMPLE_RATE, subtype="FLOAT")

    def _save_session(self, out_dir: Path, session: EchoSession):
        (out_dir / "session.json").write_text(session.model_dump_json(indent=2))

    def _next(self, index: int):
        self._prompt("Press Enter for the next step.")
        self._show(STEPS[index])


def _copy_database(source: Path, target: Path):
    reader = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    writer = sqlite3.connect(target)
    try:
        reader.backup(writer)
    finally:
        writer.close()
        reader.close()


def _common_rate() -> int:
    rates = {
        round(sd.query_devices(kind=kind)["default_samplerate"]) for kind in ("input", "output")
    }
    return rates.pop() if len(rates) == 1 else FALLBACK_RATE
