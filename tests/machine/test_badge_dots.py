from jarvis.machine.macos.badge_dots import DOT_D, TALL, BadgeDots

DOTS = BadgeDots()


def test_silence_leaves_three_still_dim_dots():
    dots = DOTS.recording(0.0, 1.3)
    assert [d.height for d in dots] == [DOT_D] * 3
    assert {d.alpha for d in dots} == {0.55}


def test_a_loud_level_stretches_the_middle_dot_most():
    dots = DOTS.recording(1.0, 0.0)
    assert dots[1].height == DOT_D + TALL
    assert dots[0].height < dots[1].height and dots[2].height < dots[1].height


def test_the_last_pass_runs_a_light_across_the_dots():
    first, later = DOTS.finishing(0.0), DOTS.finishing(0.2)
    assert max(range(3), key=lambda i: first[i].alpha) == 0
    assert max(range(3), key=lambda i: later[i].alpha) != 0


def test_the_settle_gathers_the_dots_and_fades_them():
    start, end = DOTS.pasted(0.0), DOTS.pasted(1.0)
    assert [d.dx for d in start] == [-8.0, 0.0, 8.0]
    assert [d.dx for d in end] == [0.0, 0.0, 0.0]
    assert {d.alpha for d in end} == {0.0}
