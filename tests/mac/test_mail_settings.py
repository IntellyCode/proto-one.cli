import json

import pytest

from jarvis.mac.mail_app import MailApp
from jarvis.mac.mail_settings import APPLY, DELETE, LIST, READ, SAVE, MailSettings
from jarvis.mac.osa_error import OsaError


class FakeRunner:
    """Stand-in for `OsaRunner` that replays scripted answers and records every call."""

    def __init__(self, outputs: list[str | Exception] | None = None):
        self._outputs = list(outputs or [])
        self.calls: list[tuple[str, tuple[str, ...]]] = []

    async def jxa(self, script: str, *args: str, timeout_s: float | None = None) -> str:
        """Returns the next scripted answer, raising it when it is an exception."""
        self.calls.append((script, args))
        value = self._outputs.pop(0) if self._outputs else "ok"
        if isinstance(value, Exception):
            raise value
        return value


class FakeLauncher:
    """Stand-in for `AppLauncher` that reports Mail started."""

    async def ensure(self, bundle_id: str) -> bool:
        """Reports the app started."""
        return True


class FakeKeeper:
    """Stand-in for `FocusKeeper` that records each restore."""

    def __init__(self):
        self.restored = 0

    async def front(self) -> tuple[int, str] | None:
        """Returns a front app."""
        return (1, "com.apple.Terminal")

    async def restore(self, before, app_bundle) -> bool:
        """Records the restore."""
        self.restored += 1
        return True


def settings(runner: FakeRunner, keeper: FakeKeeper | None = None) -> MailSettings:
    """Builds `MailSettings` over a `MailApp` and the fakes."""
    return MailSettings(MailApp(runner, FakeLauncher(), 480.0, 0.01), keeper or FakeKeeper())


async def test_items_lists_rules_in_snake_case_with_their_conditions():
    listed = [
        {
            "name": "Bills",
            "markRead": True,
            "conditions": [{"ruleType": "from header", "qualifier": "does contain value"}],
        }
    ]
    runner = FakeRunner([json.dumps(listed)])
    keeper = FakeKeeper()
    rules = await settings(runner, keeper).items("rule")
    assert rules == [
        {
            "name": "Bills",
            "mark_read": True,
            "conditions": [{"rule_type": "from header", "qualifier": "does contain value"}],
        }
    ]
    script, args = runner.calls[0]
    assert script == LIST
    assert args[0] == "rules"
    assert "allConditionsMustBeMet" in json.loads(args[1])
    assert keeper.restored == 1


async def test_read_asks_for_an_account_by_name_with_its_type():
    runner = FakeRunner(['{"accountType": "imap", "fullName": "Denis"}'])
    assert await settings(runner).read("account", "iCloud") == {
        "account_type": "imap",
        "full_name": "Denis",
    }
    script, args = runner.calls[0]
    assert (script, args[:2]) == (READ, ("iCloud", "account"))
    assert json.loads(args[2])[0] == "accountType"


async def test_save_passes_camel_case_props_and_conditions():
    runner = FakeRunner()
    line = await settings(runner).save(
        "rule",
        "Bills",
        {"mark_read": True, "move_message": "iCloud/Bills"},
        [{"rule_type": "from header", "qualifier": "does contain value", "expression": "bank"}],
        new=True,
    )
    assert runner.calls == [
        (
            SAVE,
            (
                "Bills",
                "rule",
                json.dumps({"markRead": True, "moveMessage": "iCloud/Bills"}),
                "new",
                json.dumps(
                    [
                        {
                            "ruleType": "from header",
                            "qualifier": "does contain value",
                            "expression": "bank",
                        }
                    ]
                ),
            ),
        )
    ]
    assert line == "Added the rule Bills: mark_read, move_message, conditions."


async def test_save_refuses_a_property_outside_the_kind():
    runner = FakeRunner()
    with pytest.raises(ValueError, match="password: the account props are"):
        await settings(runner).save("account", "iCloud", {"password": "x"})
    assert runner.calls == []


async def test_delete_and_apply_rule_pass_their_arguments():
    runner = FakeRunner()
    mail = settings(runner)
    await mail.delete("signature", "Old")
    line = await mail.apply_rule("Bills", [3, 4], "iCloud", "INBOX")
    assert runner.calls == [
        (DELETE, ("Old", "signature")),
        (APPLY, ("iCloud", "INBOX", "[3, 4]", "Bills")),
    ]
    assert line == "Ran the rule Bills on messages 3, 4."


async def test_a_missing_rule_names_the_listing_op():
    runner = FakeRunner([OsaError("execution error: Error: NO_RULE (-2700)")])
    with pytest.raises(ValueError, match="mail_settings op rules lists them"):
        await settings(runner).delete("rule", "Gone")


async def test_reads_carry_the_read_only_facts():
    runner = FakeRunner(["{}", "{}"])
    mail = settings(runner)
    await mail.read("prefs")
    await mail.read("account", "iCloud")
    prefs = json.loads(runner.calls[0][1][2])
    account = json.loads(runner.calls[1][1][2])
    assert prefs[:3] == ["primaryEmail", "outbox", "backgroundActivityCount"]
    assert "accountDirectory" in account
