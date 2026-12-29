import json
import os
import re
from datetime import datetime
from pathlib import Path

from jarvis.mac.mail.draft_tools import DraftTools
from jarvis.mac.mail.mail_drafts import SEND_DRAFT, MailDrafts
from jarvis.mac.mail.mail_messages import MailMessages
from jarvis.tools import SendApproval, Tool
from tests.mac.mail_tools_fake import A_MOMENT, call
from tests.mac.script_fake import ScriptedMac, mail_app

SEND = {"draft": 4, "subject": "Slides"}


class FakeTyper:
    """Stand-in for `TextTyper` that records each paste and the app it was meant for."""

    def __init__(self):
        self.puts: list[tuple[str, str]] = []

    async def put(self, text: str, app: str) -> str:
        """Records the paste and returns a line saying where it went."""
        self.puts.append((text, app))
        return f"Pasted {len(text)} characters into Mail."


def saved(body: str = "Here.") -> str:
    """Returns the JSON the `DRAFT` script answers with, saved as copy 12."""
    return json.dumps(
        {
            "id": 12,
            "sender": "maya@example.org",
            "subject": "Slides",
            "body": body,
            "to": ["anna@example.com"],
            "cc": [],
            "bcc": [],
            "attachments": 1,
        }
    )


def draft_tools(
    *outputs: str | BaseException, typer: FakeTyper | None = None, closed: str = ""
) -> tuple[list[Tool], ScriptedMac]:
    """Returns the draft tools over a scripted Mac that answers with `outputs`.

    `closed` is the path the read check refuses.
    """
    app, mac = mail_app(*outputs)
    tools = DraftTools(
        MailDrafts(app),
        MailMessages(app),
        typer or FakeTyper(),
        SendApproval(),
        datetime.fromtimestamp,
        lambda path: f"{path} is closed to every session" if path == closed else None,
    ).tools()
    return tools, mac


def sends(mac: ScriptedMac) -> int:
    return sum(script == SEND_DRAFT for script, _ in mac.scripts)


def code(staged: str) -> str:
    return re.search(r"Code: (\w+),", staged).group(1)


async def test_send_answers_its_preview_and_sends_on_the_code():
    tools, mac = draft_tools(saved(), saved())
    staged = await call(tools, "mail_send", SEND)
    assert (
        "Send the open draft draft:4 from maya@example.org to anna@example.com; cc none; "
        "bcc none; subject «Slides»; body «Here.»; 1 attached files" in staged
    )
    assert "Saved copy id:12;" in staged
    assert sends(mac) == 0
    answer = await call(tools, "mail_send", {**SEND, "previous": 12, "confirm": code(staged)})
    assert answer == "Sent the draft draft:4 «Slides»."
    assert sends(mac) == 1
    assert mac.scripts[1][1] == ("4", "Slides", "12")


async def test_send_refuses_a_draft_that_changed_since_its_read_back():
    tools, mac = draft_tools(saved(), saved("Changed after the read-back."))
    staged = await call(tools, "mail_send", SEND)
    answer = await call(tools, "mail_send", {**SEND, "confirm": code(staged)})
    assert answer == "The draft changed since the read-back; ask again."
    assert sends(mac) == 0


async def test_a_draft_with_an_unreadable_body_reads_back_the_window_and_the_quote():
    tools, _ = draft_tools(saved(""))
    staged = await call(tools, "mail_send", SEND)
    assert "body «" not in staged
    assert "the text is whatever the draft window shows, with Mail's quoted original" in staged


async def test_send_takes_the_open_draft_by_position_and_subject():
    tools, mac = draft_tools()
    no_draft = await call(tools, "mail_send", {"to": ["anna@example.com"], "subject": "Slides"})
    assert no_draft == "mail_send takes draft and subject, the open draft to send."
    no_subject = await call(tools, "mail_send", {"draft": 4})
    assert no_subject == "mail_send takes subject with draft, the subject of the open draft."
    assert mac.scripts == []


async def test_a_new_draft_takes_a_subject_and_files_from_the_readable_folders(tmp_path):
    base = Path(os.path.realpath(tmp_path))
    (base / "docs").mkdir()
    (base / "key").write_text("k")
    tools, mac = draft_tools(closed=str(base / "key"))
    to = ["anna@example.com"]
    assert await call(tools, "mail_draft_open", {"to": to}) == (
        "mail_draft_open takes subject for a new message."
    )
    refused = {
        str(base / "key"): f"Mail attachments come from the readable folders: {base / 'key'} is "
        "closed to every session.",
        str(base / "docs"): f"Mail attaches single files; {base / 'docs'} is a folder or missing.",
        "notes.pdf": "Give notes.pdf as an absolute path starting with /.",
    }
    for path, sentence in refused.items():
        args = {"to": to, "subject": "Notes", "attachments": [path]}
        assert await call(tools, "mail_draft_open", args) == sentence
    assert mac.scripts == []


async def test_draft_text_pastes_through_the_typer_into_the_checked_window():
    typer = FakeTyper()
    tools, mac = draft_tools("ok", "ok", typer=typer)
    answer = await call(tools, "mail_draft_text", {**SEND, "body": "Friday works."})
    assert answer == "Draft draft:4 «Slides»: Pasted 13 characters into Mail."
    assert typer.puts == [("Friday works.", "com.apple.mail")]
    assert [args for _, args in mac.scripts] == [("4", "Slides"), ("Slides",)]


async def test_drafts_lists_the_open_and_the_saved_drafts():
    listing = {
        "open": [{"draft": 7, "subject": "Test", "to": ["anna@example.com"], "body": "Hi"}],
        "saved": [
            {
                "id": 12,
                "account": "work",
                "subject": "Plans",
                "to": ["ann@example.com"],
                "date": A_MOMENT,
            }
        ],
    }
    tools, _ = draft_tools(json.dumps(listing))
    assert await call(tools, "mail_drafts", {}) == (
        "draft:7 «Test» to anna@example.com; begins «Hi»\n"
        "id:12 work/Drafts Sat 14 Nov 09:30 «Plans» to ann@example.com"
    )
