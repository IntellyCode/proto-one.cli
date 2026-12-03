import json

import pytest

from jarvis.mac.mail_app import MailApp
from jarvis.mac.mail_lister import MailLister
from jarvis.mac.osa_error import OsaError

ROOT_HEADERS = (
    "Subject: Robot track\n"
    "Message-ID: <m2@example.com>\n"
    "In-Reply-To: <m1@example.com>\n"
    "References: <m1@example.com>"
)


class FakeRunner:
    """Stand-in for `OsaRunner` that replays scripted answers and records every call."""

    def __init__(self, outputs: list[str | Exception]):
        self._outputs = list(outputs)
        self.calls: list[tuple[str, tuple[str, ...]]] = []

    async def jxa(self, script: str, *args: str, timeout_s: float | None = None) -> str:
        """Returns the next scripted answer, raising it when it is an exception."""
        self.calls.append((script, args))
        value = self._outputs.pop(0)
        if isinstance(value, Exception):
            raise value
        return value


class FakeLauncher:
    """Stand-in for `AppLauncher` that reports that Mail is running."""

    async def ensure(self, bundle_id: str) -> bool:
        """Returns True."""
        return True


class FakeKeeper:
    """Stand-in for `FocusKeeper` that reports no front app and restores nothing."""

    async def front(self) -> tuple[int, str] | None:
        """Returns no front app."""
        return None

    async def restore(self, before: tuple[int, str] | None, app_bundle: str) -> bool:
        """Reports that nothing was restored."""
        return False


def lister(runner: FakeRunner) -> MailLister:
    """Builds a `MailLister` over the fakes."""
    app = MailApp(runner, FakeLauncher(), timeout_s=30.0, poll_s=0.01)
    return MailLister(app, FakeKeeper())


def mail(item_id: int, subject: str, date: str, headers: str, sender: str = "Lee") -> dict:
    """Returns the item one `HEADERS` or `HEADERS_MANY` script answers for a message."""
    return {"id": item_id, "subject": subject, "from": sender, "date": date, "headers": headers}


async def test_mailboxes_returns_each_mailbox_with_its_counts():
    boxes = [
        {"account": "", "name": "All Inboxes", "unread": 3},
        {"account": "On My Mac", "name": "Outbox", "unread": 0},
    ]
    runner = FakeRunner([json.dumps(boxes)])
    assert await lister(runner).mailboxes() == boxes
    assert runner.calls[0][1] == ()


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
    runner = FakeRunner([json.dumps(page)])
    mail_lister = lister(runner)
    total, headers = await mail_lister.messages(1, 40, unread_only=True)
    assert runner.calls[0][1] == ("", "inbox", "1", "40", "true", "false")
    assert total == 14479
    assert [(h.message_id, h.read, h.flagged, h.mailbox) for h in headers] == [
        (5, False, True, "inbox")
    ]
    assert mail_lister.places == {5: ("", "inbox")}


async def test_thread_links_messages_by_their_headers_oldest_first():
    root_item = mail(7, "Robot track", "2026-12-01T10:00:00.000Z", ROOT_HEADERS, "Maya")
    root = json.dumps({**root_item, "account": "iCloud"})
    runner = FakeRunner(
        [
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
        ]
    )
    mail_lister = lister(runner)
    thread, skipped = await mail_lister.thread(7)
    assert [(h.message_id, h.mailbox) for h in thread] == [(7, "inbox"), (3, "inbox"), (9, "sent")]
    assert skipped == 0
    assert mail_lister.places == {
        7: ("iCloud", "inbox"),
        3: ("iCloud", "inbox"),
        9: ("iCloud", "sent"),
    }
    assert [args for _, args in runner.calls[1:]] == [
        ("iCloud", "inbox", "robot track"),
        ("iCloud", "sent", "robot track"),
        ("iCloud", "inbox", "[3, 7]"),
        ("iCloud", "sent", "[9]"),
    ]


async def test_thread_on_my_mac_reads_all_inboxes_and_all_sent():
    root_item = mail(7, "Robot track", "2026-12-01T10:00:00.000Z", ROOT_HEADERS)
    runner = FakeRunner([json.dumps({**root_item, "account": ""}), json.dumps([]), json.dumps([])])
    thread, skipped = await lister(runner).thread(7, "On My Mac", "Outbox")
    assert [(h.message_id, h.account, h.mailbox) for h in thread] == [(7, "", "Outbox")]
    assert [args for _, args in runner.calls[1:]] == [
        ("", "inbox", "robot track"),
        ("", "sent", "robot track"),
    ]


async def test_thread_is_the_message_alone_when_no_subject_matches():
    root = json.dumps(mail(7, "Robot track", "2026-12-01T10:00:00.000Z", ROOT_HEADERS))
    runner = FakeRunner([root, json.dumps([]), json.dumps([])])
    thread, skipped = await lister(runner).thread(7, "iCloud", "Archive")
    assert [(h.message_id, h.account, h.mailbox) for h in thread] == [(7, "iCloud", "Archive")]
    assert skipped == 0
    assert runner.calls[0][1] == ("iCloud", "Archive", "7")
    assert len(runner.calls) == 3


async def test_thread_reads_the_newest_fifty_candidates_and_counts_the_skipped_ones():
    root = json.dumps(mail(7, "Robot track", "2026-12-01T09:00:00.000Z", ROOT_HEADERS))
    inbox = [{"id": 100 + i, "date": f"2026-12-01T10:{i:02d}:00.000Z"} for i in range(30)]
    sent = [{"id": 200 + i, "date": f"2026-12-01T11:{i:02d}:00.000Z"} for i in range(30)]
    runner = FakeRunner(
        [
            root,
            json.dumps(inbox),
            json.dumps(sent),
            json.dumps({"items": [], "skipped": 2}),
            json.dumps({"items": [], "skipped": 1}),
        ]
    )
    thread, skipped = await lister(runner).thread(7)
    assert json.loads(runner.calls[3][1][2]) == list(range(129, 109, -1))
    assert json.loads(runner.calls[4][1][2]) == list(range(229, 199, -1))
    assert [h.message_id for h in thread] == [7]
    assert skipped == 3


async def test_a_missing_message_is_named():
    runner = FakeRunner([OsaError("execution error: NO_MESSAGE (-2700)")])
    with pytest.raises(ValueError, match="No message 99 in that mailbox"):
        await lister(runner).thread(99)
