"""Writes a synthetic echo-check session: Pocket TTS speech through a synthetic room."""

import asyncio
import shutil
import threading
from pathlib import Path

import numpy as np
import soundfile as sf
import soxr
from scipy import signal
from tools.echo_check.echo_check import SAY, SENTENCE, SPEAK_AT_S
from tools.echo_check.echo_session import WAVS, EchoSession

from jarvis.config import JarvisConfig
from jarvis.memory.database import Database
from jarvis.memory.kv_store import KvStore
from jarvis.memory.person_store import OWNER, PersonStore
from jarvis.memory.voice_profile_store import VoiceProfileStore
from jarvis.people.speaker_embedder import MODEL_FILE, SpeakerEmbedder
from jarvis.people.voice_gallery import VoiceGallery
from jarvis.speech.pocket_tts_engine import PocketTtsEngine

RATE = 16000
LEAD_S = 0.5
TAIL_S = 1.5
LAG_S = 0.04
TALKER_VOICE = "alba"
TALKER_DELAY_S = 0.3


def _speech(voice: str, text: str) -> np.ndarray:
    engine = PocketTtsEngine(voice, None)
    engine.load()
    chunks = list(engine.synthesize(text, threading.Event()))
    return soxr.resample(np.concatenate(chunks).astype(np.float32), 24000, RATE)


def _at_dbfs(samples: np.ndarray, level: float) -> np.ndarray:
    return samples * (10 ** (level / 20) / np.sqrt(np.mean(np.square(samples))))


def _room_response(rng: np.random.Generator) -> np.ndarray:
    length = RATE // 4
    decay = np.exp(-np.arange(length) / (RATE * 0.05))
    response = rng.standard_normal(length) * decay * 0.05
    response[round(LAG_S * RATE)] = 1.0
    return response.astype(np.float32)


def write_synthetic_session(out_dir: Path, config: JarvisConfig, template_db: Path) -> None:
    """Writes the files of a session into `out_dir`.

    The Jarvis sentence plays through a synthetic room response at -30 dBFS and a second voice
    says the wake sentence over it at -22 dBFS; the voice-processed signals carry the echo 30 dB
    lower. `template_db` is an empty migrated database that receives the talker as the owner.
    """
    rng = np.random.default_rng(3)
    out_dir.mkdir(parents=True, exist_ok=True)
    sentence = _speech(config.tts.voice, SENTENCE)
    talker = _at_dbfs(_speech(TALKER_VOICE, SAY), -22.0)
    response = _room_response(rng)
    lead, tail = round(LEAD_S * RATE), round(TAIL_S * RATE)
    ref = np.concatenate((np.zeros(lead), sentence, np.zeros(tail))).astype(np.float32)
    echo = signal.fftconvolve(ref, response)[: len(ref)].astype(np.float32)
    echo = _at_dbfs(echo, -30.0).astype(np.float32)

    def noise(length: int) -> np.ndarray:
        return _at_dbfs(rng.standard_normal(length), -58.0).astype(np.float32)

    def place(base: np.ndarray, at_s: float) -> np.ndarray:
        mixed = base.copy()
        start = round((at_s + TALKER_DELAY_S) * RATE)
        mixed[start : start + len(talker)] += talker[: len(mixed) - start]
        return mixed

    speak_over = LEAD_S + 3.0
    quiet = 5 * RATE
    cut = 10 ** (-30 / 20)
    signals = {
        "room": noise(quiet),
        "voice": place(noise(quiet), SPEAK_AT_S),
        "echo_plain": echo + noise(len(ref)),
        "echo_ref": ref,
        "talk_plain": place(echo + noise(len(ref)), speak_over),
        "talk_ref": ref,
        "echo_processed": echo * cut + noise(len(ref)),
        "talk_processed": place(echo * cut + noise(len(ref)), speak_over) * 0.7,
    }
    for name, samples in signals.items():
        sf.write(out_dir / WAVS[name], samples.astype(np.float32), RATE, subtype="FLOAT")
    audio = config.audio
    session = EchoSession(
        started="2026-01-01T00:00:00",
        sentence=SENTENCE,
        playback_s=len(sentence) / RATE,
        lead_s=LEAD_S,
        tail_s=TAIL_S,
        lag_s=LAG_S,
        speak_at={"2": SPEAK_AT_S, "4": speak_over, "6": speak_over},
        ducking=audio.ducking,
        advanced_ducking=audio.advanced_ducking,
        agc=audio.agc,
        floor_percentile=audio.floor_percentile,
        foreground_margin_db=audio.foreground_margin_db,
        owner_margin_db=audio.owner_margin_db,
        wake=config.listen.wake,
        name=config.listen.name,
    )
    (out_dir / "session.json").write_text(session.model_dump_json(indent=2))
    shutil.copy(template_db, out_dir / "jarvis.db")
    embedder = SpeakerEmbedder(config.paths.models_dir / MODEL_FILE)
    asyncio.run(_enrol_owner(out_dir / "jarvis.db", config, embedder.embed(talker)))


async def _enrol_owner(path: Path, config: JarvisConfig, vector: np.ndarray) -> None:
    database = Database()
    await database.open(path, path.parent / "backups")
    try:
        persons = PersonStore(database)
        await persons.seed_owner()
        gallery = VoiceGallery(VoiceProfileStore(database), KvStore(database), config.people)
        await gallery.enrol(OWNER, [vector])
    finally:
        await database.close()
