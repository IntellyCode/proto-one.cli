from jarvis.sleep.marker_resolution import MarkerResolution


def test_an_empty_importance_takes_the_default():
    resolution = MarkerResolution.model_validate(
        {"note_ids": ["N-1"], "outcome": "lessons", "reason": "a lesson", "importance": None}
    )
    assert resolution.importance == 8
