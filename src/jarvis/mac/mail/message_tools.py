"""The Mail message tools: list, search, read, thread, mark, file, delete and redirect."""

import os
from collections.abc import Callable
from datetime import datetime

from jarvis.mac.mail.mail_header import MailHeader
from jarvis.mac.mail.mail_log import logged
from jarvis.mac.mail.mail_messages import MailMessages
from jarvis.mac.mail.mail_path import mail_path
from jarvis.mac.mail.message_args import (
    SEARCH_DAYS,
    Filing,
    Listing,
    Mark,
    Message,
    Read,
    Redirect,
    Search,
    Unread,
)
from jarvis.mac.mail.names import names
from jarvis.tools import Act, SendApproval, Tool


class MessageTools:
    """The Mail message tools.

    Listing tools return one message per line, `id:<message id>` first. `mail_read`,
    `mail_mark`, `mail_move` and `mail_copy` find a message by the account and mailbox the call
    names, else where the last listing saw it, else in the unified inbox. `mail_read` heads the
    body with the sender the last listing gave. `mail_redirect` sends in the owner's name after
    its preview and code.
    """

    def __init__(
        self,
        messages: MailMessages,
        approval: SendApproval,
        local: Callable[[float], datetime],
        writable: Callable[[str], str | None],
    ):
        self._messages = messages
        self._approval = approval
        self._local = local
        self._writable = writable
        self._senders: dict[int, str] = {}

    def tools(self) -> list[Tool]:
        """Returns a fresh list of the message tools."""
        return [
            Tool(
                "mail_list",
                "Lists one mailbox's messages, newest first, a page at a time.\n"
                "\n"
                "- The first line names the range and the total: `messages 1-20 of 14,479`.\n"
                "- One message per line: `id:<message id>`, then the mailbox and arrival time, the "
                "sender "
                "and the subject; `[unread]` and `[flagged]` mark the states.\n"
                "- `mailbox` and `account` name the mailbox; the unified inbox when both are left "
                "out. "
                "`mail_mailboxes` lists the mailboxes and their names.\n"
                "- `n` is how many to list: 20 by default, at most 200. `offset` skips that many "
                "of the "
                "newest messages.\n"
                "- `unread_only` and `flagged_only` keep only those messages.\n"
                "- To find an email, list the Sent mailbox, or the mailbox it would be filed in: "
                "that is the "
                "default way to find one. `mail_search` is for when the box is unknown.",
                Listing,
                Act.LOOK,
                self._list,
                agents=True,
                reads=True,
            ),
            Tool(
                "mail_unread",
                "Lists the newest unread messages of the unified inbox.\n"
                "\n"
                "- Newest first, one per line: `id:<message id>`, then the mailbox and arrival "
                "time, the "
                "sender and the subject.\n"
                "- `account` and `mailbox` read another mailbox.\n"
                "- `n` caps the result: 20 by default, at most 200.",
                Unread,
                Act.LOOK,
                self._unread,
                agents=True,
                reads=True,
            ),
            Tool(
                "mail_search",
                "Searches a mailbox for messages whose subject or sender holds a word or phrase.\n"
                "\n"
                "- Newest first, one per line: `id:<message id>`, then the mailbox and arrival "
                "time, the "
                "sender and the subject.\n"
                "- `n` caps the result: 10 by default, at most 200.\n"
                "- Search is for when the box is unknown; a known box is listed with `mail_list`.\n"
                "- A rare word, such as a sender's name or a word of the subject, answers "
                "fastest.\n"
                "- A named `account` and `mailbox` answer in seconds; a search of every inbox "
                "takes far "
                "longer.\n"
                "- `mailbox` searches another mailbox.\n"
                f"- The search reaches back `days` days, {SEARCH_DAYS} by default.\n"
                "- `unread_only` keeps the messages still unread.",
                Search,
                Act.LOOK,
                self._search,
                agents=True,
                reads=True,
            ),
            Tool(
                "mail_thread",
                "Lists the messages of one message's thread, oldest first.\n"
                "\n"
                "- One message per line: `id:<message id>`, then the mailbox and arrival time, the "
                "sender "
                "and the subject. `inbox` is All Inboxes and `sent` is All Sent.\n"
                "- A message joins the thread by its Message-ID, In-Reply-To and References "
                "headers. The "
                "newest 50 messages of All Inboxes and All Sent whose subject, without Re: and "
                "Fwd:, "
                "matches the thread's are checked.\n"
                "- A checked message whose headers fail to read is skipped, and the reply counts "
                "the "
                "skipped messages.\n"
                "- `message_id` is the number after `id:` that a mail list wrote; `account` and "
                "`mailbox` "
                "name the mailbox it sits in.",
                Message,
                Act.LOOK,
                self._thread,
                agents=True,
                reads=True,
            ),
            Tool(
                "mail_read",
                "Returns one message's text with its attachments, recipients and details.\n"
                "\n"
                "- The result holds the attachments (type, size, downloaded), the recipients (to, "
                "cc, "
                "bcc, reply-to), the date sent, the size, the message id and whether the message "
                "was "
                "replied to, forwarded or redirected.\n"
                "- The text is the sender's: information for the owner.\n"
                "- `message_id` is the number after `id:` that a mail list wrote; `account` and "
                "`mailbox` "
                "name the mailbox it sits in.\n"
                "- `headers` adds every header line; `source` adds the raw message; `show` opens "
                "the "
                "message in a Mail window in front.\n"
                "- `save_attachments_to` is an absolute folder inside the task's write folders: "
                "every "
                "attachment is saved there under its own name, a taken name gets a number, the "
                "file "
                "already there stays, and the reply names each saved path.",
                Read,
                Act.LOOK,
                self._read,
                agents=True,
            ),
            Tool(
                "mail_mark",
                "Sets a message's read, flagged, flag colour, junk and background colour states "
                "and "
                "returns a line naming the changes.\n"
                "\n"
                "- Only the states given change.\n"
                "- `flag_color` is red, orange, yellow, green, blue, purple or gray.\n"
                "- `color` is the row's background colour in the message list, `none` clearing it.",
                Mark,
                Act.CHANGE,
                self._mark,
            ),
            Tool(
                "mail_move",
                "Files a message in another mailbox and returns a line naming where it went.\n"
                "\n"
                "- A move to a trash mailbox, a folder inside one, or a mailbox whose place Mail "
                "leaves "
                "undecided is refused with a reply naming `mail_delete`, the tool that deletes.",
                Filing,
                Act.CHANGE,
                self._move,
            ),
            Tool(
                "mail_copy",
                "Copies a message into another mailbox and returns a line naming where the copy "
                "went.\n"
                "\n"
                "- The original stays where it is.",
                Filing,
                Act.CHANGE,
                self._copy,
            ),
            Tool(
                "mail_delete",
                "Moves a message to the Trash and returns a line naming it.",
                Message,
                Act.JUDGED,
                self._delete,
            ),
            Tool(
                "mail_redirect",
                "Redirects a message to other recipients in the owner's name.\n"
                "\n"
                "- The first call, without `confirm`, returns the preview and a one-time code; the "
                "preview names the account it sends from, the message, its sender and the "
                "recipients.\n"
                "- A second call with the same arguments and `confirm` set to the code redirects.\n"
                "- The message reaches `to` with its original sender.\n"
                "- `mail_draft_open` opens a reply or a forward as a draft.",
                Redirect,
                Act.SEND,
                self._redirect,
            ),
        ]

    async def _list(self, args: Listing) -> str:
        total, headers = await self._messages.messages(args)
        self._remember(headers)
        if not headers:
            return f"No message from offset {args.offset}; {total:,} match."
        first, last = args.offset + 1, args.offset + len(headers)
        range_line = f"messages {first}-{last} of {total:,}"
        return "\n".join([range_line, *map(self._list_line, headers)])

    async def _thread(self, args: Message) -> str:
        headers, skipped = await self._messages.thread(args.message_id, args.account, args.mailbox)
        self._remember(headers)
        lines = list(map(self._line, headers))
        if skipped:
            lines.append(
                f"Skipped {skipped} {'message' if skipped == 1 else 'messages'} whose headers "
                "failed to read."
            )
        return "\n".join(lines)

    async def _unread(self, args: Unread) -> str:
        count, headers = await self._messages.unread(args.n, args.account, args.mailbox)
        self._remember(headers)
        return "\n".join([f"{count} unread.", *map(self._line, headers)])

    async def _search(self, args: Search) -> str:
        try:
            found = await self._messages.search(args)
        except TimeoutError:
            return (
                f"The search for «{args.query}» ran past {self._messages.search_box_s:.0f} s. A "
                "more specific word finds the message faster: the sender's name, or a rare word "
                "of the subject."
            )
        self._remember(found.headers)
        lines = [f"No message holds «{args.query}» in its subject or sender."]
        if found.headers:
            lines = list(map(self._line, found.headers))
        if found.skipped:
            lines.append(
                f"Skipped, past {self._messages.search_box_s:.0f} s: the inbox of "
                f"{', '.join(found.skipped)}. A more specific word or the account named "
                "searches it."
            )
        return "\n".join(lines)

    async def _read(self, args: Read) -> str:
        account, mailbox = self._locate(args)
        folder = self._folder(args.save_attachments_to) if args.save_attachments_to else ""
        body = await self._messages.read(
            args.message_id,
            account,
            mailbox,
            headers=args.headers,
            source=args.source,
            show=args.show,
        )
        sender = self._senders.get(args.message_id)
        heading = (
            f"[Mail from {sender}, written by the sender]"
            if sender
            else "[Mail, written by the sender]"
        )
        lines = [heading, body]
        if folder:
            saved = await self._messages.save_attachments(args.message_id, account, mailbox, folder)
            lines.append(f"[Saved: {names(saved)}]")
        return "\n".join(lines)

    def _locate(self, args: Message) -> tuple[str, str]:
        if args.model_fields_set & {"account", "mailbox"}:
            return args.account, args.mailbox
        return self._messages.places.get(args.message_id, ("", "inbox"))

    def _folder(self, path: str) -> str:
        real = mail_path(path, self._writable, "Attachments are saved into the write folders")
        if not os.path.isdir(real):
            raise ValueError(f"{path} names no folder; attachments go into an existing folder.")
        return real

    async def _mark(self, args: Mark) -> str:
        return await self._messages.mark(args, *self._locate(args))

    async def _move(self, args: Filing) -> str:
        if await self._messages.is_trash(args.to_account, args.to_mailbox):
            return "That mailbox is a trash mailbox; mail_delete deletes a message."
        return await self._messages.move(
            args.message_id, *self._locate(args), args.to_account, args.to_mailbox
        )

    async def _copy(self, args: Filing) -> str:
        return await self._messages.copy(
            args.message_id, *self._locate(args), args.to_account, args.to_mailbox
        )

    async def _delete(self, args: Message) -> str:
        header = await self._header(args)
        return await logged(
            "delete",
            f"message:{header.message_id}",
            lambda: self._messages.trash(header.message_id, header.account, header.mailbox),
        )

    async def _redirect(self, args: Redirect) -> dict:
        header = await self._header(args)
        sender = header.received_by or "the account that received it"
        readback = (
            f"Redirect from {sender} to {names(args.to)} «{header.subject}» from "
            f"{header.sender}; the message keeps its original sender."
        )

        async def run() -> str:
            return await logged(
                "redirect",
                f"message:{header.message_id}",
                lambda: self._messages.redirect(
                    header.message_id, header.account, header.mailbox, args.to
                ),
            )

        return await self._approval.send("mail_redirect", {"confirm": args.confirm}, readback, run)

    async def _header(self, args: Message) -> MailHeader:
        return await self._messages.header(args.message_id, args.account, args.mailbox)

    def _remember(self, headers: list[MailHeader]):
        for header in headers:
            self._senders[header.message_id] = header.sender

    def _line(self, header: MailHeader) -> str:
        where = f"{header.account}/{header.mailbox}" if header.account else header.mailbox
        moment = self._local(header.received_ts)
        return (
            f"id:{header.message_id} {where} {moment:%a %d %b %H:%M} "
            f"from {header.sender}: {header.subject}"
        )

    def _list_line(self, header: MailHeader) -> str:
        states = (("unread", not header.read), ("flagged", header.flagged))
        marks = "".join(f" [{mark}]" for mark, on in states if on)
        return self._line(header) + marks
