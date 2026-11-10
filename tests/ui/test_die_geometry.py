from jarvis.ui.die_geometry import DieGeometry
from jarvis.ui.die_part import CAPTIONS, PARTS


def test_every_function_has_an_anchor_inside_its_own_block_and_a_margin():
    geometry = DieGeometry(58, 37)
    assert set(geometry.anchor) == set(CAPTIONS)
    for function, (col, row) in geometry.anchor.items():
        assert geometry.cell_fn[row][col] == function
    left = {f for f, side in geometry.side.items() if side == "left"}
    assert left == {"responder", "memory", "ear", "voice"}


def test_block_names_sit_on_their_blocks():
    geometry = DieGeometry(58, 37)
    for row, line in geometry.labels.items():
        for col, (_, i) in line.items():
            assert geometry.cell_fn[row][col] == PARTS[i].function


def test_leaders_run_from_the_block_to_the_edge():
    geometry = DieGeometry(58, 37)
    assert geometry.leaders["responder"][-1] == 0
    assert geometry.leaders["hands"][-1] == 57
    for cells in geometry.leaders.values():
        assert cells == sorted(cells) or cells == sorted(cells, reverse=True)


def test_every_leader_carries_dots_on_its_row_even_when_blocks_share_the_row():
    geometry = DieGeometry(58, 37)
    for function, (_, row) in geometry.anchor.items():
        margin = [c for c in geometry.leaders[function] if geometry.cell_fn[row][c] is None]
        assert any(geometry.bits[row][c] for c in margin), function


def test_every_block_has_an_interior_at_small_sizes():
    geometry = DieGeometry(40, 24)
    assert all(geometry.interior[i] for i in range(len(PARTS)))
