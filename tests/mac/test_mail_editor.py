import json

import pytest

from jarvis.mac.mail_app import MailApp
from jarvis.mac.mail_editor import (
    ADD_MAILBOX,
    CHECK,
    COMPOSE,
    COPY,
    IS_TRASH,
    MARK,
    MOVE,
    TRASH_NAMES,
    MailEditor,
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


def editor(
    runner: FakeRunner,
    launcher: FakeLauncher | None = None,
    keeper: FakeKeeper | None = None,
) -> MailEditor:
    """Builds a `MailEditor` over a `MailApp`, a keeper and the fakes."""
    return MailEditor(
        MailApp(runner, launcher or FakeLauncher(), 480.0, 0.01), keeper or FakeKeeper()
    )


async def test_mark_sets_every_state_given():
    runner = FakeRunner()
    line = await editor(runner).mark(
        12, "work", "inbox", read=True, flagged=True, flag_color="green", junk=False
    )
    assert runner.calls == [
        (MARK, ("work", "inbox", "12", "true", "true", "3", "false"), None)
    ]
    assert line == "Message 12: read, flagged, the green flag, cleared of junk."


async def test_move_passes_the_destination():
    runner = FakeRunner()
    line = await editor(runner).move(12, "work", "inbox", "work", "Archive")
    assert runner.calls == [(MOVE, ("work", "inbox", "12", "work", "Archive"), None)]
    assert line == "Moved message 12 to work/Archive."


async def test_is_trash_runs_the_identity_script():
    runner = FakeRunner(["true"])
    assert await editor(runner).is_trash("Gmail", "Papierkorb") is True
    assert runner.calls == [
        (
            IS_TRASH,
            (
                "Gmail",
                "Papierkorb",
                "",
                "Gmail",
                "Papierkorb",
                json.dumps(sorted(TRASH_NAMES)),
            ),
            None,
        )
    ]


async def test_is_trash_raises_for_a_missing_destination():
    missing = OsaError("execution error: Error: NO_TO_MAILBOX (-1728)")
    runner = FakeRunner([missing])
    with pytest.raises(ValueError, match="Papierkorb"):
        await editor(runner).is_trash("Gmail", "Papierkorb")


async def test_copy_runs_the_copy_script_with_the_destination():
    runner = FakeRunner()
    line = await editor(runner).copy(7, "", "inbox", "Work", "Projects")
    assert runner.calls == [(COPY, ("", "inbox", "7", "Work", "Projects"), None)]
    assert line == "Copied message 7 to Work/Projects."


async def test_compose_opens_a_visible_draft_and_leaves_the_front():
    runner = FakeRunner()
    keeper = FakeKeeper()
    line = await editor(runner, keeper=keeper).compose(
        ["ann@example.com"],
        ["cc@example.com"],
        [],
        "Plans",
        "See attached.",
        sender="me@example.com",
        attachments=["/tmp/slides.pdf"],
        signature="Work",
    )
    assert runner.calls == [
        (
            COMPOSE,
            (
                json.dumps(["ann@example.com"]),
                json.dumps(["cc@example.com"]),
                json.dumps([]),
                "Plans",
                "See attached.",
                "me@example.com",
                json.dumps(["/tmp/slides.pdf"]),
                "Work",
            ),
            None,
        )
    ]
    assert keeper.restored == []
    assert "open in Mail" in line


async def test_check_asks_for_new_mail():
    runner = FakeRunner()
    line = await editor(runner).check()
    assert runner.calls == [(CHECK, (), None)]
    assert line == "Mail is checking for new mail."


async def test_add_mailbox_passes_the_account_and_name():
    runner = FakeRunner()
    line = await editor(runner).add_mailbox("work", "Receipts")
    assert runner.calls == [(ADD_MAILBOX, ("work", "Receipts"), None)]
    assert line == "Added the mailbox Receipts to work."
