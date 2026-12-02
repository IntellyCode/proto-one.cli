from loguru import logger

from jarvis.audio.vad_hysteresis import VadHysteresis


def run(hysteresis: VadHysteresis, probs: list[float]) -> list[tuple[int, str]]:
    edges = [(i, hysteresis.update(prob, i * 0.032)) for i, prob in enumerate(probs)]
    return [(i, edge) for i, edge in edges if edge is not None]


def test_start_after_two_frames_and_stop_after_two():
    hysteresis = VadHysteresis(0.7, 0.5)
    assert run(hysteresis, [0.1, 0.8, 0.8, 0.9, 0.3, 0.3, 0.1]) == [(2, "start"), (5, "stop")]


def test_single_frame_spikes_fire_nothing():
    hysteresis = VadHysteresis(0.7, 0.5)
    assert run(hysteresis, [0.1, 0.8, 0.1, 0.9, 0.2, 0.8, 0.1]) == []
    assert run(hysteresis, [0.8, 0.8, 0.3, 0.9, 0.3, 0.9]) == [(1, "start")]


def test_raised_start_threshold_and_reset():
    hysteresis = VadHysteresis(0.7, 0.5)
    hysteresis.start_threshold = 0.85
    assert run(hysteresis, [0.8, 0.8, 0.8]) == []
    assert run(hysteresis, [0.9, 0.9]) == [(1, "start")]
    hysteresis.reset()
    assert not hysteresis.speaking
    assert run(hysteresis, [0.3, 0.3]) == []


def test_onset_decisions_log_their_peak():
    lines: list[str] = []
    sink = logger.add(lambda message: lines.append(message.record["message"]), level="DEBUG")
    try:
        hysteresis = VadHysteresis(0.7, 0.5)
        run(hysteresis, [0.1, 0.6, 0.65, 0.2, 0.3, 0.6, 0.8, 0.95, 0.9, 0.3, 0.3, 0.2])
    finally:
        logger.remove(sink)
    assert lines == [
        "VAD onset abandoned: peak=0.65 start_threshold=0.70",
        "VAD onset opened: peak=0.95 start_threshold=0.70",
        "VAD stop edge: speech_s=0.10 vad_stop=0.50",
    ]
