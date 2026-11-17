import json

import pytest

from jarvis.mac.mail_app import MailApp
from jarvis.mac.mail_sender import (
    DELETE_MAILBOX,
    REDIRECT,
    SEND,
    SEND_DRAFT,
    TRASH,
    MailSender,
)
from jarvis.mac.osa_error import OsaError


class FakeRunner:
    """Stand-in for `OsaRunner` that replays scripted answers and records every call."""

    def __init__(self, outputs: list[str | Exception] | None = None):
        self._outputs = list(outputs or [])
        self.calls: list[tuple[str, tuple[str, ...], float | None]] = []

    async def jxa(self, script: str, *args: str, timeout_s: float | None = None) -> str:
        """Returns the next scripted answer, raising it when it is an exception."""
        self.calls.append((script, args, timeout_s))
        if not self._outputs:
            return ""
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
    """Stand-in for `FocusKeeper` that answers a set front app and records restores."""

    def __init__(self, before: tuple[int, str] | None = (1, "com.apple.Terminal")):
        self.before = before
        self.restored: list[tuple[tuple[int, str] | None, str]] = []

    async def front(self) -> tuple[int, str] | None:
        """Returns the set front app."""
        return self.before

    async def restore(self, before, app_bundle) -> bool:
        """Records the restore and reports it done."""
        self.restored.append((before, app_bundle))
        return True


def sender(
    runner: FakeRunner,
    launcher: FakeLauncher | None = None,
    keeper: FakeKeeper | None = None,
) -> MailSender:
    """Builds a `MailSender` over a `MailApp`, a keeper and the fakes."""
    return MailSender(
        MailApp(runner, launcher or FakeLauncher(), 480.0, 0.01),
        keeper or FakeKeeper(),
        480.0,
    )


async def test_send_passes_every_field_as_argv():
    runner = FakeRunner()
    line = await sender(runner).send(
        ["ann@example.com", "bo@example.com"],
        ["cc@example.com"],
        ["bcc@example.com"],
        "Plans",
        "See attached.",
        sender="me@example.com",
        attachments=["/tmp/slides.pdf"],
        signature="Work",
    )
    assert runner.calls == [
        (
            SEND,
            (
                json.dumps(["ann@example.com", "bo@example.com"]),
                json.dumps(["cc@example.com"]),
                json.dumps(["bcc@example.com"]),
                "Plans",
                "See attached.",
                "me@example.com",
                json.dumps(["/tmp/slides.pdf"]),
                "Work",
            ),
            480.0,
        )
    ]
    assert line == "sent to ann@example.com, bo@example.com"
    assert "See attached." not in SEND


def test_send_sends_the_message_without_reading_its_content_back():
    assert "content()" not in SEND
    assert "outgoing(mail,a,false).send()" in SEND


async def test_redirect_passes_the_recipients_as_json():
    runner = FakeRunner()
    line = await sender(runner).redirect(12, "work", "inbox", ["bo@example.com"])
    assert runner.calls[0][:2] == (
        REDIRECT, ("work", "inbox", "12", json.dumps(["bo@example.com"]))
    )
    assert line == "Redirected message 12 to bo@example.com."


async def test_send_draft_sends_the_open_draft():
    runner = FakeRunner()
    line = await sender(runner).send_draft(4)
    assert runner.calls[0][:2] == (SEND_DRAFT, ("4",))
    assert line == "Sent the draft draft:4."


async def test_trash_moves_the_message():
    runner = FakeRunner()
    line = await sender(runner).trash(9, "", "inbox")
    assert runner.calls == [(TRASH, ("", "inbox", "9"), 480.0)]
    assert line == "Moved message 9 to the Trash."


async def test_delete_mailbox_passes_the_account_and_name():
    runner = FakeRunner()
    line = await sender(runner).delete_mailbox("work", "Receipts")
    assert runner.calls == [(DELETE_MAILBOX, ("work", "Receipts"), 480.0)]
    assert line == "Deleted the mailbox Receipts from work."


async def test_a_missing_mailbox_is_named():
    missing = OsaError("execution error: Error: NO_MAILBOX (-1728)")
    runner = FakeRunner([missing])
    with pytest.raises(ValueError, match="No mailbox named Old in account work."):
        await sender(runner).delete_mailbox("work", "Old")
