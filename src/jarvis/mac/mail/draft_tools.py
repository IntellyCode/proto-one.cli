"""The Mail draft tools: open, write, save, discard, list, delete and send a draft."""

import os
from collections.abc import Callable
from datetime import datetime
from typing import Any

from jarvis.mac.caret_typer import CaretTyper
from jarvis.mac.checked_path import given_path
from jarvis.mac.mail.draft_args import Discard, NewDraft, OpenDraft, SavedDraft, Send, Text
from jarvis.mac.mail.mail_drafts import MailDrafts, opened_line
from jarvis.mac.mail.mail_log import logged
from jarvis.mac.mail.mail_messages import MailMessages
from jarvis.mac.mail.names import names
from jarvis.tools import Act, SendApproval, Tool
from jarvis.tools.reply import EMPTY_SCHEMA


class DraftTools:
    """The Mail draft tools.

    Body text reaches every draft one way: `mail_draft_text` pastes it at the caret through
    `CaretTyper`. `mail_send` previews the open draft with its own sender, recipients, subject,
    body and attachment count, and sends it on the preview's code.
    """

    def __init__(
        self,
        drafts: MailDrafts,
        messages: MailMessages,
        typer: CaretTyper,
        approval: SendApproval,
        local: Callable[[float], datetime],
        readable: Callable[[str], str | None],
    ):
        self._drafts = drafts
        self._messages = messages
        self._typer = typer
        self._approval = approval
        self._local = local
        self._readable = readable

    def tools(self) -> list[Tool]:
        """Returns a fresh list of the draft tools."""
        return [
            Tool(
                "mail_send",
                "Sends an open draft in the owner's name.\n"
                "\n"
                "- To send a new email, open a draft with `mail_draft_open`, add the text with "
                "`mail_draft_text`, then send that draft.\n"
                "- `draft` is the draft's number after `draft:` and `subject` its subject, both as "
                "`mail_drafts` wrote them.\n"
                "- The first call, without `confirm`, returns the preview and a one-time code; the "
                "preview names the sender account, every recipient, the subject, the whole body "
                "and the "
                "attachment count.\n"
                "- The preview names the saved copy as `saved copy id:<message id>`.\n"
                "- A second call with the same arguments, `previous` set to that saved copy id and "
                "`confirm` set to the code sends the draft as it stands.\n"
                "- After a declined send, `mail_draft_discard` takes that saved copy id as "
                "`message_id`.",
                Send,
                Act.SEND,
                self._send,
            ),
            Tool(
                "mail_draft_open",
                "Opens a new message, or Mail's reply or forward of a message, in a Mail window in "
                "front "
                "and returns a line naming its `draft:` number.\n"
                "\n"
                "- A new message takes `to`, `cc`, `bcc`, `subject` (required), `from`, "
                "`signature` and "
                "`attachments`, absolute paths of files inside the readable folders; "
                "`mail_draft_text` "
                "writes its body.\n"
                "- `reply_to`, a message's id with its `account` and `mailbox`, opens Mail's reply "
                "with the "
                "original quoted; `reply_all` answers every recipient.\n"
                "- `forward_of`, a message's id, opens Mail's forward to the `to` recipients.",
                NewDraft,
                Act.CHANGE,
                self._open,
            ),
            Tool(
                "mail_draft_text",
                "Pastes text at the caret of an open draft's body in the Mail window in front and "
                "returns a "
                "line naming the draft.\n"
                "\n"
                "- `draft` and `subject` name the draft as `mail_drafts` wrote them.\n"
                "- The text lands at the caret: above Mail's quote in a reply or forward, in the "
                "empty body "
                "of a new message.\n"
                "- The draft stays open and unsaved until `mail_draft_save`.",
                Text,
                Act.CHANGE,
                self._text,
            ),
            Tool(
                "mail_draft_save",
                "Saves an open draft in Drafts, closes its window and returns a line naming the "
                "saved "
                "copy's id.\n"
                "\n"
                "- `draft` and `subject` name the draft as `mail_drafts` wrote them.\n"
                "- `mail_drafts` lists the saved copy under its `id:`.",
                OpenDraft,
                Act.CHANGE,
                self._save,
            ),
            Tool(
                "mail_draft_discard",
                "Closes an open draft without saving it and returns a line naming it.\n"
                "\n"
                "- `draft` and `subject` name the draft as `mail_drafts` wrote them.\n"
                "- `message_id`, the `id:` of a saved copy of that draft, is deleted with it; "
                "after a declined "
                "`mail_send`, it is the saved copy id its preview named.",
                Discard,
                Act.JUDGED,
                self._discard,
            ),
            Tool(
                "mail_drafts",
                "Lists the open drafts and the drafts saved in Drafts, one line each.\n"
                "\n"
                "- An open draft reads `draft:<number>`, its subject, its recipients and the start "
                "of its "
                "body.\n"
                "- A saved draft reads `id:<message id>`, its account, its date, its subject and "
                "its "
                "recipients.",
                EMPTY_SCHEMA,
                Act.LOOK,
                self._list,
                reads=True,
            ),
            Tool(
                "mail_draft_delete",
                "Deletes one saved draft from Drafts by its message id and returns a line naming "
                "it.\n"
                "\n"
                "- `message_id` is the number after `id:` that `mail_drafts` wrote.",
                SavedDraft,
                Act.JUDGED,
                self._delete,
            ),
        ]

    async def _send(self, args: Send) -> str | dict[str, Any]:
        if args.draft is None:
            return "mail_send takes draft and subject, the open draft to send."
        if "subject" not in args.model_fields_set:
            return "mail_send takes subject with draft, the subject of the open draft."
        info = await self._drafts.draft(args.draft, args.subject, args.previous)
        body = info["body"].strip()
        body = (
            f"body «{body}»"
            if body
            else "the text is whatever the draft window shows, with Mail's quoted original"
        )
        readback = (
            f"Send the open draft draft:{args.draft} from "
            f"{info['sender'] or 'the default account'} "
            f"to {names(info['to'])}; cc {names(info['cc'])}; "
            f"bcc {names(info['bcc'])}; subject «{info['subject']}»; {body}; "
            f"{info['attachments']} attached files."
        )

        async def run() -> str:
            return await logged(
                "draft send",
                f"draft:{args.draft}",
                lambda: self._drafts.send_draft(args.draft, args.subject),
            )

        reply = await self._approval.send(
            "mail_send",
            args.model_dump(exclude={"previous"}),
            readback,
            run,
            changed="The draft changed since the read-back; ask again.",
        )
        if "confirm" in args.model_fields_set:
            return reply
        copy = f"\nSaved copy id:{info['id']}; pass it as `previous` on the confirm call."
        first = reply["content"][0]
        return {**reply, "content": [{**first, "text": first["text"] + copy}]}

    async def _open(self, args: NewDraft) -> str:
        if args.reply_to is not None:
            place = self._messages.find(args.reply_to, args)
            return await self._drafts.open_reply(args.reply_to, *place, args.reply_all)
        if args.forward_of is not None:
            place = self._messages.find(args.forward_of, args)
            return await self._drafts.open_forward(args.forward_of, *place, args.to)
        if not args.subject:
            return "mail_draft_open takes subject for a new message."
        attachments = [self._attachment(path) for path in args.attachments]
        draft = await self._drafts.open_draft(args, attachments)
        return opened_line(draft, args.subject)

    def _attachment(self, path: str) -> str:
        real = given_path(path, self._readable, "Mail attachments come from the readable folders")
        if not os.path.isfile(real):
            raise ValueError(f"Mail attaches single files; {path} is a folder or missing.")
        return real

    async def _text(self, args: Text) -> str:
        await self._drafts.check_draft(args.draft, args.subject)
        await self._drafts.focus_body(args.subject)
        result = await self._typer.put(args.body, "com.apple.mail")
        return f"Draft draft:{args.draft} «{args.subject}»: {result}"

    async def _save(self, args: OpenDraft) -> str:
        return await logged(
            "draft save",
            f"draft:{args.draft}",
            lambda: self._drafts.save_draft(args.draft, args.subject),
        )

    async def _discard(self, args: Discard) -> str:
        return await logged(
            "discard",
            f"draft:{args.draft}",
            lambda: self._drafts.discard_draft(args.draft, args.subject, args.message_id),
        )

    async def _list(self, args: dict) -> str:
        listing = await self._drafts.drafts()
        lines = [
            *map(_open_line, listing["open"]),
            *(self._saved_line(draft) for draft in listing["saved"]),
        ]
        return "\n".join(lines) or "No draft is open in Mail or saved in Drafts."

    async def _delete(self, args: SavedDraft) -> str:
        return await logged(
            "draft delete",
            f"message:{args.message_id}",
            lambda: self._drafts.delete_draft(args.message_id),
        )

    def _saved_line(self, draft: dict[str, Any]) -> str:
        moment = self._local(draft["date"])
        return (
            f"id:{draft['id']} {draft['account']}/Drafts {moment:%a %d %b %H:%M} "
            f"«{draft['subject']}» to {names(draft['to'])}"
        )


def _open_line(draft: dict[str, Any]) -> str:
    begins = " ".join(draft["body"].split())[:80]
    return f"draft:{draft['draft']} «{draft['subject']}» to {names(draft['to'])}; begins «{begins}»"
