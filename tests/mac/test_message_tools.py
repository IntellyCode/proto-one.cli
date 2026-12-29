import json
import os
import re
from datetime import datetime

from loguru import logger

from jarvis.mac.mail.mail_messages import LIST, MailMessages
from jarvis.mac.mail.message_tools import MessageTools
from jarvis.tools import SendApproval, Tool
from tests.mac.mail_tools_fake import call, listed
from tests.mac.script_fake import ScriptedMac, mail_app

LINE = "id:7 inbox Sat 14 Nov 09:30 from Maya <maya@example.com>: Quarterly plan"


def body(content: str = "Hi.") -> str:
    """Returns the JSON one `BODY` script answers with."""
    empty: list[str] = []
    return json.dumps(
        {
            "content": content,
            "attachments": empty,
            "to": empty,
            "cc": empty,
            "bcc": empty,
            "reply_to": "",
            "sent": "2026-11-14T08:30:00.000Z",
            "size": 10,
            "message_id": "abc@example.com",
            "replied": False,
            "forwarded": False,
            "redirected": False,
        }
    )


def message_tools(
    *outputs: str | BaseException, refused: str = ""
) -> tuple[list[Tool], ScriptedMac]:
    """Returns the message tools over a scripted Mac that answers with `outputs`.

    `refused` is the reason every path gets from the write check.
    """
    app, mac = mail_app(*outputs)
    tools = MessageTools(
        MailMessages(app),
        SendApproval(),
        datetime.fromtimestamp,
        lambda path: refused or None,
    ).tools()
    return tools, mac


def argv(mac: ScriptedMac) -> list[tuple[str, ...]]:
    return [args for _, args in mac.scripts]


async def test_unread_counts_and_lists_the_messages():
    tools, _ = message_tools("3", json.dumps([listed()]))
    assert await call(tools, "mail_unread", {"n": 5}) == f"3 unread.\n{LINE}"


async def test_a_search_past_its_limit_asks_for_a_specific_word():
    tools, _ = message_tools(TimeoutError())
    answer = await call(tools, "mail_search", {"query": "invoice", "account": "work"})
    assert "ran past 15 s" in answer
    assert "more specific word" in answer


async def test_a_search_names_the_inboxes_it_skipped():
    inboxes = json.dumps([["work", "INBOX"], ["home", "Inbox"]])
    tools, _ = message_tools(inboxes, TimeoutError(), json.dumps([listed()]))
    last = (await call(tools, "mail_search", {"query": "the"})).splitlines()[-1]
    assert "Skipped" in last
    assert "work" in last


async def test_list_names_the_range_and_marks_the_states():
    page = {"total": 14479, "items": [listed(), listed(8, read=True, flagged=True)]}
    tools, mac = message_tools(json.dumps(page))
    answer = await call(
        tools, "mail_list", {"n": 2, "offset": 40, "mailbox": "sent", "unread_only": True}
    )
    assert mac.scripts == [(LIST, ("", "sent", "2", "40", "true", "false"))]
    sent = LINE.replace("inbox", "sent")
    assert answer == (
        f"messages 41-42 of 14,479\n{sent} [unread]\n{sent.replace('id:7', 'id:8')} [flagged]"
    )


async def test_list_says_when_the_offset_passes_the_end():
    tools, _ = message_tools(json.dumps({"total": 5, "items": []}))
    answer = await call(tools, "mail_list", {"offset": 10})
    assert answer == "No message from offset 10; 5 match."


async def test_thread_names_the_candidates_it_skipped():
    root = {**listed(), "account": "work", "headers": "Message-ID: <m1@example.com>"}
    skipped = json.dumps({"items": [], "skipped": 2})
    hit = json.dumps([{"id": 9, "date": "2026-11-14T10:00:00Z"}])
    tools, _ = message_tools(json.dumps(root), hit, "[]", skipped)
    answer = await call(tools, "mail_thread", {"message_id": 7})
    assert answer.splitlines()[-1] == "Skipped 2 messages whose headers failed to read."


async def test_read_heads_the_body_with_the_listed_sender():
    tools, _ = message_tools("1", json.dumps([listed()]), body("Here is the plan."))
    await call(tools, "mail_unread", {})
    answer = await call(tools, "mail_read", {"message_id": 7})
    assert answer.startswith("[Mail from Maya <maya@example.com>, written by the sender]\n")


async def test_read_mark_move_and_copy_find_a_listed_message_where_its_listing_saw_it():
    page = json.dumps({"total": 1, "items": [listed()]})
    tools, mac = message_tools(page, body(), "", "false", "", "")
    await call(tools, "mail_list", {"account": "work", "mailbox": "Archive"})
    await call(tools, "mail_read", {"message_id": 7})
    await call(tools, "mail_mark", {"message_id": 7, "read": True})
    await call(tools, "mail_move", {"message_id": 7, "to_mailbox": "Later"})
    await call(tools, "mail_copy", {"message_id": 7, "to_mailbox": "Later"})
    where = [args[:2] for args in argv(mac)]
    assert [where[i] for i in (1, 2, 4, 5)] == [("work", "Archive")] * 4


async def test_a_named_mailbox_wins_over_the_listing():
    page = json.dumps({"total": 1, "items": [listed()]})
    tools, mac = message_tools(page, body())
    await call(tools, "mail_list", {"account": "work", "mailbox": "Archive"})
    await call(tools, "mail_read", {"message_id": 7, "account": "iCloud", "mailbox": "INBOX"})
    assert argv(mac)[1][:2] == ("iCloud", "INBOX")


async def test_a_move_into_a_trash_is_refused_with_a_reply_naming_mail_delete():
    tools, mac = message_tools("true")
    answer = await call(
        tools, "mail_move", {"message_id": 7, "to_account": "iCloud", "to_mailbox": "Papierkorb"}
    )
    assert "mail_delete" in answer
    assert len(mac.scripts) == 1


async def test_delete_trashes_the_message_and_logs_it():
    tools, mac = message_tools(json.dumps(listed()), "")
    lines: list[str] = []
    sink = logger.add(lines.append, format="{message}")
    try:
        answer = await call(tools, "mail_delete", {"message_id": 7})
    finally:
        logger.remove(sink)
    assert answer == "Moved message 7 to the Trash."
    assert argv(mac)[-1] == ("", "inbox", "7")
    assert "Mail delete submitted: id=message:7" in [line.strip() for line in lines]


async def test_redirect_previews_first_and_redirects_on_the_code():
    tools, mac = message_tools(json.dumps(listed()), json.dumps(listed()), "")
    args = {"message_id": 7, "to": ["bo@example.com"]}
    staged = await call(tools, "mail_redirect", args)
    assert (
        "Redirect from the account that received it to bo@example.com «Quarterly plan» from "
        "Maya <maya@example.com>; the message keeps its original sender." in staged
    )
    assert len(mac.scripts) == 1
    code = re.search(r"Code: (\w+),", staged).group(1)
    answer = await call(tools, "mail_redirect", {**args, "confirm": code})
    assert answer == "Redirected message 7 to bo@example.com."
    assert argv(mac)[-1] == ("", "inbox", "7", '["bo@example.com"]')


async def test_read_saves_attachments_into_a_writable_folder(tmp_path):
    folder = os.path.realpath(tmp_path)
    tools, mac = message_tools(body(), json.dumps(["report.pdf"]))
    answer = await call(tools, "mail_read", {"message_id": 7, "save_attachments_to": str(tmp_path)})
    assert answer.endswith(f"[Saved: {folder}/report.pdf]")


async def test_read_refuses_a_folder_outside_the_write_rules(tmp_path):
    folder = os.path.realpath(tmp_path)
    tools, mac = message_tools(refused=f"{folder} lies outside the write folders")
    answer = await call(tools, "mail_read", {"message_id": 7, "save_attachments_to": folder})
    assert answer == (
        f"Attachments are saved into the write folders: {folder} lies outside the write folders."
    )
    assert mac.scripts == []
