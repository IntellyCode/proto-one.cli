from jarvis.ui.die_geometry import DieGeometry
from jarvis.ui.die_part import CAPTIONS, PARTS


def test_every_function_has_an_anchor_inside_its_own_block_and_a_margin():
    geometry = DieGeometry(58, 37)
    assert set(geometry.anchor) == set(CAPTIONS)
    for function, (col, row) in geometry.anchor.items():
        assert geometry.cell_fn[row][col] == function
    left = {f for f, side in geometry.side.items() if side == "left"}
    assert left == {"responder", "memory", "ear", "voice"}


def test_every_block_has_an_interior_at_small_sizes():
    geometry = DieGeometry(40, 24)
    assert all(geometry.interior[i] for i in range(len(PARTS)))
