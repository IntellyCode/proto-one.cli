"""Tools: what runs, when it runs, and what leaves the Mac."""

import json
import re

import pytest

from tests.rig.steps import say, silent, use


@pytest.fixture
def rig(rig):
    rig.set(automation={"terminal": True, "mail": True}, claude={"permissions": "auto"})
    return rig


async def test_a_tool_waits_for_the_commit_and_is_dropped_when_he_goes_on(rig):
    rig.set(turns={"commit_silence_s": 1.2})
    rig.mac.rule("do script", "7")
    folder = str(rig.config.paths.wiki_dir)

    def mind(query):
        command = "second" if "instead" in query.prompt else "first"
        return [use("terminal_run", folder=folder, command=command), say("Running.")]

    rig.claude.mind = mind
    async with rig.run() as j:
        j.say("run the tests")
        await j.until(lambda: j.claude.asked("run the tests"))
        await j.until(lambda: not j.room.talking)
        assert not rig.mac.ran("do script")
        j.say("instead run the build.", after=0.4)
        await j.turns_reach(2)
        await j.quiet()
        assert [args[1] for args in rig.mac.ran("do script")] == ["second"]


def draft(*_):
    async def read():
        return json.dumps(
            {
                "id": 5,
                "sender": "alex@example.com",
                "to": ["kim@example.com"],
                "cc": [],
                "bcc": [],
                "subject": "Lab",
                "body": "See you at noon.",
                "attachments": 0,
            }
        )

    return read()


async def test_a_send_needs_the_code_of_its_preview_and_goes_once(rig):
    rig.mac.rule("outgoingMessages", draft)
    rig.mac.rule(".send();return", "ok")
    answers = []

    def mind(query):
        send = {"draft": 1, "subject": "Lab"}
        if "send the draft" in query.prompt:
            answers.append((yield use("mail_send", **send)))
            yield say("Shall I send it?")
        elif "yes send it" in query.prompt:
            code = re.search(r"Code: (\w+)", answers[0])[1]
            answers.append((yield use("mail_send", **send, confirm="000000x")))
            answers.append((yield use("mail_send", **send, confirm=code)))
            answers.append((yield use("mail_send", **send, confirm=code)))
            yield say("Sent.")
        else:
            yield silent()

    rig.claude.mind = mind
    async with rig.run("text") as j:
        j.type("send the draft")
        await j.until(lambda: "Shall I send it?" in j.screen)
        assert not rig.mac.ran(".send();return")
        j.type("yes send it")
        await j.until(lambda: "Sent." in j.screen)
        preview, wrong, right, again = answers
        assert "kim@example.com" in preview and "See you at noon." in preview
        assert "unknown or already used" in wrong
        assert "Sent the draft" in right
        assert "unknown or already used" in again
        assert len(rig.mac.ran(".send();return")) == 1


@pytest.mark.parametrize("outside", ["{root}/secret.txt", "{wiki}/.env"])
async def test_a_mac_tool_refuses_a_file_the_file_tools_refuse(rig, tmp_path, outside):
    attachment = outside.format(root=tmp_path, wiki=rig.config.paths.wiki_dir)
    rig.claude.mind = lambda query: [
        use(
            "mail_draft_open",
            to=["kim@example.com"],
            subject="Lab",
            body="Hi",
            attachments=[attachment],
        ),
        say("No."),
    ]
    async with rig.run("text") as j:
        j.type("attach it")
        await j.until(lambda: "No." in j.screen)
    (reply,) = [text for _, name, _, text, _ in rig.claude.results if name == "mail_draft_open"]
    assert attachment in reply
    assert not rig.mac.ran("OutgoingMessage")
