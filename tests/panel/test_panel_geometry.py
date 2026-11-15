import math
from types import SimpleNamespace

from jarvis.panel.panel_geometry import (
    MIN_HEIGHT,
    MIN_WIDTH,
    camera_place,
    clamp_frame,
    fit_frame,
    free_slot,
    panel_frame,
    rect_tuple,
)


def test_panel_frame_places_the_first_panel_at_the_top_right():
    assert panel_frame((0, 0, 1440, 900), 760, 560, 0) == (656, 316, 760, 560)


def test_each_panel_cascades_28_points_further():
    first = panel_frame((0, 0, 1440, 900), 760, 560, 0)
    second = panel_frame((0, 0, 1440, 900), 760, 560, 1)
    assert second[0] == first[0] - 28
    assert second[1] == first[1] - 28
    assert second[2:] == first[2:]


def test_a_small_screen_bounds_the_panel_at_eighty_percent():
    _, _, w, h = panel_frame((0, 0, 800, 600), 760, 560, 0)
    assert w == 640
    assert h == 480


def test_a_second_display_holds_the_panel_inside_it():
    x, y, w, h = panel_frame((1440, 0, 1920, 1080), 760, 560, 0)
    assert 1440 <= x <= 1440 + 1920 - w
    assert 0 <= y <= 1080 - h


def test_the_cascade_repeats_after_eight_panels():
    first = panel_frame((0, 0, 1440, 900), 760, 560, 0)
    ninth = panel_frame((0, 0, 1440, 900), 760, 560, 8)
    assert ninth == first


def test_free_slot_takes_the_lowest_slot_outside_the_used_ones():
    assert free_slot(set()) == 0
    assert free_slot({0, 1, 3}) == 2
    assert free_slot({1, 2}) == 0
    assert free_slot({0, 1, 2}) == 3


def test_rect_tuple_reads_origin_and_size_by_name():
    screen = SimpleNamespace(
        visibleFrame=lambda: SimpleNamespace(
            origin=SimpleNamespace(x=0.0, y=87.0),
            size=SimpleNamespace(width=1728.0, height=997.0),
        )
    )
    visible = rect_tuple(screen.visibleFrame())
    assert visible == (0.0, 87.0, 1728.0, 997.0)
    assert panel_frame(visible, 760, 560, 0) == (944.0, 500.0, 760, 560)


SCREEN = (0.0, 0.0, 1440.0, 900.0)


def test_a_frame_inside_a_screen_stays():
    assert clamp_frame((100.0, 100.0, 400.0, 300.0), [SCREEN]) == (100.0, 100.0, 400.0, 300.0)


def test_a_frame_right_of_the_screen_moves_onto_it():
    assert clamp_frame((2000.0, 100.0, 400.0, 300.0), [SCREEN]) == (1040.0, 100.0, 400.0, 300.0)


def test_a_frame_larger_than_the_screen_shrinks():
    assert clamp_frame((0.0, 0.0, 2000.0, 1500.0), [SCREEN]) == (0.0, 0.0, 1440.0, 881.0)


def test_a_frame_on_a_removed_display_moves_to_the_nearest_screen():
    screens = [SCREEN, (1440.0, 0.0, 1920.0, 1080.0)]
    assert clamp_frame((3500.0, 100.0, 400.0, 300.0), screens) == (2960.0, 100.0, 400.0, 300.0)
    assert clamp_frame((-300.0, 100.0, 400.0, 300.0), screens) == (0.0, 100.0, 400.0, 300.0)


def test_a_collapsed_frame_opens_at_the_minimum_size():
    x, y, w, h = clamp_frame((10.0, 10.0, 300.0, 0.0), [SCREEN])
    assert (x, y, w) == (10.0, 10.0, 300.0)
    assert h == MIN_HEIGHT


def test_fit_frame_grows_the_panel_to_its_content():
    assert fit_frame((100.0, 100.0, 400.0, 300.0), (700.0, 500.0), [SCREEN]) == (
        0.0,
        0.0,
        700.0,
        500.0,
    )


def test_fit_frame_keeps_the_top_right_corner():
    assert fit_frame((200.0, 200.0, 400.0, 300.0), (300.0, 250.0), [SCREEN]) == (
        300.0,
        250.0,
        300.0,
        250.0,
    )


def test_fit_frame_caps_at_eighty_percent_of_the_visible_frame():
    x, y, w, h = fit_frame((100.0, 100.0, 300.0, 200.0), (2000.0, 1500.0), [SCREEN])
    assert (x, y, w, h) == (0.0, 0.0, 1152.0, 720.0)


def test_fit_frame_caps_a_screenshot_at_eighty_percent_of_the_screen():
    _, _, w, h = fit_frame(
        (900.0, 400.0, 560.0, 400.0), (2940.0, 1912.0), [(0.0, 0.0, 1512.0, 944.0)]
    )
    assert w <= 0.8 * 1512.0
    assert h <= 0.8 * 944.0


def test_fit_frame_keeps_the_minimum_size():
    _, _, w, h = fit_frame((100.0, 100.0, 400.0, 300.0), (0.0, 0.0), [SCREEN])
    assert (w, h) == (MIN_WIDTH, MIN_HEIGHT)


def test_camera_place_frames_a_box_from_its_center():
    center, distance = camera_place((0, 0, 0), (2, 2, 2))
    assert center == (1, 1, 1)
    assert distance == math.sqrt(3) * 2.5


def test_a_degenerate_box_keeps_a_small_camera_distance():
    _, distance = camera_place((1, 2, 3), (1, 2, 3))
    assert distance == 0.0025
