from pydantic import BaseModel

WAVS = {
    "room": "1_room.wav",
    "voice": "2_voice.wav",
    "echo_plain": "3_echo_plain.wav",
    "echo_ref": "3_echo_ref.wav",
    "talk_plain": "4_talk_plain.wav",
    "talk_ref": "4_talk_ref.wav",
}


class EchoSession(BaseModel):
    """What one recorded echo check holds besides its WAV files, stored as `session.json`.

    `started` is the session's start as an ISO timestamp. `sentence` is the played Jarvis
    sentence and `playback_s` its length in seconds. `lead_s` and `tail_s` are the silences
    around the sentence in runs 3 and 4. `lag_s` is the hardware lag of run 3, the DAC time minus
    the ADC time in seconds. `speak_at` maps each talking run (2 and 4) to the second of its
    recording at which SPEAK showed. The remaining fields are the config values the analysis
    applies: the `ForegroundGate` margins and floor percentile, and the wake name and wake
    mode.
    """

    started: str
    sentence: str
    playback_s: float
    lead_s: float
    tail_s: float
    lag_s: float
    speak_at: dict[str, float]
    floor_percentile: float
    foreground_margin_db: float
    wake: str
    name: str
