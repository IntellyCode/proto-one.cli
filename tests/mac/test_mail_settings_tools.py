from collections.abc import Awaitable, Callable
from typing import Any

from jarvis.mac.mail_settings_tools import MailSettingsTools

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
            return [{"name": "Work", "content": "Denis"}]
        return [dict(FORWARDING), dict(QUIET)]

    async def read(self, kind: str, name: str = "") -> dict[str, Any]:
        """Returns one property."""
        return {"full_name": "Denis"}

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


class FakeStage:
    """Stand-in for the approval gate that records each read-back and its run."""

    def __init__(self):
        self.readbacks: list[str] = []
        self.runs: list[Callable[[], Awaitable[str]]] = []

    def __call__(self, readback: str, run: Callable[[], Awaitable[str]]) -> str:
        """Records the read-back and the run and returns an action id."""
        self.readbacks.append(readback)
        self.runs.append(run)
        return "A-1"


async def call(args: dict[str, Any]) -> tuple[str, FakeSettings, FakeStage]:
    settings = FakeSettings()
    stage = FakeStage()
    tool = MailSettingsTools(settings, stage, "Denis").tools()[0]
    result = await tool.handler(args)
    return result["content"][0]["text"], settings, stage


async def test_rules_lists_each_rule_with_its_conditions_and_actions():
    answer, _, _ = await call({"op": "rules"})
    assert answer.splitlines()[0] == (
        "«Boss»: when from header does contain value «boss», forward_message me@example.com."
    )


async def test_a_quiet_rule_is_added_at_once():
    answer, settings, stage = await call(
        {"op": "rule_add", "name": "Bills", "props": {"mark_read": True},
         "conditions": QUIET["conditions"]}
    )
    assert settings.saves == [("rule", "Bills", {"mark_read": True}, QUIET["conditions"], True)]
    assert stage.readbacks == []
    assert answer == "Saved rule Bills."


async def test_a_rule_that_forwards_stages_with_its_conditions_and_address():
    _, settings, stage = await call(
        {"op": "rule_add", "name": "Boss", "props": {"forward_message": "me@example.com"},
         "conditions": FORWARDING["conditions"]}
    )
    assert stage.readbacks == [
        "Add the Mail rule «Boss»: when from header does contain value «boss», "
        "forward_message me@example.com."
    ]
    assert settings.saves == []
    await stage.runs[0]()
    assert settings.saves[0][:2] == ("rule", "Boss")


async def test_editing_a_forwarding_rule_stages_even_for_a_quiet_change():
    _, settings, stage = await call(
        {"op": "rule_edit", "name": "Boss", "props": {"mark_read": True}}
    )
    assert len(stage.readbacks) == 1
    assert stage.readbacks[0].startswith("Change the Mail rule «Boss»")
    assert settings.saves == []


async def test_applying_a_forwarding_rule_stages_and_a_quiet_one_runs():
    _, settings, stage = await call({"op": "apply_rule", "name": "Boss", "message_ids": [3]})
    assert stage.readbacks[0].endswith("on messages 3.")
    assert settings.applied == []
    _, settings, stage = await call({"op": "apply_rule", "name": "Bills", "message_ids": [3]})
    assert stage.readbacks == []
    assert settings.applied == [("Bills", [3], "", "inbox")]


async def test_rule_and_signature_deletes_stage():
    _, settings, stage = await call({"op": "rule_delete", "name": "Bills"})
    assert stage.readbacks == ["Delete the Mail rule «Bills»."]
    await stage.runs[0]()
    assert settings.deletes == [("rule", "Bills")]
    _, _, stage = await call({"op": "signature_delete", "name": "Work"})
    assert stage.readbacks == ["Delete the Mail signature «Work»."]


async def test_an_account_change_that_stops_mail_stages_and_a_name_change_runs():
    _, settings, stage = await call(
        {"op": "account", "name": "iCloud", "props": {"enabled": False}}
    )
    assert stage.readbacks == ["Change the Mail account iCloud: enabled to False."]
    assert settings.saves == []
    _, settings, stage = await call(
        {"op": "account", "name": "iCloud", "props": {"full_name": "D. Z."}}
    )
    assert stage.readbacks == []
    assert settings.saves == [("account", "iCloud", {"full_name": "D. Z."}, None, False)]


async def test_an_op_names_its_missing_arguments():
    answer, _, _ = await call({"op": "rule_add", "name": "X"})
    assert answer == "rule_add takes conditions."


async def test_a_rule_that_moves_mail_to_the_trash_stages():
    _, settings, stage = await call(
        {
            "op": "rule_add",
            "name": "Purge",
            "conditions": [],
            "props": {"should_move_message": True, "move_message": "iCloud/Deleted Messages"},
        }
    )
    assert len(stage.readbacks) == 1
    assert settings.saves == []


async def test_an_ldap_server_delete_stages():
    _, settings, stage = await call({"op": "ldap_delete", "name": "Directory"})
    assert stage.readbacks == ["Delete the Mail LDAP server «Directory»."]
    await stage.runs[0]()
    assert settings.deletes == [("ldap", "Directory")]
