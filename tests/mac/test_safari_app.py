import json

import pytest

from jarvis.mac.access_error import AccessError
from jarvis.mac.focus_keeper import RAISE as RAISE_FRONT
from jarvis.mac.osa_error import OsaError
from jarvis.mac.safari.safari_app import (
    CLOSE_WINDOW,
    CLOSED,
    EMAIL,
    MOVE,
    NAVIGATE,
    OPEN,
    PAGE,
    RAISE,
    READING_LIST,
    SEARCH,
    SHOW,
    SOURCE,
    TABS,
    SafariApp,
)
from tests.mac.script_fake import ScriptedMac, scripted


def safari(outputs: list[str | Exception]) -> tuple[SafariApp, ScriptedMac]:
    """Returns `SafariApp` over a scripted Mac that answers its scripts with `outputs`."""
    app, mac = scripted("Safari", "com.apple.Safari")
    mac.queue("com.apple.Safari", *outputs)
    return SafariApp(app), mac


async def test_tabs_parse_every_window_tab():
    tabs = [{"window": 7, "tab": 1, "title": "Docs", "url": "https://a.org", "current": True}]
    app, mac = safari([json.dumps(tabs)])
    [tab] = await app.tabs()
    assert (tab.ref, tab.title, tab.current) == ("7:1", "Docs", True)
    assert mac.scripts == [(TABS, ())]


async def test_a_tab_name_and_page_code_reach_the_script_as_argv():
    app, mac = safari(["42"])
    assert await app.page("7:3", "document.title") == "42"
    assert mac.scripts == [(PAGE, ("7", "3", "document.title"))]


async def test_the_front_tab_is_two_empty_arguments():
    item = {"window": 7, "tab": 2, "title": "", "url": "https://b.org", "current": True}
    app, mac = safari([json.dumps(item)])
    await app.navigate("", "https://b.org")
    assert mac.scripts == [(NAVIGATE, ("", "", "https://b.org"))]


async def test_a_malformed_tab_name_answers_the_form():
    app, _ = safari([])
    with pytest.raises(ValueError, match="window:tab"):
        await app.page("tab two", "1")


async def test_a_closed_safari_and_automation_off_raise_access_errors():
    app, _ = safari([CLOSED, OsaError("Not authorized (-1743)")])
    with pytest.raises(AccessError, match="safari_open"):
        await app.tabs()
    with pytest.raises(AccessError, match="Automation"):
        await app.tabs()


async def test_open_makes_jarvis_window_then_adds_tabs_to_it_with_focus_restored():
    first = json.dumps({"window": 9, "tab": 1, "url": "https://a.org"})
    second = json.dumps({"window": 9, "tab": 2, "url": "https://b.org"})
    app, mac = safari([first, second])
    await app.open("https://a.org")
    await app.open("https://b.org")
    assert mac.scripts == [(OPEN, ("https://a.org", "")), (OPEN, ("https://b.org", "9"))]
    assert mac.ran(RAISE_FRONT) == [("501",)] * 2


async def test_source_show_move_and_email_send_the_tab_as_argv():
    item = {"window": 7, "tab": 1, "title": "Docs", "url": "https://a.org", "current": True}
    app, mac = safari(
        [json.dumps({**item, "text": "<html></html>"}), json.dumps(item), json.dumps(item), "ok"]
    )
    tab, source = await app.source("7:1")
    assert (tab.ref, source) == ("7:1", "<html></html>")
    await app.show("7:1")
    await app.move("7:1", "9")
    await app.email("7:1")
    assert mac.scripts == [
        (SOURCE, ("7", "1")),
        (SHOW, ("7", "1")),
        (MOVE, ("7", "1", "9")),
        (EMAIL, ("7", "1")),
    ]


async def test_closing_jarvis_window_makes_the_next_open_start_a_new_window():
    opened = json.dumps({"window": 9, "tab": 1, "url": "https://a.org"})
    app, mac = safari([opened, "ok", opened])
    tab = await app.open("https://a.org")
    await app.close_window(tab.ref)
    assert mac.scripts[1] == (CLOSE_WINDOW, ("9", "1"))
    await app.open("https://a.org")
    assert mac.scripts[2] == (OPEN, ("https://a.org", ""))


async def test_the_reading_list_and_search_scripts_take_their_values_as_argv():
    blank = json.dumps({"window": 9, "tab": 1, "url": "about:blank"})
    found = {"window": 9, "tab": 1, "title": "x", "url": "https://g.com/?q=landau"}
    app, mac = safari(["ok", blank, json.dumps(found), json.dumps(found)])
    await app.add_reading_list_item("https://a.org", "A", "")
    tab = await app.search("landau")
    assert tab.url == "https://g.com/?q=landau"
    assert mac.scripts[0] == (READING_LIST, ("https://a.org", "A", ""))
    assert mac.scripts[2] == (SEARCH, ("9", "1", "landau"))


async def test_raise_own_raises_the_window_jarvis_made():
    first = json.dumps({"window": 9, "tab": 1, "url": "https://a.org"})
    app, mac = safari([first, "ok"])
    with pytest.raises(ValueError, match="no Safari window of its own"):
        await app.raise_own()
    await app.open("https://a.org")
    await app.raise_own()
    assert mac.scripts[-1] == (RAISE, ("9",))
