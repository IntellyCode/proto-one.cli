import pytest

from jarvis.mac.whatsapp import whatsapp_app
from jarvis.mac.whatsapp.whatsapp_app import WhatsAppApp, clean
from jarvis.machine.macos.text_typer import AX_ACCESS
from tests.mac.whatsapp_fakes import MARK, El, World


@pytest.fixture(autouse=True)
def quick_waits(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(whatsapp_app, "WAIT_S", 0.05)


@pytest.fixture(autouse=True)
def system_events(monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    commands: list[list[str]] = []
    monkeypatch.setattr(
        whatsapp_app.subprocess,
        "run",
        lambda command, check, capture_output, timeout: commands.append(command),
    )
    return commands


def driver(world: World) -> WhatsAppApp:
    return WhatsAppApp(world.ax, world.apps, world.quartz, world.clipboard, 0.001, 10.0)


def test_open_presses_the_exact_visible_row_and_returns_the_header():
    world = World()
    assert driver(world).open("Anna") == "Anna"
    assert world.log == ["open Anna"]
    assert world.front


def test_a_row_that_ignores_its_press_hands_over_to_the_search():
    world = World()
    world.dead = {"Family"}
    assert driver(world).open("Family") == "Family"
    assert world.log == ["open Family"]
    assert world.search.attrs.get("AXValue") is None


def test_open_leaves_a_search_that_covers_the_chat_list():
    world = World()
    world.focused, world.covered = world.search, True
    assert driver(world).open("Family") == "Family"
    assert not world.covered and world.log == ["open Family"]


def test_a_cleared_search_leaves_the_search_mode():
    world = World()
    driver(world).search("anna")
    assert world.focused is None


def test_open_finds_a_chat_outside_the_list_through_search_and_clears_the_search():
    world = World()
    assert driver(world).open("Zoe") == "Zoe"
    assert world.search.attrs.get("AXValue") is None
    assert world.results.children == []


def test_an_ambiguous_name_lists_its_candidates_and_opens_nothing():
    world = World()
    with pytest.raises(ValueError, match="No chat is named Ann; candidates: Anna, Anna Lee."):
        driver(world).open("Ann")
    assert world.log == [] and world.results.children == []


def test_an_unknown_name_matches_nothing():
    with pytest.raises(ValueError, match="No chat matches Qux."):
        driver(World()).open("Qux")


def test_search_answers_chat_names_only_and_clears():
    world = World()
    assert driver(world).search("anna") == ["Anna", "Anna Lee"]
    assert world.results.children == []


def test_chat_rows_answer_names_without_previews_or_filters():
    world = World()
    world.open_chat("Anna")
    names = driver(world).chats()
    assert names == ["Anna", "Jarvis Testing", "Family"]
    assert not any("preview" in name or "Unread" in name for name in names)


def test_clean_strips_the_invisible_marks():
    assert clean(MARK + "‪Anna‬ ") == "Anna"
    assert clean(None) == ""


def test_send_refuses_a_chat_that_holds_a_draft():
    world = World()
    world.composer.attrs["AXValue"] = "half a thought"
    with pytest.raises(RuntimeError, match="half a thought"):
        driver(world).send_message("Anna", "Hello")
    assert world.sent == []
    assert world.composer.attrs["AXValue"] == "half a thought"


def test_send_pastes_the_lines_exactly_and_presses_send_once():
    world = World()
    reply = driver(world).send_message("Anna", "line one\nline two")
    assert world.sent == ["line one\nline two"]
    assert world.log.count("send") == 1
    assert "line one\nline two" in reply
    assert MARK not in reply


def test_a_composer_that_differs_from_the_text_sends_nothing_and_is_cleared():
    world = World()
    world.mangle = lambda text: text[:3]
    with pytest.raises(RuntimeError, match="nothing sent"):
        driver(world).send_message("Anna", "Hello there")
    assert world.sent == []
    assert world.composer.attrs["AXValue"] is None


def test_send_file_walks_the_attach_flow_and_presses_the_preview_send():
    world = World()
    reply = driver(world).send_file("Anna", "/tmp/report.pdf", "file", "the report")
    assert world.log == ["open Anna", "attach", "file", "goto", "ok", "preview-send"]
    assert world.sent_files == [("/tmp/report.pdf", "file", "the report")]
    assert "report.pdf" in reply


def test_a_photo_goes_through_photos_and_videos():
    world = World()
    driver(world).send_file("Anna", "/tmp/report.pdf", "photo", "")
    assert world.sent_files == [("/tmp/report.pdf", "photo", "")]
    assert "photo" in world.log


def test_a_failure_after_the_panel_opened_cancels_it():
    world = World()
    with pytest.raises(RuntimeError, match="no file"):
        driver(world).send_file("Anna", "/tmp/other.pdf", "file", "")
    assert world.sent_files == [] and world.transient.children == []
    assert "cancel" in world.log


def test_a_missing_attach_item_closes_the_attach_menu():
    world = World()
    popover = El("AXPopover")

    def show():
        world.transient.children = [popover]

    world.attach.press = show
    with pytest.raises(RuntimeError, match="attach menu"):
        driver(world).send_file("Anna", "/tmp/report.pdf", "file", "")
    assert "AXCancel" in popover.actions
    assert world.sent_files == []


def test_a_call_the_chat_does_not_offer_raises_and_starts_nothing():
    world = World(call_enabled=False)
    app = driver(world)
    app.open("Anna")
    assert app.call_available("voice") is False
    with pytest.raises(RuntimeError, match="offers no voice call in Anna"):
        app.call("Anna", "voice")
    assert world.calls == []


def test_a_call_presses_the_chat_menu_item():
    world = World()
    driver(world).call("Anna", "video")
    assert world.calls == ["video"]


def test_scroll_messages_wheels_at_the_table_centre():
    world = World()
    world.open_chat("Anna")
    driver(world).scroll_messages("up", 2)
    assert world.scrolls == [(15, (300.0, 350.0))] * 2
    driver(world).scroll_messages("down", 1)
    assert world.scrolls[-1][0] == -15


def test_scroll_chats_performs_the_page_action():
    world = World()
    driver(world).scroll_chats("down", 3)
    assert world.table.actions == ["AXScrollDownByPage"] * 3


def test_messages_answers_the_last_bubbles_stripped():
    world = World()
    app = driver(world)
    app.send_message("Anna", "one")
    app.send_message("Anna", "two")
    last = app.messages(1)
    assert len(last) == 1 and last[0].startswith("Your message, two")


def test_a_windowless_app_launches_through_open(monkeypatch: pytest.MonkeyPatch):
    world = World()
    world.window_open = False

    def launch(command: list[str], check: bool, capture_output: bool = True, timeout: float = 1.0):
        if command[0] == "open":
            assert command == ["open", "-b", "net.whatsapp.WhatsApp"]
            world.window_open, world.front = True, True

    monkeypatch.setattr(whatsapp_app.subprocess, "run", launch)
    assert driver(world).chats() == ["Anna", "Jarvis Testing", "Family"]


def test_a_missing_accessibility_grant_raises_its_instruction():
    world = World()
    world.ax.trusted = False
    with pytest.raises(RuntimeError, match=AX_ACCESS):
        driver(world).chats()


def test_activation_raises_the_process_and_its_main_window(system_events):
    world = World()
    driver(world).chats()
    assert whatsapp_app.FRONT in system_events
    assert world.raised
    assert world.window.attrs["AXMain"] is True
    assert "AXRaise" in world.window.actions


def test_a_composer_that_takes_focus_only_after_the_raise_receives_the_text():
    world = World()
    world.focus_needs_raise = True
    app = driver(world)
    app._focused(world.composer, "composer")
    assert world.focused is world.composer


def test_a_composer_that_focuses_on_press_only_receives_the_text():
    world = World()
    world.focus_needs_raise = True
    world.composer.press = lambda: setattr(world, "focused", world.composer)
    app = driver(world)
    app._raise = lambda: None
    reply = app.send_message("Anna", "hello")
    assert world.sent == ["hello"]
    assert "hello" in reply


def test_a_composer_that_never_takes_focus_raises_the_error():
    world = World()
    world.focus_needs_raise = True
    app = driver(world)
    app._raise = lambda: None
    with pytest.raises(RuntimeError, match="takes no focus"):
        app._focused(world.composer, "composer")


def test_open_presses_a_row_that_looks_selected_while_the_header_shows_another_chat():
    world = World()
    world.open_chat("Jarvis Testing")
    world.header.attrs["AXDescription"] = MARK + "Zoe"
    row = next(
        element
        for element in world.table.children
        if element.attrs.get("AXDescription") == MARK + "Jarvis Testing"
    )
    row.press = lambda: world.open_chat("Jarvis Testing")
    assert driver(world).open("Jarvis Testing") == "Jarvis Testing"
    assert world.log.count("open Jarvis Testing") == 2


def test_a_hung_system_events_becomes_a_tool_error_line(monkeypatch: pytest.MonkeyPatch):
    def hang(command, check, capture_output, timeout):
        raise whatsapp_app.subprocess.TimeoutExpired(command, timeout)

    monkeypatch.setattr(whatsapp_app.subprocess, "run", hang)
    with pytest.raises(RuntimeError, match="osascript ran past 10 s"):
        driver(World()).chats()


def test_the_front_is_read_from_the_window_list_while_the_workspace_reports_another_app():
    world = World()
    app = driver(world)
    assert not app._is_front()
    world.front = True
    assert app._is_front()


def test_a_whatsapp_launched_after_startup_is_found():
    world = World()
    world.launched = False
    app = driver(world)
    assert app._window() is None
    world.launched = True
    assert app._window() is not None
