import pytest

from jarvis.mac.osa_error import OsaError
from jarvis.mac.reminders.reminder_flags import FLAG, FLAGGED, ReminderFlags
from tests.mac.script_fake import ScriptedMac, scripted


def build(reply: str = "true", error: Exception | None = None) -> tuple[ReminderFlags, ScriptedMac]:
    """Returns the flags over a Mac that answers `reply` or raises `error`."""
    app, mac = scripted("Reminders", "com.apple.reminders")

    async def answer(*args: str) -> str:
        if error is not None:
            raise error
        return reply

    mac.rule('Application("com.apple.reminders")', answer)
    return ReminderFlags(app), mac


async def test_set_gives_the_flag_and_returns_true():
    flags, mac = build()
    assert await flags.set("R-1", "Groceries", "Milk", True) is True
    assert mac.scripts == [(FLAG, ("R-1", "Groceries", "Milk", "true"))]


async def test_flagged_returns_the_eventkit_ids_in_one_call():
    flags, mac = build('["x-apple-reminder://R-1","x-apple-reminder://R-7"]')
    assert await flags.flagged() == {"R-1", "R-7"}
    assert mac.scripts == [(FLAGGED, ())]


async def test_set_clears_the_flag_and_returns_false():
    flags, mac = build("false")
    assert await flags.set("R-1", "Groceries", "Milk", False) is False
    assert mac.scripts == [(FLAG, ("R-1", "Groceries", "Milk", "false"))]


async def test_a_missing_reminder_names_the_list():
    thrown = (
        "Error: JARVIS:No reminder named Milk with the identifier R-9 is in the list Groceries."
    )
    flags, _ = build(error=OsaError(f"execution error: {thrown} (-2700)"))
    with pytest.raises(ValueError) as error:
        await flags.set("R-9", "Groceries", "Milk", True)
    assert str(error.value) == (
        "No reminder named Milk with the identifier R-9 is in the list Groceries."
    )


def test_both_refusals_of_the_flag_script_carry_the_sentence():
    assert FLAG.count("throw new Error(missing)") == 2
    assert 'const missing="JARVIS:No reminder named "' in FLAG
