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


def test_edge_ts_is_the_first_frame_of_the_run():
    hysteresis = VadHysteresis(0.7, 0.5)
    hysteresis.update(0.8, 1.0)
    assert hysteresis.update(0.8, 1.032) == "start"
    assert hysteresis.edge_ts == 1.0
    hysteresis.update(0.2, 2.0)
    assert hysteresis.update(0.2, 2.032) == "stop"
    assert hysteresis.edge_ts == 2.0


def test_raised_start_threshold_and_reset():
    hysteresis = VadHysteresis(0.7, 0.5)
    hysteresis.start_threshold = 0.85
    assert run(hysteresis, [0.8, 0.8, 0.8]) == []
    assert run(hysteresis, [0.9, 0.9]) == [(1, "start")]
    hysteresis.reset()
    assert not hysteresis.speaking
    assert run(hysteresis, [0.3, 0.3]) == []
