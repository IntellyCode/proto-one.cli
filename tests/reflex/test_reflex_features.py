import numpy as np

from jarvis.reflex.reflex_features import DIMENSIONS, EMBEDDING, ReflexFeatures


def vectors(count: int) -> np.ndarray:
    column = np.arange(1, count + 1, dtype=np.float32)[:, None]
    return column * np.ones((count, EMBEDDING), np.float32)


def test_the_vector_holds_mean_last_max_previous_line_and_flag():
    user, previous = vectors(3), np.full(EMBEDDING, 7.0, dtype=np.float32)
    out = ReflexFeatures().vector(previous, user)
    assert out.shape == (DIMENSIONS,) and out.dtype == np.float32
    assert DIMENSIONS == 3073
    assert (out[:EMBEDDING] == 2.0).all()
    assert (out[EMBEDDING : 2 * EMBEDDING] == 3.0).all()
    assert (out[2 * EMBEDDING : 3 * EMBEDDING] == 3.0).all()
    assert (out[3 * EMBEDDING : 4 * EMBEDDING] == 7.0).all()
    assert out[-1] == 1.0


def test_the_max_block_takes_the_largest_value_of_each_dimension():
    user = np.zeros((2, EMBEDDING), dtype=np.float32)
    user[0, 5], user[1, 6], user[1, 5] = 4.0, 9.0, -1.0
    out = ReflexFeatures().vector(None, user)
    assert out[2 * EMBEDDING + 5] == 4.0 and out[2 * EMBEDDING + 6] == 9.0


def test_without_a_previous_line_its_block_and_the_flag_are_zero():
    out = ReflexFeatures().vector(None, vectors(1))
    assert (out[:EMBEDDING] == 1.0).all() and (out[EMBEDDING : 3 * EMBEDDING] == 1.0).all()
    assert not out[3 * EMBEDDING :].any()
