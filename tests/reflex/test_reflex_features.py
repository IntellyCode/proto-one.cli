import numpy as np

from jarvis.reflex.reflex_features import DIMENSIONS, EMBEDDING, ReflexFeatures


def vectors(count: int) -> np.ndarray:
    column = np.arange(1, count + 1, dtype=np.float32)[:, None]
    return column * np.ones((count, EMBEDDING), np.float32)


def test_the_vector_holds_the_mean_the_last_sentence_the_previous_line_and_the_flag():
    user, previous = vectors(3), np.full(EMBEDDING, 7.0, dtype=np.float32)
    out = ReflexFeatures().vector(previous, user)
    assert out.shape == (DIMENSIONS,) and out.dtype == np.float32
    assert DIMENSIONS == 2305
    assert (out[:EMBEDDING] == 2.0).all()
    assert (out[EMBEDDING : 2 * EMBEDDING] == 3.0).all()
    assert (out[2 * EMBEDDING : 3 * EMBEDDING] == 7.0).all()
    assert out[-1] == 1.0


def test_without_a_previous_line_its_block_and_the_flag_are_zero():
    out = ReflexFeatures().vector(None, vectors(1))
    assert (out[:EMBEDDING] == 1.0).all() and (out[EMBEDDING : 2 * EMBEDDING] == 1.0).all()
    assert not out[2 * EMBEDDING :].any()
