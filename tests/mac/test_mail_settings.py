import json

import pytest

from jarvis.mac.focus_keeper import RAISE
from jarvis.mac.mail.mail_settings import APPLY, DELETE, LIST, READ, SAVE, MailSettings
from tests.mac.script_fake import ScriptedMac, mail_app


def settings(*outputs: str) -> tuple[MailSettings, ScriptedMac]:
    """Returns `MailSettings` over a scripted Mac that answers its scripts with `outputs`."""
    app, mac = mail_app(*outputs)
    return MailSettings(app), mac


async def test_items_lists_rules_in_snake_case_with_their_conditions():
    listed = [
        {
            "name": "Bills",
            "markRead": True,
            "conditions": [{"ruleType": "from header", "qualifier": "does contain value"}],
        }
    ]
    mail, mac = settings(json.dumps(listed))
    rules = await mail.items("rule")
    assert rules == [
        {
            "name": "Bills",
            "mark_read": True,
            "conditions": [{"rule_type": "from header", "qualifier": "does contain value"}],
        }
    ]
    script, args = mac.scripts[0]
    assert script == LIST
    assert args[0] == "rules"
    assert "allConditionsMustBeMet" in json.loads(args[1])
    assert mac.ran(RAISE) == [("501",)]


async def test_read_asks_for_an_account_by_name_with_its_type():
    mail, mac = settings('{"accountType": "imap", "fullName": "Alex"}')
    assert await mail.read("account", "iCloud") == {
        "account_type": "imap",
        "full_name": "Alex",
    }
    script, args = mac.scripts[0]
    assert (script, args[:2]) == (READ, ("iCloud", "account"))
    assert json.loads(args[2])[0] == "accountType"


async def test_save_passes_camel_case_props_and_conditions():
    mail, mac = settings()
    line = await mail.save(
        "rule",
        "Bills",
        {"mark_read": True, "move_message": "iCloud/Bills"},
        [{"rule_type": "from header", "qualifier": "does contain value", "expression": "bank"}],
        new=True,
    )
    assert mac.scripts == [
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
    mail, mac = settings()
    with pytest.raises(ValueError, match="password: the account props are"):
        await mail.save("account", "iCloud", {"password": "x"})
    assert mac.scripts == []


async def test_delete_and_apply_rule_pass_their_arguments():
    mail, mac = settings()
    await mail.delete("signature", "Old")
    line = await mail.apply_rule("Bills", [3, 4], "iCloud", "INBOX")
    assert mac.scripts == [
        (DELETE, ("Old", "signature")),
        (APPLY, ("iCloud", "INBOX", "[3, 4]", "Bills")),
    ]
    assert line == "Ran the rule Bills on messages 3, 4."


async def test_reads_carry_the_read_only_facts():
    mail, mac = settings("{}", "{}")
    await mail.read("prefs")
    await mail.read("account", "iCloud")
    prefs = json.loads(mac.scripts[0][1][2])
    account = json.loads(mac.scripts[1][1][2])
    assert prefs[:3] == ["primaryEmail", "outbox", "backgroundActivityCount"]
    assert "accountDirectory" in account
