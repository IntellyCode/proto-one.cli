from typing import Any

from jarvis.mac.mail_settings_tools import MailSettingsTools
from tests.fakes.served import served

FORWARDING = {
    "name": "Boss",
    "enabled": True,
    "forward_message": "me@example.com",
    "conditions": [
        {"rule_type": "from header", "qualifier": "does contain value", "expression": "boss"}
    ],
}
QUIET = {
    "name": "Bills",
    "enabled": True,
    "mark_read": True,
    "conditions": [
        {"rule_type": "subject header", "qualifier": "does contain value", "expression": "bill"}
    ],
}


class FakeSettings:
    """Stand-in for `MailSettings` that replays two rules and records every change."""

    def __init__(self):
        self.saves: list[tuple[Any, ...]] = []
        self.deletes: list[tuple[str, str]] = []
        self.applied: list[tuple[str, list[int], str, str]] = []

    async def items(self, kind: str) -> list[dict[str, Any]]:
        """Returns the two rules, or one signature."""
        if kind == "signature":
            return [{"name": "Work", "content": "Alex"}]
        return [dict(FORWARDING), dict(QUIET)]

    async def read(self, kind: str, name: str = "") -> dict[str, Any]:
        """Returns one property."""
        return {"full_name": "Alex"}

    async def save(self, kind, name, props, conditions=None, new=False) -> str:
        """Records the save and returns a line."""
        self.saves.append((kind, name, props, conditions, new))
        return f"Saved {kind} {name}."

    async def delete(self, kind: str, name: str) -> str:
        """Records the delete and returns a line."""
        self.deletes.append((kind, name))
        return f"Deleted {kind} {name}."

    async def apply_rule(self, name, message_ids, account, mailbox) -> str:
        """Records the run and returns a line."""
        self.applied.append((name, message_ids, account, mailbox))
        return f"Ran {name}."


async def call(args: dict[str, Any]) -> tuple[str, FakeSettings]:
    settings = FakeSettings()
    tool = served(MailSettingsTools(settings).tools())[0]
    result = await tool.handler(args)
    return result["content"][0]["text"], settings


async def test_rules_lists_each_rule_with_its_conditions_and_actions():
    answer, _ = await call({"op": "rules"})
    assert answer.splitlines()[0] == (
        "«Boss»: when from header does contain value «boss», forward_message me@example.com."
    )


async def test_a_quiet_rule_is_added_at_once():
    answer, settings = await call(
        {
            "op": "rule_add",
            "name": "Bills",
            "props": {"mark_read": True},
            "conditions": QUIET["conditions"],
        }
    )
    assert settings.saves == [("rule", "Bills", {"mark_read": True}, QUIET["conditions"], True)]
    assert answer == "Saved rule Bills."


async def test_a_rule_that_forwards_is_added_at_once():
    answer, settings = await call(
        {
            "op": "rule_add",
            "name": "Boss",
            "props": {"forward_message": "me@example.com"},
            "conditions": FORWARDING["conditions"],
        }
    )
    assert settings.saves[0][:2] == ("rule", "Boss")
    assert answer == "Saved rule Boss."


async def test_editing_and_applying_a_forwarding_rule_run_at_once():
    _, settings = await call({"op": "rule_edit", "name": "Boss", "props": {"mark_read": True}})
    assert settings.saves[0][:2] == ("rule", "Boss")
    _, settings = await call({"op": "apply_rule", "name": "Boss", "message_ids": [3]})
    assert settings.applied == [("Boss", [3], "", "inbox")]


async def test_rule_signature_and_ldap_deletes_run_at_once():
    _, settings = await call({"op": "rule_delete", "name": "Bills"})
    assert settings.deletes == [("rule", "Bills")]
    _, settings = await call({"op": "signature_delete", "name": "Work"})
    assert settings.deletes == [("signature", "Work")]
    _, settings = await call({"op": "ldap_delete", "name": "Directory"})
    assert settings.deletes == [("ldap", "Directory")]


async def test_an_account_change_runs_at_once():
    _, settings = await call({"op": "account", "name": "iCloud", "props": {"enabled": False}})
    assert settings.saves == [("account", "iCloud", {"enabled": False}, None, False)]


async def test_an_op_names_its_missing_arguments():
    answer, _ = await call({"op": "rule_add", "name": "X"})
    assert answer == "rule_add takes conditions."
