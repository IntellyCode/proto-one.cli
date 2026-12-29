import json
from datetime import datetime

import pytest

from jarvis.mac.access_error import AccessError
from jarvis.mac.focus_keeper import RAISE
from jarvis.mac.mail.mail_messages import (
    COUNT,
    SEARCH,
    UNREAD,
    MailMessages,
)
from jarvis.mac.mail.message_args import Listing, Message, Search
from jarvis.mac.osa_error import OsaError
from tests.mac.script_fake import ScriptedMac, mail_app

ROOT_HEADERS = (
    "Subject: Robot track\n"
    "Message-ID: <m2@example.com>\n"
    "In-Reply-To: <m1@example.com>\n"
    "References: <m1@example.com>"
)


def body(
    content: str,
    attachments: list[str] | list[dict] | None = None,
    to: list[str] | None = None,
    cc: list[str] | None = None,
    **extra: object,
) -> str:
    """Returns the JSON one `BODY` script answers with."""
    return json.dumps(
        {
            "content": content,
            "attachments": [
                file
                if isinstance(file, dict)
                else {"name": file, "type": "application/pdf", "size": 2048, "downloaded": True}
                for file in attachments or []
            ],
            "to": to or [],
            "cc": cc or [],
            "bcc": [],
            "reply_to": "",
            "sent": "2026-11-14T08:30:00.000Z",
            "size": 4096,
            "message_id": "abc@example.com",
            "replied": False,
            "forwarded": False,
            "redirected": False,
            **extra,
        }
    )


def sent_line() -> str:
    """Returns the date, size and id line `body()` gives, in the machine's own zone."""
    sent = datetime.fromisoformat("2026-11-14T08:30:00+00:00").astimezone()
    return f"[Sent {sent:%a %d %b %Y %H:%M}; 4 KB; Message-ID <abc@example.com>]"


def messages(*outputs: str | BaseException, **given) -> tuple[MailMessages, ScriptedMac]:
    """Returns `MailMessages` over a scripted Mac that answers its scripts with `outputs`."""
    app, mac = mail_app(*outputs)
    return MailMessages(app, **given), mac


def search(query: str, n: int, account: str = "", **given) -> Search:
    """Returns one search as the tool would hand it over."""
    return Search(query=query, n=n, account=account, **given)


def mail(item_id: int, subject: str, date: str, headers: str, sender: str = "Lee") -> dict:
    """Returns the item one `HEADERS` or `HEADERS_MANY` script answers for a message."""
    return {"id": item_id, "subject": subject, "from": sender, "date": date, "headers": headers}


async def test_unread_parses_the_headers_newest_first():
    listed = [
        {
            "id": 7,
            "from": "Alex <alex@example.com>",
            "subject": "Old",
            "date": "2026-11-13T08:00:00Z",
            "read": False,
            "flagged": False,
        },
        {
            "id": 9,
            "from": "Maya <maya@example.com>",
            "subject": "Newer",
            "date": "2026-11-14T09:30:00Z",
            "read": False,
            "flagged": True,
        },
    ]
    mail_messages, mac = messages("2", json.dumps(listed))
    count, headers = await mail_messages.unread(5, "", "inbox")
    assert count == 2
    assert [header.message_id for header in headers] == [9, 7]
    assert headers[0].sender == "Maya <maya@example.com>"
    assert headers[0].flagged is True
    assert mac.scripts == [(COUNT, ("", "inbox")), (UNREAD, ("", "inbox", "5"))]


def a_hit(message_id: int, date: str) -> dict:
    """Returns one `SEARCH` item."""
    return {"id": message_id, "from": "a@example.com", "subject": "s", "date": date}


INBOXES = json.dumps([["work", "INBOX"], ["home", "Inbox"]])


async def test_an_unscoped_search_runs_one_short_script_per_inbox():
    mail_messages, mac = messages(
        INBOXES,
        json.dumps([a_hit(1, "2026-11-10T08:00:00Z")]),
        json.dumps([a_hit(2, "2026-11-12T08:00:00Z")]),
    )
    found = await mail_messages.search(search("plan", 10))
    assert [header.message_id for header in found.headers] == [2, 1]
    assert [args[:2] for _, args in mac.scripts[1:]] == [("work", "INBOX"), ("home", "Inbox")]
    assert mac.limits[1:] == [15.0, 15.0]


async def test_an_unscoped_search_stops_once_n_messages_are_in():
    mail_messages, mac = messages(INBOXES, json.dumps([a_hit(1, "2026-11-10T08:00:00Z")]))
    found = await mail_messages.search(search("plan", 1))
    assert [header.message_id for header in found.headers] == [1]
    assert len(mac.scripts) == 2


async def test_an_unscoped_search_names_the_inbox_that_timed_out():
    mail_messages, _ = messages(
        INBOXES, TimeoutError(), json.dumps([a_hit(2, "2026-11-12T08:00:00Z")])
    )
    found = await mail_messages.search(search("the", 10))
    assert found.skipped == ["work"]
    assert [header.message_id for header in found.headers] == [2]


async def test_a_search_past_its_limit_raises_timeout_and_gives_the_front_back():
    mail_messages, mac = messages(TimeoutError())
    with pytest.raises(TimeoutError):
        await mail_messages.search(search("invoice", 10, "work", mailbox="INBOX"))
    assert mac.ran(RAISE) == [("501",)]


async def test_the_query_reaches_the_search_script_as_argv():
    query = 'plans" or "x'
    mail_messages, mac = messages("[]")
    await mail_messages.search(search(query, 3, "work", mailbox="INBOX"))
    assert mac.scripts == [(SEARCH, ("work", "INBOX", query, "3", "false", "90"))]
    assert query not in SEARCH


def test_the_search_script_windows_and_caps_inside_the_query():
    assert "_greaterThan:since" in SEARCH
    assert "Math.min(r.length,want)" in SEARCH


async def test_read_names_the_attachments_and_recipients():
    mail_messages, _ = messages(body("See attached.", ["a.pdf", "b.png"], ["ann@example.com"]))
    assert await mail_messages.read(7, "", "inbox") == (
        "See attached.\n"
        "[Attachments: a.pdf (application/pdf, 2 KB), b.png (image/png, 2 KB)]\n"
        "[To: ann@example.com]\n" + sent_line()
    )


async def test_read_names_bcc_reply_to_the_states_and_a_pending_attachment():
    pending = [{"name": "big.zip", "type": "application/zip", "size": 900, "downloaded": False}]
    mail_messages, _ = messages(
        body(
            "Hi.",
            bcc=["me@example.com"],
            reply_to="list@example.com",
            replied=True,
            redirected=True,
            attachments=pending,
        )
    )
    lines = (await mail_messages.read(7, "", "inbox")).splitlines()
    assert lines[1] == "[Attachments: big.zip (application/zip, 900 bytes, not downloaded)]"
    assert lines[2] == "[Bcc: me@example.com; Reply-To: list@example.com]"
    assert lines[3].endswith("; was replied to, redirected]")


async def test_read_asks_for_headers_and_source_and_adds_them_cut_at_the_guard():
    mail_messages, mac = messages(body("Hi.", headers="From: a\nTo: b", source="x" * 30), guard=20)
    text = await mail_messages.read(7, "work", "Archive", headers=True, source=True)
    assert mac.scripts[0][1] == ("work", "Archive", "7", "true", "true", "false")
    assert text.endswith(
        "[Headers]\nFrom: a\nTo: b\n[Source]\n"
        + "x" * 20
        + "\n[The source continues for 10 more characters.]"
    )


async def test_a_long_body_is_cut_at_the_guard_with_the_rest_named():
    mail_messages, _ = messages(body("x" * 25), guard=10)
    text = await mail_messages.read(12, "", "inbox")
    assert text == "x" * 10 + "\n[The message continues for 15 more characters.]\n" + sent_line()


async def test_show_leaves_the_message_in_front():
    mail_messages, mac = messages(body("Hi."))
    await mail_messages.read(7, "", "inbox", show=True)
    assert mac.scripts[0][1][-1] == "true"
    assert mac.ran(RAISE) == []


async def test_reads_give_the_front_back():
    mail_messages, mac = messages("0", "[]", body("Body text"))
    await mail_messages.unread(5, "", "inbox")
    await mail_messages.read(7, "", "inbox")
    assert mac.ran(RAISE) == [("501",), ("501",)]


async def test_header_parses_one_message():
    listed = {
        "id": 12,
        "from": "Ann <ann@example.com>",
        "subject": "Plans",
        "date": "2026-11-14T09:30:00Z",
    }
    mail_messages, _ = messages(json.dumps(listed))
    header = await mail_messages.header(12, "", "inbox")
    assert (header.message_id, header.sender, header.subject) == (
        12,
        "Ann <ann@example.com>",
        "Plans",
    )
    assert (header.account, header.mailbox) == ("", "inbox")


async def test_a_refused_script_is_asked_once():
    missing = OsaError("execution error: Error: JARVIS:No message 12 in that mailbox. (-2700)")
    mail_messages, mac = messages(missing)
    with pytest.raises(ValueError, match="No message 12 in that mailbox."):
        await mail_messages.read(12, "", "inbox")
    assert len(mac.scripts) == 1


async def test_a_1743_error_raises_access_error_naming_automation():
    denied = OsaError("execution error: Not authorized to send Apple events. (-1743)")
    mail_messages, _ = messages(denied)
    with pytest.raises(AccessError, match="Automation"):
        await mail_messages.read(12, "", "inbox")


async def test_save_attachments_keeps_names_and_numbers_a_taken_one(tmp_path):
    (tmp_path / "report.pdf").write_text("old")
    mail_messages, mac = messages(json.dumps(["report.pdf", "../notes.txt", "report.pdf"]))
    paths = await mail_messages.save_attachments(12, "work", "inbox", str(tmp_path))
    expected = [
        str(tmp_path / "report 2.pdf"),
        str(tmp_path / "notes.txt"),
        str(tmp_path / "report 3.pdf"),
    ]
    assert paths == expected
    assert mac.scripts[1][1] == ("work", "inbox", "12", json.dumps(expected))
    assert (tmp_path / "report.pdf").read_text() == "old"


async def test_messages_passes_the_page_and_the_filters_and_returns_the_total():
    page = {
        "total": 14479,
        "items": [
            {
                "id": 5,
                "date": "2026-12-03T14:49:36.000Z",
                "from": "Sam <sam@example.com>",
                "subject": "Hello",
                "read": False,
                "flagged": True,
            }
        ],
    }
    mail_messages, mac = messages(json.dumps(page))
    total, headers = await mail_messages.messages(Listing(n=1, offset=40, unread_only=True))
    assert mac.scripts[0][1] == ("", "inbox", "1", "40", "true", "false")
    assert total == 14479
    assert [(h.message_id, h.read, h.flagged, h.mailbox) for h in headers] == [
        (5, False, True, "inbox")
    ]
    assert mail_messages.find(5, Message(message_id=5)) == ("", "inbox")


async def test_thread_links_messages_by_their_headers_oldest_first():
    root_item = mail(7, "Robot track", "2026-12-01T10:00:00.000Z", ROOT_HEADERS, "Maya")
    root = json.dumps({**root_item, "account": "iCloud"})
    mail_messages, mac = messages(
        root,
        json.dumps(
            [
                {"id": 3, "date": "2026-12-01T11:00:00.000Z"},
                {"id": 7, "date": "2026-12-01T10:00:00.000Z"},
            ]
        ),
        json.dumps([{"id": 9, "date": "2026-12-01T12:00:00.000Z"}]),
        json.dumps(
            {
                "items": [
                    mail(
                        3,
                        "Re: Robot track",
                        "2026-12-01T11:00:00.000Z",
                        "Message-ID: <m3@example.com>\n"
                        "In-Reply-To: <m2@example.com>\n"
                        "References: <m1@example.com> <m2@example.com>",
                    ),
                    mail(7, "Robot track", "2026-12-01T10:00:00.000Z", ROOT_HEADERS),
                ],
                "skipped": 0,
            }
        ),
        json.dumps(
            {
                "items": [
                    mail(
                        9,
                        "Re: Re: Robot track",
                        "2026-12-01T12:00:00.000Z",
                        "Message-ID: <m4@example.com>\n"
                        "In-Reply-To: <m3@example.com>\n"
                        "References: <m1@example.com>\n"
                        " <m3@example.com>",
                        "Kim",
                    )
                ],
                "skipped": 0,
            }
        ),
    )
    thread, skipped = await mail_messages.thread(7, "", "inbox")
    assert [(h.message_id, h.mailbox) for h in thread] == [(7, "inbox"), (3, "inbox"), (9, "sent")]
    assert skipped == 0
    places = [mail_messages.find(i, Message(message_id=i)) for i in (7, 3, 9)]
    assert places == [("iCloud", "inbox"), ("iCloud", "inbox"), ("iCloud", "sent")]
    assert [args for _, args in mac.scripts[1:]] == [
        ("iCloud", "inbox", "robot track"),
        ("iCloud", "sent", "robot track"),
        ("iCloud", "inbox", "[3, 7]"),
        ("iCloud", "sent", "[9]"),
    ]


async def test_thread_on_my_mac_reads_all_inboxes_and_all_sent():
    root_item = mail(7, "Robot track", "2026-12-01T10:00:00.000Z", ROOT_HEADERS)
    mail_messages, mac = messages(
        json.dumps({**root_item, "account": ""}), json.dumps([]), json.dumps([])
    )
    thread, skipped = await mail_messages.thread(7, "On My Mac", "Outbox")
    assert [(h.message_id, h.account, h.mailbox) for h in thread] == [(7, "", "Outbox")]
    assert [args for _, args in mac.scripts[1:]] == [
        ("", "inbox", "robot track"),
        ("", "sent", "robot track"),
    ]


async def test_thread_is_the_message_alone_when_no_subject_matches():
    root = json.dumps(mail(7, "Robot track", "2026-12-01T10:00:00.000Z", ROOT_HEADERS))
    mail_messages, mac = messages(root, json.dumps([]), json.dumps([]))
    thread, skipped = await mail_messages.thread(7, "iCloud", "Archive")
    assert [(h.message_id, h.account, h.mailbox) for h in thread] == [(7, "iCloud", "Archive")]
    assert skipped == 0
    assert mac.scripts[0][1] == ("iCloud", "Archive", "7")
    assert len(mac.scripts) == 3


async def test_thread_reads_the_newest_fifty_candidates_and_counts_the_skipped_ones():
    root = json.dumps(mail(7, "Robot track", "2026-12-01T09:00:00.000Z", ROOT_HEADERS))
    inbox = [{"id": 100 + i, "date": f"2026-12-01T10:{i:02d}:00.000Z"} for i in range(30)]
    sent = [{"id": 200 + i, "date": f"2026-12-01T11:{i:02d}:00.000Z"} for i in range(30)]
    mail_messages, mac = messages(
        root,
        json.dumps(inbox),
        json.dumps(sent),
        json.dumps({"items": [], "skipped": 2}),
        json.dumps({"items": [], "skipped": 1}),
    )
    thread, skipped = await mail_messages.thread(7, "", "inbox")
    assert json.loads(mac.scripts[3][1][2]) == list(range(129, 109, -1))
    assert json.loads(mac.scripts[4][1][2]) == list(range(229, 199, -1))
    assert [h.message_id for h in thread] == [7]
    assert skipped == 3
