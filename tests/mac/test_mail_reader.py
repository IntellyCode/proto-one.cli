import json
from collections.abc import Callable
from datetime import datetime

import pytest

from jarvis.mac.access_error import AccessError
from jarvis.mac.mail_app import MailApp
from jarvis.mac.mail_reader import (
    ACCOUNTS,
    ADDRESSES,
    COUNT,
    ORIGINAL,
    REPLY,
    SEARCH,
    SIGNATURES,
    UNREAD,
    WINDOWS,
    MailReader,
)
from jarvis.mac.osa_error import OsaError


class FakeRunner:
    """Stand-in for `OsaRunner` that replays scripted answers and records every call."""

    def __init__(self, outputs: list[str | Exception]):
        self._outputs = list(outputs)
        self.calls: list[tuple[str, tuple[str, ...], float | None]] = []

    async def jxa(self, script: str, *args: str, timeout_s: float | None = None) -> str:
        """Returns the next scripted answer, raising it when it is an exception."""
        self.calls.append((script, args, timeout_s))
        value = self._outputs.pop(0)
        if isinstance(value, Exception):
            raise value
        return value


class FakeLauncher:
    """Stand-in for `AppLauncher` that records each app it is asked to start."""

    def __init__(self, starts: bool = True):
        self._starts = starts
        self.ensured: list[str] = []

    async def ensure(self, bundle_id: str) -> bool:
        """Records the bundle and returns the scripted answer."""
        self.ensured.append(bundle_id)
        return self._starts


class FakeKeeper:
    """Stand-in for `FocusKeeper` that reports the front and records every restore."""

    def __init__(self, before: tuple[int, str] | None = (501, "com.apple.Terminal")):
        self._before = before
        self.fronts = 0
        self.restored: list[tuple[tuple[int, str] | None, str]] = []

    async def front(self) -> tuple[int, str] | None:
        """Records the read and returns the scripted front."""
        self.fronts += 1
        return self._before

    async def restore(self, before: tuple[int, str] | None, app_bundle: str) -> bool:
        """Records the restore and reports that it happened."""
        self.restored.append((before, app_bundle))
        return True


class FakeClock:
    """Stand-in for the monotonic clock that advances `step` on every read."""

    def __init__(self, step: float = 0.0):
        self._now = 0.0
        self._step = step

    def __call__(self) -> float:
        """Returns the current time and moves the clock on by `step`."""
        now = self._now
        self._now += self._step
        return now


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


def reader(
    runner: FakeRunner,
    launcher: FakeLauncher | None = None,
    keeper: FakeKeeper | None = None,
    guard: int = 40000,
    timeout_s: float = 480.0,
    window_s: float = 15.0,
    clock: Callable[[], float] | None = None,
):
    """Builds a `MailReader` over the fakes with the configured limits."""
    clock = FakeClock() if clock is None else clock
    app = MailApp(
        runner, launcher or FakeLauncher(), timeout_s=timeout_s, poll_s=0.01, clock=clock
    )
    return MailReader(
        app,
        keeper or FakeKeeper(),
        guard=guard,
        poll_s=0.01,
        window_s=window_s,
        search_days=90,
        search_box_s=15.0,
        clock=clock,
    )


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
    runner = FakeRunner(["2", json.dumps(listed)])
    count, headers = await reader(runner).unread(5)
    assert count == 2
    assert [header.message_id for header in headers] == [9, 7]
    assert headers[0].sender == "Maya <maya@example.com>"
    assert headers[0].flagged is True
    assert runner.calls == [
        (COUNT, ("", "inbox"), 480.0),
        (UNREAD, ("", "inbox", "5"), 480.0),
    ]


async def test_search_passes_the_query_as_argv_and_lists_newest_first():
    listed = [
        {
            "id": 3,
            "from": "Alex <alex@example.com>",
            "subject": "Plans for Friday",
            "date": "2026-11-13T08:00:00Z",
            "read": True,
            "flagged": False,
        },
        {
            "id": 4,
            "from": "Maya <maya@example.com>",
            "subject": "Plans for Monday",
            "date": "2026-11-14T09:30:00Z",
            "read": False,
            "flagged": False,
        },
    ]
    query = 'plans" or "x'
    runner = FakeRunner([json.dumps(listed)])
    found = await reader(runner).search(query, 3, "work", "INBOX")
    assert [header.message_id for header in found.headers] == [4, 3]
    assert runner.calls == [(SEARCH, ("work", "INBOX", query, "3", "false", "90"), 15.0)]
    assert query not in SEARCH


async def test_search_passes_the_days_a_call_names():
    runner = FakeRunner(["[]"])
    await reader(runner).search("invoice", 5, "work", "INBOX", days=365)
    assert runner.calls[0][1] == ("work", "INBOX", "invoice", "5", "false", "365")


def a_hit(message_id: int, date: str) -> dict:
    """Returns one `SEARCH` item."""
    return {"id": message_id, "from": "a@example.com", "subject": "s", "date": date}


async def test_an_unscoped_search_runs_one_short_script_per_inbox():
    inboxes = json.dumps([["work", "INBOX"], ["home", "Inbox"]])
    runner = FakeRunner(
        [
            inboxes,
            json.dumps([a_hit(1, "2026-11-10T08:00:00Z")]),
            json.dumps([a_hit(2, "2026-11-12T08:00:00Z")]),
        ]
    )
    found = await reader(runner).search("plan", 10)
    assert [header.message_id for header in found.headers] == [2, 1]
    assert [call[1][:2] for call in runner.calls[1:]] == [("work", "INBOX"), ("home", "Inbox")]
    assert [call[2] for call in runner.calls[1:]] == [15.0, 15.0]


async def test_an_unscoped_search_stops_once_n_messages_are_in():
    inboxes = json.dumps([["work", "INBOX"], ["home", "Inbox"]])
    runner = FakeRunner([inboxes, json.dumps([a_hit(1, "2026-11-10T08:00:00Z")])])
    found = await reader(runner).search("plan", 1)
    assert [header.message_id for header in found.headers] == [1]
    assert len(runner.calls) == 2


async def test_an_unscoped_search_names_the_inbox_that_timed_out():
    inboxes = json.dumps([["work", "INBOX"], ["home", "Inbox"]])
    runner = FakeRunner([inboxes, TimeoutError(), json.dumps([a_hit(2, "2026-11-12T08:00:00Z")])])
    found = await reader(runner).search("the", 10)
    assert found.skipped == ["work"]
    assert [header.message_id for header in found.headers] == [2]


def test_the_search_script_windows_and_caps_inside_the_query():
    assert "_greaterThan:since" in SEARCH
    assert "Math.min(r.length,want)" in SEARCH


async def test_a_search_past_its_limit_raises_timeout():
    keeper = FakeKeeper()
    runner = FakeRunner([TimeoutError()])
    with pytest.raises(TimeoutError):
        await reader(runner, keeper=keeper).search("invoice", 10, "work", "INBOX")
    assert keeper.restored == [((501, "com.apple.Terminal"), "com.apple.mail")]


async def test_header_parses_one_message():
    runner = FakeRunner(
        [json.dumps({"id": 12, "from": "Ann <ann@example.com>", "subject": "Plans",
                     "date": "2026-11-14T09:30:00Z"})]
    )
    header = await reader(runner).header("12")
    assert header.message_id == 12
    assert header.sender == "Ann <ann@example.com>"
    assert header.subject == "Plans"
    assert header.account == ""
    assert header.mailbox == "inbox"


async def test_accounts_parses_the_listing():
    listed = [
        {
            "name": "work",
            "emailAddresses": ["me@work.example"],
            "mailboxes": [{"name": "Inbox", "unreadCount": 2}],
        }
    ]
    runner = FakeRunner([json.dumps(listed)])
    accounts = await reader(runner).accounts()
    assert accounts == listed
    assert runner.calls == [(ACCOUNTS, (), 480.0)]


async def test_addresses_reads_once_and_lowercases():
    runner = FakeRunner(['[["Denis@Example.com"], ["d@work.org", "x@y.z"]]'])
    mail = reader(runner)
    expected = {"denis@example.com", "d@work.org", "x@y.z"}
    assert await mail.addresses() == expected
    assert await mail.addresses() == expected
    assert runner.calls == [(ADDRESSES, (), None)]


async def test_read_names_the_attachments_and_recipients():
    runner = FakeRunner([body("See attached.", ["a.pdf", "b.png"], ["ann@example.com"])])
    text = await reader(runner).read(7)
    assert text == (
        "See attached.\n"
        "[Attachments: a.pdf (application/pdf, 2 KB), b.png (image/png, 2 KB)]\n"
        "[To: ann@example.com]\n" + sent_line()
    )


async def test_read_names_bcc_reply_to_the_states_and_a_pending_attachment():
    pending = [{"name": "big.zip", "type": "application/zip", "size": 900, "downloaded": False}]
    runner = FakeRunner(
        [
            body(
                "Hi.",
                bcc=["me@example.com"],
                reply_to="list@example.com",
                replied=True,
                redirected=True,
                attachments=pending,
            )
        ]
    )
    lines = (await reader(runner).read(7)).splitlines()
    assert lines[1] == "[Attachments: big.zip (application/zip, 900 bytes, not downloaded)]"
    assert lines[2] == "[Bcc: me@example.com; Reply-To: list@example.com]"
    assert lines[3].endswith("; was replied to, redirected]")


async def test_read_asks_for_headers_and_source_and_adds_them_cut_at_the_guard():
    runner = FakeRunner([body("Hi.", headers="From: a\nTo: b", source="x" * 30)])
    text = await reader(runner, guard=20).read(7, "work", "Archive", headers=True, source=True)
    assert runner.calls[0][1] == ("work", "Archive", "7", "true", "true", "false")
    assert text.endswith(
        "[Headers]\nFrom: a\nTo: b\n[Source]\n" + "x" * 20
        + "\n[The source continues for 10 more characters.]"
    )


async def test_show_leaves_the_message_in_front():
    keeper = FakeKeeper()
    runner = FakeRunner([body("Hi.")])
    await reader(runner, keeper=keeper).read(7, show=True)
    assert runner.calls[0][1][-1] == "true"
    assert keeper.restored == []


async def test_original_reads_the_message_and_its_account_address():
    item = {
        "id": 7,
        "from": "Maya <maya@example.com>",
        "reply_to": "",
        "subject": "Plan",
        "date": "2026-11-14T08:30:00.000Z",
        "to": ["denis@example.com"],
        "cc": [],
        "content": "Hi.",
        "attachments": ["a.pdf"],
        "account": "iCloud",
        "addresses": ["denis@example.com", "d@example.com"],
    }
    runner = FakeRunner([json.dumps(item)])
    original = await reader(runner).original(7, "iCloud", "INBOX")
    received = datetime.fromisoformat("2026-11-14T08:30:00+00:00").astimezone()
    assert runner.calls[0][:2] == (ORIGINAL, ("iCloud", "INBOX", "7"))
    assert original.account_address == "denis@example.com"
    assert original.date == f"{received:%a %d %b %Y at %H:%M}"
    assert original.attachments == ["a.pdf"]


async def test_signatures_lists_the_names():
    runner = FakeRunner(['["Work", "Home"]'])
    assert await reader(runner).signatures() == ["Work", "Home"]
    assert runner.calls == [(SIGNATURES, (), 480.0)]


async def test_a_missing_message_is_named_at_once():
    missing = OsaError("execution error: Error: NO_MESSAGE (-1728)")
    runner = FakeRunner([missing])
    with pytest.raises(ValueError, match="No message 12 in that mailbox."):
        await reader(runner).read(12)
    assert len(runner.calls) == 1


async def test_a_1743_error_raises_access_error_naming_automation():
    denied = OsaError("execution error: Not authorized to send Apple events. (-1743)")
    runner = FakeRunner([denied])
    with pytest.raises(AccessError, match="Automation"):
        await reader(runner).read(12)


async def test_a_long_body_is_cut_at_the_guard_with_the_rest_named():
    runner = FakeRunner([body("x" * 25)])
    text = await reader(runner, guard=10).read(12)
    assert text == "x" * 10 + "\n[The message continues for 15 more characters.]\n" + sent_line()


async def test_reply_passes_the_text_as_argv():
    text = '"); do shell script "id'
    runner = FakeRunner(["Re: Plans", '["Inbox", "Re: Plans"]'])
    await reader(runner).reply(12, text)
    script, args, _ = runner.calls[0]
    assert script == REPLY
    assert args == ("", "inbox", "12", text)
    assert text not in script


async def test_reply_returns_the_subject_once_the_window_is_listed():
    keeper = FakeKeeper()
    runner = FakeRunner(["Re: Plans", '["Inbox"]', '["Inbox", "Re: Plans"]'])
    subject = await reader(runner, keeper=keeper).reply(7, "See you at five.")
    assert subject == "Re: Plans"
    assert [script for script, _, _ in runner.calls] == [REPLY, WINDOWS, WINDOWS]
    assert keeper.restored == []


async def test_a_closed_mail_is_launched_hidden_first():
    launcher = FakeLauncher(starts=False)
    runner = FakeRunner([])
    with pytest.raises(AccessError, match="still starting"):
        await reader(runner, launcher).unread(5)
    assert launcher.ensured == ["com.apple.mail"]
    assert runner.calls == []


async def test_reads_give_the_front_back():
    keeper = FakeKeeper(before=(501, "com.apple.Terminal"))
    runner = FakeRunner(["0", "[]", body("Body text")])
    mail = reader(runner, keeper=keeper)
    await mail.unread(5)
    await mail.read(7)
    assert keeper.restored == [
        ((501, "com.apple.Terminal"), "com.apple.mail"),
        ((501, "com.apple.Terminal"), "com.apple.mail"),
    ]
