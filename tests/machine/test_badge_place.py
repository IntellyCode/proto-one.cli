from pathlib import Path

from jarvis.machine.macos.badge_place import MARGIN, BadgePlace

MAIN = (0.0, 80.0, 1728.0, 1000.0)
SIDE = (1728.0, 0.0, 1920.0, 1080.0)
SIZE = (44.0, 22.0)


def test_the_default_is_the_main_screens_bottom_right(tmp_path: Path):
    place = BadgePlace(tmp_path / "badge.json", SIZE)
    assert place.origin([MAIN, SIDE]) == (1728.0 - 44.0 - MARGIN, 80.0 + MARGIN)


def test_a_saved_origin_comes_back_on_its_screen(tmp_path: Path):
    place = BadgePlace(tmp_path / "badge.json", SIZE)
    place.save((2000.0, 500.0), [MAIN, SIDE])
    assert BadgePlace(tmp_path / "badge.json", SIZE).origin([MAIN, SIDE]) == (2000.0, 500.0)


def test_a_save_into_the_menu_bar_or_the_dock_stays_inside_the_visible_frame(tmp_path: Path):
    place = BadgePlace(tmp_path / "badge.json", SIZE)
    assert place.save((100.0, 1075.0), [MAIN]) == (100.0, 1080.0 - 22.0)
    assert place.save((100.0, 10.0), [MAIN]) == (100.0, 80.0)


def test_an_origin_on_a_screen_gone_falls_back_to_the_default(tmp_path: Path):
    place = BadgePlace(tmp_path / "badge.json", SIZE)
    place.save((2000.0, 500.0), [MAIN, SIDE])
    assert place.origin([MAIN]) == (1728.0 - 44.0 - MARGIN, 80.0 + MARGIN)
