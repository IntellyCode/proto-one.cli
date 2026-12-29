import asyncio

from tools.tui_harness import capture

FRAMES = [
    "listening",
    "provisional",
    "recorded",
    "answer",
    "tool",
    "cut",
    "typed",
    "typed_reply",
    "agent_report",
    "usage",
    "dropped",
    "reload",
]


def test_session_saves_each_frame_as_svg_and_text(tmp_path):
    frames = asyncio.run(capture(tmp_path))

    assert frames == FRAMES
    for name in FRAMES:
        assert (tmp_path / f"{name}.svg").read_text().startswith("<svg")
        assert (tmp_path / f"{name}.txt").is_file()


def test_text_frames_show_the_owner_and_the_replies_as_they_happen(tmp_path):
    asyncio.run(capture(tmp_path))

    assert "So what did Jarvis write about uncertainty?" in (tmp_path / "recorded.txt").read_text()
    assert "Knight calls it uncertainty" in (tmp_path / "answer.txt").read_text()
    assert "which chapter was that" in (tmp_path / "typed.txt").read_text()


def test_reload_frame_shows_the_turns_of_the_session(tmp_path):
    asyncio.run(capture(tmp_path))

    reload = (tmp_path / "reload.txt").read_text()
    assert "So what did Jarvis write about uncertainty?" in reload
    assert "It is in the March reading, chapter 7." in reload
