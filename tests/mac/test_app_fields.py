"""Every argument of a Music, WhatsApp, iWork, Books, screen and `show_app` tool, down to the Mac.

`app_fields.json` holds, for each case of `CASES`, what reached the scripts, the WhatsApp window,
the typer and the screen, whether the owner's front app holds the front afterwards, and the
replies.
"""

import json
import os
import sqlite3
import time
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from jarvis.config.automation_config import AutomationConfig
from jarvis.mac import Mac
from jarvis.mac.books import book_notes, books_library
from jarvis.mac.iwork.iwork_documents import IWorkDocuments
from jarvis.mac.osa_error import OsaError
from jarvis.mac.osa_runner import OsaRunner
from jarvis.mac.screen.screen_shot import ScreenShot
from jarvis.mac.screen.window_finder import WindowFinder
from jarvis.mac.screen.window_info import WindowInfo
from jarvis.mac.whatsapp.whatsapp_app import WhatsAppApp
from jarvis.tools import Access, Toolset, send_approval
from tests.mac.case_table import check, check_rows
from tests.mac.epub_fake import write_epub
from tests.rig.permission import invoke

EXPECTED = Path(__file__).with_name("app_fields.json")
TERMINAL = "501\tcom.apple.Terminal"
CODE = "c0de00"
BUNDLES = {"music": "com.apple.Music", "whatsapp": "net.whatsapp.WhatsApp"}

# One marker per script, the first that its text holds naming it.
SCRIPTS = {
    "music.search": "app.search(app.libraryPlaylists",
    "music.play_track": "app.play(t[0])",
    "music.play_playlist": "app.play(p[0])",
    "music.play_album": "app.play(pl)",
    "music.playlists": "count:Number(p.tracks.length)",
    "music.tracks": "all=p[0].tracks()",
    "music.create": 'if(p.length)return "ok";',
    "music.rename": "p[0].name=a[1]",
    "music.add": "app.duplicate(t,{to:p[0]})",
    "music.remove": "const t=p[0].tracks.whose",
    "music.delete": "app.delete(p[0])",
    "music.rate": "t.favorited",
    "music.airplay_select": "currentAirplayDevices=picked",
    "music.airplay": "const all=app.airplayDevices();const out",
    "music.eq": "app.currentEQPreset",
    "music.settings": "app.soundVolume",
    "music.act": "fast forward",
    "music.state": "player state",
    "player.act": "playpause",
    "iwork.list": "out.push({name:ds[i].name()",
    "iwork.open": "app.open(Path(a[1]))",
    "iwork.make": "app.Document(props).make()",
    "iwork.state": "String(d.modified())+",
    "iwork.send": 'if(a[2]==="save")',
    "iwork.export": "app.export(doc",
    "iwork.close": "holds unsaved changes",
    "iwork.discard": 'if(d)app.close(d,{saving:"no"})',
    "iwork.password": "setPassword",
    "pages.read": "d.placeholderTexts.tag()",
    "pages.locate": "spans paragraphs",
    "pages.format": "retag_placeholder",
    "pages.write": "d.bodyText=a[3]",
    "keynote.read": "layouts:d.slideLayouts.name()",
    "keynote.edit": "function fill(d,s,o)",
    "keynote.arrange": "move slide n of d",
    "numbers.read": "formulas:a[2]",
    "numbers.edit": '"add_sheet"',
    "content.edit": "function styled",
    "content.outline": "const entry={tables:[],items:[]}",
    "iwork.id": "return doc(Application(a[0]),a[1]).id()",
    "show": "to activate",
}
PLAYING = "playing\tSo What\tMiles Davis\tKind of Blue\t65\t545"
AFTER = {
    "pause": PLAYING.replace("playing", "paused"),
    "stop": "stopped",
    "next": PLAYING.replace("So What", "Blue in Green"),
    "previous": PLAYING.replace("So What", "Freddie"),
}
TRACK = {
    "id": "t1",
    "name": "So What",
    "artist": "Miles Davis",
    "album": "Kind of Blue",
    "duration": 545.0,
}
SLIDE = {
    "n": 1,
    "layout": "Blank",
    "title": "Plan",
    "body": "",
    "notes": "say hello",
    "skipped": True,
    "transition": "dissolve",
}
ANSWERS = {
    "music.search": [TRACK],
    "music.playlists": [
        {"name": "Running", "count": 2, "smart": False},
        {"name": "Mix", "count": 5, "smart": True},
    ],
    "music.tracks": [TRACK],
    "music.play_album": {"count": 9, "id": "PID"},
    "music.airplay": [{"name": "Kitchen", "selected": True, "available": False}],
    "music.eq": {"preset": "Rock", "enabled": True},
    "iwork.open": "opened",
    "iwork.make": "new",
    "iwork.id": "id9",
    "pages.read": {"sections": ["abcdefghij", "second"], "placeholders": ["name"]},
    "pages.locate": {"n": 2, "text": "The line"},
    "pages.format": "12",
    "pages.write": "34",
    "keynote.read": {
        "layouts": ["Blank"],
        "slides": [SLIDE, {**SLIDE, "n": 2, "skipped": False, "transition": ""}],
    },
    "keynote.edit": "1\t2\ttrue",
    "keynote.arrange": "3",
    "numbers.read": [
        {
            "name": "S1",
            "tables": [
                {"name": "T1", "rows": [["a", 1], ["", None]], "formulas": [["", "=A1"], ["", ""]]}
            ],
        },
        {"name": "S2", "tables": [{"name": "T2", "rows": [["b"]], "formulas": [[""]]}]},
    ],
    "numbers.edit": "sheet done",
    "content.edit": "table done",
    "content.outline": [
        {
            "tables": [{"name": "T", "rows": [["x"]]}],
            "items": [
                {"item": "shape", "index": 1, "position": "1,2", "size": "3x4", "text": "hi"}
            ],
        }
    ],
    "iwork.password": "true",
}


class World:
    """The Mac as the tools see it: canned answers, the calls and the front."""

    def __init__(self, home: str):
        self.home = home
        self.calls: list[list] = []
        self.front = TERMINAL
        self.running = True
        self.errors: dict[str, str] = {}
        self.sent = "gone"
        self.playing = PLAYING
        # Answers one case gives in place of the standard ones, by script label.
        self.answers: dict = {}

    def reset(self):
        """Returns the Mac to its first state."""
        self.calls, self.front, self.running, self.errors = [], TERMINAL, True, {}
        self.playing, self.answers = PLAYING, {}

    async def run(self, command: tuple[str, ...], timeout_s: float | None) -> str:
        """Answers one command."""
        if command[0] == "open":
            self.calls.append(["launch", command[-1]])
            self.running = True
            return ""
        script = command[command.index("-e") + 1]
        args = list(command[command.index("--") + 1 :])
        if ".running()" in script:
            return "true" if self.running else "false"
        if "frontmost:true" in script:
            return self.front
        if "unixId:parseInt" in script:
            self.front = TERMINAL
            return "ok"
        label = next(name for name, marker in SCRIPTS.items() if marker in script)
        app = args[0] if label.split(".")[0] not in ("music", "player") else BUNDLES["music"]
        self.front = f"9\t{app}"
        self.calls.append([label, *args, *([] if timeout_s is None else [timeout_s])])
        if label in self.errors:
            raise OsaError(self.errors[label])
        if label == "iwork.send":
            _, mode, target = args[1:]
            self.sent = "gone" if mode == "close" else f"false\t{target}"
        if label == "iwork.state":
            return self.sent
        if label == "iwork.list":
            path = f"{self.home}/work/a.pages"
            return json.dumps(
                [
                    {"name": "a.pages", "path": path, "modified": True},
                    {"name": "closed", "path": f"{self.home}/closed.pages", "modified": False},
                    {"name": "new", "path": "", "modified": False},
                ]
            )
        if label in ("player.act", "music.act"):
            self.playing = AFTER.get(args[0], PLAYING)
        if label == "music.state":
            return self.playing
        if label == "keynote.edit" and args[2] != "play":
            return "1\t2"
        answer = self.answers.get(label, ANSWERS.get(label, "ok"))
        return answer if isinstance(answer, str) else json.dumps(answer)


def call(tool: str, /, **args):
    return (tool, args)


def each(tool: str, base: dict, fields: dict) -> list:
    """The tool with its base arguments, with each value of each field, and each base one gone."""
    cases = [[call(tool, **base)]]
    cases += [
        [call(tool, **{**base, field: value})]
        for field, values in fields.items()
        for value in values
    ]
    cases += [[call(tool, **{k: v for k, v in base.items() if k != field})] for field in base]
    return cases


def one(tool: str, /, *variants: dict) -> list:
    """One case per set of arguments."""
    return [[call(tool, **args)] for args in variants]


DOC = "<tmp>/work/a.pages"
DECK = "<tmp>/work/d.key"
SHEET = "<tmp>/work/s.numbers"
PATHS = ["", "relative.pages", "<tmp>/a.txt", "<tmp>/closed.pages", "<tmp>/outside.pages"]


def edit(tool: str, path: str, *variants: dict) -> list:
    return [[call(tool, path=path, **args)] for args in variants]


TABLE_OPS = (
    {"op": "add_table", "name": "N", "rows": 2, "columns": 3},
    {"op": "add_table", "name": "", "rows": 2, "columns": 3},
    {"op": "add_table"},
    {"op": "delete_table"},
    {"op": "delete_table", "table": ""},
    {"op": "set_table", "props": {}},
    {"op": "set_table", "table": "T", "props": {"name": "U"}},
    {"op": "set_cells", "start": "B2", "values": [["a", 1, 1.5, True]]},
    {"op": "set_cells", "start": "B2", "values": []},
    {"op": "set_cells", "start": "", "values": [["a"]]},
    {"op": "set_cells", "start": "B2"},
    {"op": "set_range", "range": "A1:B2"},
    {"op": "set_range", "range": "A1", "value": "v", "props": {"text_color": "#ff0000"}},
    {"op": "set_range", "range": "A1", "value": ""},
    {"op": "set_range", "range": "A1", "value": 0},
    {"op": "set_range", "range": "", "props": {"text_color": "red"}},
    {"op": "merge", "range": "B2:C3"},
    {"op": "unmerge", "range": "B2:C3"},
    {"op": "clear", "range": "B2:C3"},
    {"op": "clear"},
    {"op": "sort", "column": "B", "direction": "ascending"},
    {"op": "sort", "column": "B", "direction": "descending", "range": "A1:B3"},
    {"op": "sort", "column": "", "direction": "ascending"},
    {"op": "add_rows", "count": 2},
    {"op": "add_columns", "count": 1},
    {"op": "delete_rows", "row": 2},
    {"op": "delete_rows", "row": 2, "count": 3},
    {"op": "delete_columns", "column": "C"},
    {"op": "row_height", "row": 1, "height": 20},
    {"op": "column_width", "column": "A", "width": 40.5},
    {"op": "add_item", "item": "shape"},
    {"op": "add_item", "item": "image", "file": "<tmp>/a.txt", "props": {"position": [1, 2]}},
    {"op": "add_item", "item": "image", "file": ""},
    {"op": "add_item", "item": "image", "file": "<tmp>/closed.png"},
    {"op": "add_item", "item": "image", "file": "relative.png"},
    {"op": "set_item", "item": "shape", "index": 2, "props": {"color": "#000000"}},
    {"op": "set_item", "item": "shape"},
    {"op": "delete_item", "item": "shape"},
    {"op": "set_document", "props": {}},
    {"op": "set_document"},
)
CASES = [
    [call("music_now_playing")],
    [("world", {"running": False}), call("music_now_playing")],
    *each(
        "music_control",
        {"action": "play"},
        {"action": ["pause", "next", "previous", "stop", "resume", "back_track", ""]},
    ),
    [("world", {"running": False}), call("music_control", action="pause")],
    [("world", {"running": False}), call("music_control", action="back_track")],
    *one(
        "music_set",
        {},
        {"volume": 0},
        {"volume": 50},
        {"mute": False},
        {"mute": True},
        {"shuffle": False},
        {"repeat": "off"},
        {"repeat": ""},
        {"position_s": 0},
        {"position_s": 12.5},
        {"volume": 5, "mute": True, "shuffle": True, "repeat": "all", "position_s": 3},
    ),
    *each(
        "music_search",
        {"query": "blue"},
        {"query": [""], "kind": ["songs", "albums", "artists", "all"], "n": [3, 200, 0]},
    ),
    *one(
        "music_play",
        {},
        {"track_id": "t1"},
        {"track_id": ""},
        {"track_id": "t1", "playlist": "Mix"},
        {"playlist": "Mix"},
        {"playlist": "Mix", "shuffle": True},
        {"playlist": "Mix", "shuffle": False},
        {"album": "Blue"},
        {"album": "Blue", "artist": "Joni"},
        {"album": "Blue", "artist": ""},
        {"album": "Blue", "shuffle": True},
        {"album": ""},
        {"track_id": "", "album": "Blue"},
    ),
    [call("music_playlists")],
    *each("music_playlist_tracks", {"playlist": "Mix"}, {"playlist": [""], "n": [3, 0]}),
    *each("music_playlist_create", {"name": "New"}, {"name": [""]}),
    *each("music_playlist_rename", {"name": "Mix", "new_name": "New"}, {"new_name": [""]}),
    *each(
        "music_playlist_add",
        {"playlist": "Mix", "track_ids": ["t1", "t2"]},
        {"playlist": [""], "track_ids": [[]]},
    ),
    *each(
        "music_playlist_remove",
        {"playlist": "Mix", "track_id": "t1"},
        {"playlist": ["Gone", ""], "track_id": ["t9", ""]},
    ),
    *each("music_playlist_delete", {"name": "Mix"}, {"name": ["Gone", ""]}),
    *one(
        "music_rate",
        {},
        {"track_id": "t1"},
        {"track_id": ""},
        {"favorited": True},
        {"favorited": False},
        {"disliked": True},
        {"rating": 0},
        {"rating": 80},
    ),
    *one("music_airplay", {}, {"select": ["Kitchen"]}, {"select": []}),
    *one("music_eq", {}, {"preset": "Rock"}, {"preset": ""}, {"enabled": False}, {"enabled": True}),
    [("world", {"errors": {"music.playlists": "(-1743)"}}), call("music_playlists")],
    [("world", {"running": False}), call("music_playlists")],
    *one("whatsapp_chats", {}, {"query": "ann"}, {"query": ""}),
    *each("whatsapp_open", {"chat": "Anna"}, {"chat": [""]}),
    *each(
        "whatsapp_scroll",
        {"area": "chats", "direction": "down"},
        {"area": ["messages", ""], "direction": ["up", ""], "pages": [3, 0, 11]},
    ),
    *each(
        "whatsapp_send",
        {"chat": "Anna", "message": "Hi\nthere"},
        {"chat": [""], "message": [""], "confirm": ["", "000000"]},
    ),
    [
        call("whatsapp_send", chat="Anna", message="Hi"),
        call("whatsapp_send", chat="Anna", message="Hi", confirm=CODE),
        call("whatsapp_send", chat="Anna", message="Hi", confirm=CODE),
    ],
    [
        call("whatsapp_send", chat="Anna", message="Hi"),
        call("whatsapp_send", chat="Anna", message="Bye", confirm=CODE),
    ],
    [
        call("whatsapp_send", chat="Anna", message="Hi"),
        call("whatsapp_send", chat="Family", message="Hi", confirm=CODE),
    ],
    *each(
        "whatsapp_send_file",
        {"chat": "Anna", "path": "<tmp>/a.txt"},
        {
            "chat": [""],
            "path": ["", "relative", "~/x", "<tmp>", "<tmp>/none", "<tmp>/closed"],
            "kind": ["file", "photo", ""],
            "caption": ["the report", ""],
            "confirm": ["", "000000"],
        },
    ),
    [
        call("whatsapp_send_file", chat="Anna", path="<tmp>/a.txt", caption="c", kind="photo"),
        call(
            "whatsapp_send_file",
            chat="Anna",
            path="<tmp>/a.txt",
            caption="c",
            kind="photo",
            confirm=CODE,
        ),
    ],
    *each("whatsapp_call", {"chat": "Anna", "kind": "voice"}, {"kind": ["video", ""]}),
    [call("whatsapp_call", chat="Nobody", kind="video")],
    [call("iwork_documents")],
    [("world", {"running": False}), call("iwork_documents")],
    *each(
        "iwork_read",
        {"path": DOC},
        {
            "path": PATHS,
            "section": [2, 3, 0],
            "items": [True, False],
            "offset": [5, 0, 500],
            "sheet": [""],
        },
    ),
    *each(
        "iwork_read",
        {"path": DECK},
        {"first_slide": [2, 1], "last_slide": [1, 2], "items": [True]},
    ),
    *each(
        "iwork_read",
        {"path": SHEET},
        {"sheet": ["S2", "none", ""], "table": ["T1", ""], "formulas": [True, False]},
    ),
    [("world", {"errors": {"iwork.open": "JARVIS:stays closed"}}), call("iwork_read", path=DOC)],
    [("world", {"errors": {"pages.read": "(-1743)"}}), call("iwork_read", path=DOC)],
    *each(
        "iwork_create",
        {"path": "<tmp>/work/new.pages"},
        {"path": PATHS, "template": ["Blank", ""]},
    ),
    *one("iwork_create", {"path": "<tmp>/work/new.key", "template": "White"}),
    [("world", {"errors": {"iwork.make": "JARVIS:No template"}}), call("iwork_create", path=DOC)],
    [("world", {"running": False}), call("iwork_create", path="<tmp>/work/new.numbers")],
    *each(
        "iwork_save",
        {"path": DOC},
        {
            "path": PATHS,
            "save_as": ["<tmp>/work/b.pages", "", "<tmp>/work/b.key", "<tmp>/b.pages"],
            "password": ["tulip", ""],
            "hint": ["flower", ""],
            "remove_password": [True, False],
        },
    ),
    *one(
        "iwork_save",
        {"path": DOC, "password": "tulip", "hint": "flower"},
        {"path": DOC, "password": "tulip", "remove_password": True},
    ),
    *each(
        "iwork_export",
        {"path": DOC, "to": "<tmp>/work/a.pdf", "format": "PDF"},
        {
            "path": PATHS,
            "to": ["", "<tmp>/a.pdf"],
            "format": ["CSV", ""],
            "options": [{}, {"image_quality": "Best"}, {"password": "tulip"}, {"password": ""}],
        },
    ),
    *each("iwork_close", {"path": DOC}, {"path": PATHS, "discard": [True, False]}),
    *[
        [call("iwork_create", path=DOC), call("iwork_close", path=DOC, **extra)]
        for extra in ({}, {"discard": True}, {"discard": False})
    ],
    [call("iwork_read", path=DOC), call("iwork_close", path=DOC)],
    [
        call("iwork_create", path=DOC),
        call("iwork_save", path=DOC, save_as="<tmp>/work/b.pages"),
        call("iwork_close", path=DOC),
        call("iwork_close", path="<tmp>/work/b.pages"),
    ],
    *each("iwork_delete", {"path": "<tmp>/work/old.pages"}, {"path": [*PATHS, DOC]}),
    *edit(
        "pages_edit",
        DOC,
        {"op": "append", "text": "x"},
        {"op": "append", "text": ""},
        {"op": "append"},
        {"op": "replace", "find": "a", "text": "b"},
        {"op": "replace", "find": "", "text": "b"},
        {"op": "replace", "text": "b"},
        {"op": "set_body", "text": "body"},
        {"op": "fill_placeholder", "tag": "name", "text": "Anna"},
        {"op": "fill_placeholder", "tag": "", "text": ""},
        {"op": "set_section", "section": 1, "text": "t"},
        {"op": "set_page", "page": 2, "text": "t"},
        {"op": "retag_placeholder", "tag": "a", "new_tag": "b"},
        {"op": "style", "paragraph": 1},
        {"op": "style", "paragraph": 1, "font": "Helvetica", "size": 12, "color": "#ff8800"},
        {"op": "style", "paragraph": 1, "color": ""},
        {"op": "style"},
        {"op": "set_cells", "start": "A1", "values": [["a"]], "page": 2},
        {"op": "add_slide"},
        {"op": ""},
        {},
    ),
    *edit("pages_edit", "<tmp>/work/d.key", {"op": "append", "text": "x"}),
    *edit("pages_edit", "<tmp>/closed.pages", {"op": "append", "text": "x"}),
    *edit("pages_edit", "<tmp>/outside.pages", {"op": "append", "text": "x"}),
    *edit("pages_edit", "relative.pages", {"op": "append", "text": "x"}),
    *edit(
        "keynote_edit",
        DECK,
        {"op": "add_slide"},
        {"op": "add_slide", "layout": "", "title": "T", "body": "B", "notes": "N"},
        {"op": "set_slide", "n": 1},
        {
            "op": "set_slide",
            "n": 1,
            "skipped": False,
            "title_showing": True,
            "body_showing": False,
        },
        {"op": "set_slide"},
        {"op": "remove_slide", "n": 2},
        {"op": "duplicate_slide", "n": 1},
        {"op": "duplicate_slide", "n": 1, "to": 2},
        {"op": "move_slide", "n": 1, "to": 2},
        {"op": "move_slide", "n": 1},
        {"op": "transition", "n": 1, "effect": "push"},
        {
            "op": "transition",
            "n": 1,
            "effect": "",
            "duration": 1,
            "delay": 0.5,
            "automatic": False,
        },
        {"op": "make_image_slides", "files": ["<tmp>/a.txt"], "set_titles": True},
        {"op": "make_image_slides", "files": []},
        {"op": "make_image_slides", "files": ["", "<tmp>/closed.png"]},
        {"op": "play", "action": "start"},
        {"op": "play", "action": "start", "n": 2},
        {"op": "play", "action": "next"},
        {"op": "play", "action": ""},
        {"op": "play"},
        {"op": "add_table", "name": "N", "rows": 1, "columns": 1, "n": 2},
    ),
    [
        call("keynote_edit", path=DECK, op="play", action="start"),
        call("keynote_edit", path=DECK, op="play", action="next"),
        call("keynote_edit", path=DECK, op="play", action="stop"),
        call("keynote_edit", path=DECK, op="play", action="previous"),
    ],
    [
        call("iwork_create", path=DECK),
        call("keynote_edit", path=DECK, op="play", action="start"),
        call("iwork_close", path=DECK),
    ],
    *edit(
        "numbers_edit",
        SHEET,
        {"op": "add_sheet", "name": "N"},
        {"op": "add_sheet", "name": ""},
        {"op": "add_sheet"},
        {"op": "delete_sheet", "sheet": "S1"},
        {"op": "delete_sheet"},
        {"op": "rename_sheet", "sheet": "S1", "name": "N"},
        {"op": "transpose"},
        {"op": "transpose", "sheet": "", "table": "T1"},
        {"op": "remove", "row": 2},
        {"op": "remove", "column": "B"},
        {"op": "remove"},
        {"op": "add_row_above", "cell": "B3"},
        {"op": "add_row_below", "cell": ""},
        {"op": "add_column_before", "cell": "B3"},
        {"op": "add_column_after", "cell": "B3"},
        {"op": "add_column_after"},
    ),
    *edit("numbers_edit", SHEET, *TABLE_OPS),
    *edit("pages_edit", DOC, {"op": "merge", "range": "B2:C3"}),
    *edit("keynote_edit", DECK, {"op": "merge", "range": "B2:C3"}),
    *each("books_search", {}, {"query": ["rules", "", "none"], "collection": ["Books", ""]}),
    *each("books_search", {}, {"limit": [1, 0, 201]}),
    *each(
        "books_contents",
        {"asset_id": "E"},
        {"asset_id": ["S", "A", "M", "x", ""]},
    ),
    *each(
        "books_read",
        {"asset_id": "E", "chapter": 0},
        {
            "asset_id": ["S", "A", "M", "x", ""],
            "chapter": [3],
            "first_page": [2],
            "last_page": [2],
            "offset": [10, 0, 500],
            "max_chars": [5, 0],
        },
    ),
    *each("books_highlights", {}, {"asset_id": ["E", "x", ""], "query": ["line", "", "none"]}),
    *each("books_highlights", {}, {"limit": [1, 500, 501]}),
    *each(
        "look_at_screen",
        {"reason": "what is there"},
        {"reason": [""], "scope": ["window", "screen", ""]},
    ),
    *each("type_text", {"text": "Dear Anna,"}, {"text": [""]}),
    *each("copy_text", {"text": "Dear Anna,"}, {"text": [""]}),
    *each(
        "show_app",
        {"app": "Music"},
        {"app": ["Books", "Calendar", "Keynote", "Notes", "Numbers", "Pages", "WhatsApp"]},
    ),
    *one("show_app", {"app": "music"}, {"app": "Chess"}, {"app": ""}, {}),
    [
        ("world", {"answers": {"whatsapp.call_available": False}}),
        call("whatsapp_call", chat="Anna", kind="video"),
    ],
    [("world", {"answers": {}}), call("iwork_save", path=DOC, save_as="<tmp>/work/old.pages")],
    [
        ("world", {"answers": {"pages.read": {"sections": ["only"], "placeholders": []}}}),
        call("iwork_read", path=DOC),
    ],
]


def books(folder: str, path: Path):
    """Writes a library of an EPUB, a store book, an audiobook, a missing file and a highlight."""
    write_epub(Path(folder, "Rules.epub"))
    path.mkdir()
    with sqlite3.connect(path / "BKLibrary-1.sqlite") as db:
        db.execute(
            "CREATE TABLE ZBKLIBRARYASSET (Z_PK INTEGER, ZASSETID TEXT, ZTITLE TEXT, "
            "ZAUTHOR TEXT, ZCONTENTTYPE INTEGER, ZPATH TEXT, ZREADINGPROGRESS REAL, "
            "ZISFINISHED INTEGER, ZSTOREID TEXT, ZDATASOURCEIDENTIFIER TEXT, ZISHIDDEN INTEGER, "
            "ZLASTOPENDATE REAL)"
        )
        db.execute(
            "CREATE TABLE ZBKCOLLECTION (Z_PK INTEGER, ZTITLE TEXT, ZCOLLECTIONID TEXT, "
            "ZDELETEDFLAG INTEGER)"
        )
        db.execute("CREATE TABLE ZBKCOLLECTIONMEMBER (ZCOLLECTION INTEGER, ZASSET INTEGER)")
        rows = [
            (1, "E", "Rules", 1, f"{folder}/Rules.epub", None, 9),
            (2, "S", "Store", 1, f"{folder}/Rules.epub", "7", 8),
            (3, "A", "Sound", 5, "", None, 7),
            (4, "M", "Missing", 3, f"{folder}/none.pdf", None, 6),
        ]
        db.executemany(
            "INSERT INTO ZBKLIBRARYASSET VALUES (?, ?, ?, 'J. P.', ?, ?, 0.5, 0, ?, '', 0, ?)",
            rows,
        )
        db.execute("INSERT INTO ZBKCOLLECTION VALUES (1, 'Books', 'c', 0)")
        db.execute("INSERT INTO ZBKCOLLECTIONMEMBER VALUES (1, 1)")
    with sqlite3.connect(path / "AEAnnotation_1_local.sqlite") as db:
        db.execute(
            "CREATE TABLE ZAEANNOTATION (ZANNOTATIONASSETID TEXT, ZANNOTATIONLOCATION TEXT, "
            "ZANNOTATIONCREATIONDATE REAL, ZANNOTATIONSELECTEDTEXT TEXT, ZANNOTATIONNOTE TEXT, "
            "ZANNOTATIONTYPE INTEGER, ZANNOTATIONDELETED INTEGER, "
            "ZPLLOCATIONRANGESTART INTEGER)"
        )
        db.executemany(
            "INSERT INTO ZAEANNOTATION VALUES (?, ?, ?, ?, ?, 2, 0, 0)",
            [("E", "epubcfi(/6/2!/4)", 1000.0, "a line", "my note"), ("S", "", 2000.0, "s", "")],
        )


def patch_whatsapp(monkeypatch, world: World):
    app = WhatsAppApp
    answers = {
        "chats": ["Anna", "Family"],
        "search": ["Anna Lee"],
        "open": "Anna",
        "draft": "half a thought",
        "messages": ["Hi"],
        "scroll_chats": ["Zoe"],
        "scroll_messages": [],
        "send_message": "bubble",
        "send_file": "a file",
        "call_available": True,
        "call": "Calling.",
    }
    for name, answer in answers.items():

        def method(self, *args, name=name, answer=answer):
            world.front = f"9\t{BUNDLES['whatsapp']}"
            world.calls.append(["whatsapp." + name, *args])
            if args[:1] == ("Nobody",):
                raise ValueError("No chat matches Nobody.")
            return world.answers.get("whatsapp." + name, answer)

        monkeypatch.setattr(app, name, method)


def patch_screen(monkeypatch, world: World):
    window = WindowInfo(app="Mail", bundle_id="m", pid=1, title="Budget", window_id=7, bounds=None)

    async def front(self):
        return window

    async def take(self, seen, scope):
        world.calls.append(["screen.take", seen.app, scope])
        return "ZmFrZQ==", 10, 20

    monkeypatch.setattr(WindowFinder, "front", front)
    monkeypatch.setattr(ScreenShot, "take", take)


class Typer:
    """The typer of the machine, recording each paste and copy."""

    def __init__(self, world: World):
        self._world = world

    async def put_front(self, text: str) -> str:
        """Records the paste."""
        self._world.calls.append(["typer.put_front", text])
        return f"Typed {len(text)} characters into Mail."

    async def copy(self, text: str):
        """Records the copy."""
        self._world.calls.append(["typer.copy", text])


def build(world: World, folder: str) -> Toolset:
    switches = dict.fromkeys(AutomationConfig.model_fields, False) | dict.fromkeys(
        ("calendar", "music", "whatsapp", "books", "iwork", "screen"), True
    )
    closed = f"{folder}/closed*"
    access = Access([Path(folder)], [Path(folder, "work")], [closed, f"{closed}/**"])
    mac = Mac(
        AutomationConfig(**switches),
        "the owner",
        parse=float,
        local=lambda ts: datetime.fromtimestamp(ts, UTC),
        queue_name="Queue",
        queue_file=Path(folder, "queue.json"),
        readable=access.read_reason,
        writable=access.write_reason,
        chrome_env={},
        typer=Typer(world),
        clipboard=object(),
    )
    return Toolset(mac.tools(), None)


def fill(value, folder: str):
    if isinstance(value, str):
        return value.replace("<tmp>", folder)
    if isinstance(value, list):
        return [fill(item, folder) for item in value]
    if isinstance(value, dict):
        return {key: fill(item, folder) for key, item in value.items()}
    return value


def ordered(value):
    """Returns `value` with the keys of each JSON object text in one order."""
    if isinstance(value, str) and value.startswith("{"):
        return json.dumps(json.loads(value), sort_keys=True)
    if isinstance(value, list):
        return [ordered(item) for item in value]
    if isinstance(value, dict):
        return {key: ordered(item) for key, item in value.items()}
    return value


def key(steps: list) -> str:
    return " > ".join(f"{tool} {json.dumps(args, sort_keys=True)}" for tool, args in steps)


async def outcome(world: World, steps: list, folder: str) -> dict:
    """Runs the calls of one case and returns what reached the Mac and what was said."""
    options = SimpleNamespace(mcp_servers={"jarvis": build(world, folder).server("jarvis")})
    world.reset()
    Path(folder, "queue.json").unlink(missing_ok=True)
    replies = []
    for tool, args in steps:
        if tool == "world":
            for name, value in args.items():
                setattr(world, name, value)
            continue
        reply, failed = await invoke(options, tool, fill(args, folder))
        replies.append(("ERROR " if failed else "") + reply)
    calls = world.calls
    queue = Path(folder, "queue.json")
    if queue.exists():
        calls = [*calls, ["queue file", queue.read_text()]]
    said = json.dumps({"calls": calls, "replies": replies}).replace(folder, "<tmp>")
    return {**json.loads(said), "front": "back" if world.front == TERMINAL else "taken"}


@pytest.fixture
def world(monkeypatch, tmp_path):
    folder = os.path.realpath(tmp_path)
    Path(folder, "work").mkdir()
    Path(folder, "a.txt").write_text("hello")
    Path(folder, "work", "old.pages").write_text("x")
    books(folder, Path(folder, "db"))
    mac = World(folder)

    async def run(self, *command: str, timeout_s: float | None = None) -> str:
        return await mac.run(command, timeout_s)

    def move(self, path: str):
        mac.calls.append(["trash", path])

    monkeypatch.setattr(OsaRunner, "run", run)
    monkeypatch.setattr(IWorkDocuments, "_move", move)
    monkeypatch.setattr(books_library, "LIBRARY_DIR", Path(folder, "db"))
    monkeypatch.setattr(book_notes, "ANNOTATION_DIR", Path(folder, "db"))
    monkeypatch.setattr("jarvis.mac.event_store.EventStore", lambda: object())
    monkeypatch.setattr(send_approval.secrets, "token_hex", lambda size: CODE)
    patch_whatsapp(monkeypatch, mac)
    patch_screen(monkeypatch, mac)
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    yield mac, folder
    monkeypatch.undo()
    time.tzset()


BY_NAME = {key(steps): steps for steps in CASES}


@pytest.mark.parametrize("case", BY_NAME)
async def test_each_argument_reaches_the_mac_and_the_reply_as_recorded(world, case):
    mac, folder = world
    found = await outcome(mac, BY_NAME[case], folder)
    check(EXPECTED, BY_NAME, case, found, ordered)


def test_the_table_holds_the_cases():
    check_rows(EXPECTED, BY_NAME)
