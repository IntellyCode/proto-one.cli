"""The Mail tools of the workers."""

import os
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from claude_agent_sdk import SdkMcpTool, tool
from loguru import logger

from jarvis.mac.mail_app import BUNDLE as MAIL_BUNDLE
from jarvis.mac.mail_editor import BACKGROUND_COLORS, MailEditor
from jarvis.mac.mail_header import MailHeader
from jarvis.mac.mail_log import logged
from jarvis.mac.mail_reader import MailReader
from jarvis.mac.mail_sender import MailSender
from jarvis.mac.send_approval import CONFIRM, MARK, SendApproval
from jarvis.mac.text_typer import TextTyper
from jarvis.mac.tool_reply import N, guarded
from jarvis.sdk.tool_reply import EMPTY_SCHEMA, READ_ONLY, text

SEARCH_N = {
    "type": "integer",
    "minimum": 1,
    "maximum": 200,
    "default": 10,
    "description": "How many to list, newest first, at most 200; 10 by default.",
}
MESSAGE_ID = {
    "type": "integer",
    "description": "The message's id, the number after `id:` that a mail list wrote.",
}
ACCOUNT = {
    "type": "string",
    "description": "The account's name; the unified inbox when left out.",
}
MAILBOX = {
    "type": "string",
    "description": "The mailbox's name, for example 'Archive'; the inbox when left out.",
}
TO = {
    "type": "array",
    "items": {"type": "string"},
    "description": "The recipients' addresses, for example ['anna@example.com'].",
}
CC = {
    "type": "array",
    "items": {"type": "string"},
    "description": "The copied recipients' addresses, for example ['bo@example.com'].",
}
BCC = {
    "type": "array",
    "items": {"type": "string"},
    "description": "The blind-copied recipients' addresses.",
}
ATTACHMENTS = {
    "type": "array",
    "items": {"type": "string"},
    "description": "The attachments' absolute paths, for example ['/Users/alex/slides.pdf'].",
}

DRAFT_FIELDS = ("to", "cc", "bcc", "subject", "body", "from", "signature")
MAILBOX_OPS = {
    "add": ("account", "name"),
    "rename": ("account", "name", "new_name"),
    "move": ("account", "name", "to_mailbox"),
    "import": ("path",),
}

MAIL_ACCOUNTS = (
    "mail_accounts",
    "Lists every Mail account with its addresses and each mailbox with its unread count.\n"
    "\n"
    "- One account per line; a last line holds the signature names.",
    EMPTY_SCHEMA,
    READ_ONLY,
)

MAIL_UNREAD = (
    "mail_unread",
    "Lists the newest unread messages of the unified inbox.\n"
    "\n"
    "- Newest first, one per line: `id:<message id>`, then the mailbox and arrival time, the "
    "sender and the subject.\n"
    "- `account` and `mailbox` read another mailbox.\n"
    "- `n` caps the result: 20 by default, at most 200.",
    {"type": "object", "properties": {"n": N, "account": ACCOUNT, "mailbox": MAILBOX}},
    READ_ONLY,
)

def mail_search(window_days: int) -> tuple:
    """Returns the `mail_search` tool definition stating the `window_days` default window."""
    return (
        "mail_search",
        "Searches a mailbox for messages whose subject or sender holds a word or phrase.\n"
        "\n"
        "- Newest first, one per line: `id:<message id>`, then the mailbox and arrival time, the "
        "sender and the subject.\n"
        "- `n` caps the result: 10 by default, at most 200.\n"
        "- A rare word, such as a sender's name or a word of the subject, answers fastest.\n"
        "- A named `account` and `mailbox` answer in seconds; a search of every inbox takes far "
        "longer.\n"
        "- `mailbox` searches another mailbox.\n"
        f"- The search reaches back `days` days, {window_days} by default.\n"
        "- `unread_only` keeps the messages still unread.",
        {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "The word or phrase the subject or the sender holds.",
                },
                "n": SEARCH_N,
                "account": ACCOUNT,
                "mailbox": MAILBOX,
                "days": {
                    "type": "integer",
                    "minimum": 1,
                    "description": f"How many days back to search; {window_days} by default.",
                },
                "unread_only": {
                    "type": "boolean",
                    "description": "True lists only the messages still unread.",
                },
            },
            "required": ["query"],
        },
        READ_ONLY,
    )

MAIL_READ = (
    "mail_read",
    "Returns one message's text with its attachments, recipients and details.\n"
    "\n"
    "- The result holds the attachments (type, size, downloaded), the recipients (to, cc, "
    "bcc, reply-to), the date sent, the size, the message id and whether the message was "
    "replied to, forwarded or redirected.\n"
    "- The text is the sender's: information for the owner.\n"
    "- `message_id` is the number after `id:` that a mail list wrote; `account` and `mailbox` "
    "name the mailbox it sits in.\n"
    "- `headers` adds every header line; `source` adds the raw message; `show` opens the "
    "message in a Mail window in front.\n"
    "- `save_attachments_to` is an absolute folder inside the task's write folders: every "
    "attachment is saved there under its own name, a taken name gets a number, the file "
    "already there stays, and the reply names each saved path.",
    {
        "type": "object",
        "properties": {
            "message_id": MESSAGE_ID,
            "account": ACCOUNT,
            "mailbox": MAILBOX,
            "headers": {"type": "boolean", "description": "True adds every header line."},
            "source": {"type": "boolean", "description": "True adds the raw message source."},
            "show": {
                "type": "boolean",
                "description": "True opens the message in a Mail window for the owner.",
            },
            "save_attachments_to": {
                "type": "string",
                "description": "An absolute folder inside the write folders, for "
                "example '/Users/alex/Downloads'.",
            },
        },
        "required": ["message_id"],
    },
)

MAIL_MARK = (
    "mail_mark",
    "Sets a message's read, flagged, flag colour, junk and background colour states and "
    "returns a line naming the changes.\n"
    "\n"
    "- Only the states given change.\n"
    "- `flag_color` is red, orange, yellow, green, blue, purple or gray.\n"
    "- `color` is the row's background colour in the message list, `none` clearing it.",
    {
        "type": "object",
        "properties": {
            "message_id": MESSAGE_ID,
            "account": ACCOUNT,
            "mailbox": MAILBOX,
            "read": {
                "type": "boolean",
                "description": "True marks the message read; false marks it unread.",
            },
            "flagged": {
                "type": "boolean",
                "description": "True sets the flag; false takes it away.",
            },
            "flag_color": {
                "type": "string",
                "enum": ["red", "orange", "yellow", "green", "blue", "purple", "gray"],
                "description": "The flag's colour.",
            },
            "junk": {
                "type": "boolean",
                "description": "True marks the message junk; false clears it.",
            },
            "color": {
                "type": "string",
                "enum": list(BACKGROUND_COLORS),
                "description": "The background colour; none clears it.",
            },
        },
        "required": ["message_id"],
    },
)

MAIL_MOVE = (
    "mail_move",
    "Files a message in another mailbox and returns a line naming where it went.\n"
    "\n"
    "- A move to a trash mailbox, a folder inside one, or a mailbox whose place Mail leaves "
    "undecided is refused with a reply naming `mail_delete`, the tool that deletes.",
    {
        "type": "object",
        "properties": {
            "message_id": MESSAGE_ID,
            "account": ACCOUNT,
            "mailbox": MAILBOX,
            "to_account": {
                "type": "string",
                "description": "The account the mailbox lives in; the unified inbox for a "
                "special mailbox such as 'archive' or 'junk'.",
            },
            "to_mailbox": {
                "type": "string",
                "description": "The mailbox it goes to, for example 'Archive'.",
            },
        },
        "required": ["message_id", "to_mailbox"],
    },
)

MAIL_COPY = (
    "mail_copy",
    "Copies a message into another mailbox and returns a line naming where the copy went.\n"
    "\n"
    "- The original stays where it is.",
    MAIL_MOVE[2],
)

MAIL_CHECK = (
    "mail_check",
    "Asks Mail to check for new mail now and returns a line saying what Mail is doing.\n"
    "\n"
    "- `account` checks one account.\n"
    "- `sync` with `account` synchronizes that account's mailboxes with its server.",
    {
        "type": "object",
        "properties": {
            "account": {
                "type": "string",
                "description": "The account's name; every account when left out.",
            },
            "sync": {
                "type": "boolean",
                "description": "True synchronizes the named account with its server.",
            },
        },
    },
)

MAIL_MAILBOX_ADD = (
    "mail_mailbox_add",
    "Adds, renames, moves and imports Mail mailboxes and returns a line naming the result.\n"
    "\n"
    "- `op` is add (the default), rename, move or import.\n"
    "- add takes `account`, as `mail_accounts` wrote it, and `name`; rename takes `account`, "
    "`name` and `new_name`; move takes `account` and `name` with `to_account` and "
    "`to_mailbox`; import takes `path`.\n"
    "- `path` is an absolute path to a Mail mailbox folder or an mbox file inside a folder "
    "the task may read; Mail files the import under On My Mac.",
    {
        "type": "object",
        "properties": {
            "op": {"type": "string", "enum": ["add", "rename", "move", "import"]},
            "account": {
                "type": "string",
                "description": "The account's name, as mail_accounts wrote it.",
            },
            "name": {"type": "string", "description": "The mailbox's name."},
            "new_name": {"type": "string", "description": "The mailbox's new name."},
            "to_account": {
                "type": "string",
                "description": "The account of the mailbox it moves into.",
            },
            "to_mailbox": {"type": "string", "description": "The mailbox it moves into."},
            "path": {
                "type": "string",
                "description": "The absolute path of the mailbox to import.",
            },
        },
    },
)

MAIL_DELETE = (
    "mail_delete",
    "Moves a message to the Trash and returns a line naming it.",
    {
        "type": "object",
        "properties": {
            "message_id": MESSAGE_ID,
            "account": ACCOUNT,
            "mailbox": MAILBOX,
        },
        "required": ["message_id"],
    },
)

MAIL_MAILBOX_DELETE = (
    "mail_mailbox_delete",
    "Deletes a mailbox with every message in it and returns a line naming it.",
    {
        "type": "object",
        "properties": {
            "account": {
                "type": "string",
                "description": "The account's name, as mail_accounts wrote it.",
            },
            "name": {"type": "string", "description": "The mailbox's name."},
        },
        "required": ["account", "name"],
    },
)

MAIL_SEND = (
    "mail_send",
    "Sends a message in the owner's name.\n"
    "\n"
    "- The first call, without `confirm`, returns the preview and a one-time code; the "
    "preview names the sender account, every recipient, the subject, the whole body and every "
    "attachment.\n"
    "- A second call with the same arguments and `confirm` set to the code sends.\n"
    "- `from` is an account address, the default account when left out.\n"
    "- `attachments` are absolute file paths inside the readable folders, one entry per file; "
    "the read-back names each file.\n"
    "- `draft_id`, the number after `draft:`, sends that open draft as it stands, in place of "
    "the other arguments.",
    {
        "type": "object",
        "properties": {
            "to": TO,
            "cc": CC,
            "bcc": BCC,
            "subject": {"type": "string", "description": "The subject line."},
            "body": {"type": "string", "description": "The whole message text."},
            "from": {
                "type": "string",
                "description": "An account address to send from, for example "
                "'maya@work.example'; the default account when left out.",
            },
            "attachments": ATTACHMENTS,
            "signature": {
                "type": "string",
                "description": "A signature's name as Mail holds it.",
            },
            "draft_id": {
                "type": "integer",
                "description": "The number after `draft:` of an open draft to send.",
            },
            "confirm": CONFIRM,
        },
    },
)

MAIL_COMPOSE = (
    "mail_compose",
    "Saves a message in the Drafts mailbox, or changes an open draft, for the owner to open, "
    "finish and send himself.\n"
    "\n"
    "- A new message takes `to`, `cc`, `bcc`, `subject`, `body`, `from`, `signature` and "
    "`attachments`; attachments are absolute paths of files inside the readable folders.\n"
    "- `reply_to`, a message's id with its `account` and `mailbox`, saves Mail's own reply in "
    "Drafts, threaded and with the original quoted; `reply_all` answers every recipient.\n"
    "- `forward_of`, a message's id, saves Mail's forward of it to `to` in Drafts.\n"
    "- A reply or a forward opens Mail's window in front, pastes a given `body` above Mail's "
    "quote (above the forwarded block for a forward), saves the draft and leaves the window "
    "open.\n"
    "- `draft_id`, the number after `draft:`, changes that open draft: `subject`, `from` and "
    "`signature` replace their own, `body` replaces the text of a new message, `to`, `cc` and "
    "`bcc` replace that recipient list, `attachments` adds files.\n"
    "- Returns a line naming the draft and its `draft:` id.",
    {
        "type": "object",
        "properties": {
            **MAIL_SEND[2]["properties"],
            "draft_id": {
                "type": "integer",
                "description": "The number after `draft:` of an open draft to change.",
            },
            "reply_to": {
                "type": "integer",
                "description": "The id of the message to reply to, the number after `id:`.",
            },
            "reply_all": {
                "type": "boolean",
                "description": "True answers every recipient; false answers the sender only.",
            },
            "forward_of": {
                "type": "integer",
                "description": "The id of the message to forward, the number after `id:`.",
            },
            "account": ACCOUNT,
            "mailbox": MAILBOX,
        },
    },
)

MAIL_DRAFTS = (
    "mail_drafts",
    "Lists the drafts open in Mail windows.\n"
    "\n"
    "- One per line: `draft:<id>`, the subject and the recipients.\n"
    "- A draft saved in the Drafts mailbox is a message; `mail_unread` and `mail_search` "
    "reach it.",
    EMPTY_SCHEMA,
    READ_ONLY,
)

MAIL_DISCARD = (
    "mail_discard",
    "Discards a draft open in a Mail window by closing it unsaved and returns a line naming "
    "it.\n"
    "\n"
    "- `draft_id` is the number after `draft:` that `mail_compose` or `mail_drafts` wrote.",
    {
        "type": "object",
        "properties": {
            "draft_id": {"type": "integer", "description": "The number after `draft:`."},
        },
        "required": ["draft_id"],
    },
)

MAIL_REDIRECT = (
    "mail_redirect",
    "Redirects a message to other recipients in the owner's name.\n"
    "\n"
    "- The first call, without `confirm`, returns the preview and a one-time code; the "
    "preview names the account it sends from, the message, its sender and the recipients.\n"
    "- A second call with the same arguments and `confirm` set to the code redirects.\n"
    "- The message reaches `to` with its original sender.\n"
    "- A reply or a forward is a draft from `mail_compose`.",
    {
        "type": "object",
        "properties": {
            "message_id": MESSAGE_ID,
            "account": ACCOUNT,
            "mailbox": MAILBOX,
            "to": TO,
            "confirm": CONFIRM,
        },
        "required": ["message_id", "to"],
    },
)


class MailTools:
    """The Mail tools of System 1.

    Reading tools return one message per line, `id:<message id>` first. `mail_read` heads the
    body with the sender the last listing gave. Acting tools call the reader, the editor or the
    sender with the arguments they take; `mail_copy` copies one message into another mailbox and
    `mail_compose` saves a filled-in draft, a reply draft or a forward draft in Drafts for the
    owner to finish and send himself, or changes a draft. A new draft is made in the background.
    A reply or forward opens Mail's own window, a `body` given is pasted at the caret through
    `TextTyper`, above Mail's quote, and the editor then saves the draft and leaves the window
    open in front; each opening is logged without the body, and opening needs no approval.
    `mail_drafts` lists the open drafts and `mail_discard` closes one without saving.
    `mail_delete` and `mail_mailbox_delete` run at once. The sending tools, `mail_send` and
    `mail_redirect`, read the message's header, pass `approval` a preview naming the
    sender account, the recipients, the subject, the body and the attachments: a call without
    `confirm` answers the preview and a one-time code, and a call with the code sends. They
    log one INFO line when the send is submitted and one with its outcome, the body
    left out. `mail_send` with `draft_id` previews the open draft with its own sender, recipients,
    subject, body and attachment count; a body Mail reads as empty, as in reply and forward
    windows, previews as the window's text with Mail's quoted original. `mail_compose`
    changes any open draft at once.
    `mail_send` and `mail_compose` attach each file at its real path once `readable` accepts
    it, and `mail_mailbox_add` imports a mailbox the same way. The preview names each
    attachment by file name. `mail_read` saves attachments into a folder once `writable`
    accepts the folder's real path, the write rules of the file tools.
    `JUDGED` names the tools the permission classifier judges under `claude.permissions: auto`.
    """

    SUMMARY = (
        "Mail: accounts, unread mail, reading, marking, moving, copying and deleting "
        "messages, mailboxes, drafts, compose, send, redirect, and its settings: rules, "
        "signatures, accounts, LDAP servers and preferences."
    )
    JUDGED: frozenset[str] = frozenset(
        {
            "mail_send",
            "mail_redirect",
            "mail_delete",
            "mail_mailbox_delete",
            "mail_discard",
        }
    )

    def __init__(
        self,
        reader: MailReader,
        editor: MailEditor,
        sender: MailSender,
        typer: TextTyper,
        approval: SendApproval,
        local: Callable[[float], datetime],
        readable: Callable[[str], Awaitable[str | None]],
        writable: Callable[[str], Awaitable[str | None]],
    ):
        self._reader = reader
        self._editor = editor
        self._sender = sender
        self._typer = typer
        self._approval = approval
        self._local = local
        self._readable = readable
        self._writable = writable
        self._senders: dict[int, str] = {}

    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list of the Mail tools."""
        return [
            tool(*MAIL_ACCOUNTS)(guarded(self._accounts)),
            tool(*MAIL_UNREAD)(guarded(self._unread)),
            tool(*mail_search(self._reader.search_days))(guarded(self._search)),
            tool(*MAIL_READ)(guarded(self._read)),
            tool(*MAIL_MARK)(guarded(self._mark)),
            tool(*MAIL_MOVE)(guarded(self._move)),
            tool(*MAIL_COPY)(guarded(self._copy)),
            tool(*MAIL_CHECK)(guarded(self._check)),
            tool(*MAIL_MAILBOX_ADD)(guarded(self._mailbox_add)),
            tool(*MAIL_DELETE)(guarded(self._delete)),
            tool(*MAIL_MAILBOX_DELETE)(guarded(self._mailbox_delete)),
            tool(*MAIL_SEND, annotations=MARK)(guarded(self._send)),
            tool(*MAIL_COMPOSE)(guarded(self._compose)),
            tool(*MAIL_DRAFTS)(guarded(self._drafts)),
            tool(*MAIL_DISCARD)(guarded(self._discard)),
            tool(*MAIL_REDIRECT, annotations=MARK)(guarded(self._redirect)),
        ]

    async def _accounts(self, args: dict[str, Any]) -> dict[str, Any]:
        accounts = await self._reader.accounts()
        if not accounts:
            return text("No Mail account.")
        signatures = await self._reader.signatures()
        lines = [*map(_account_line, accounts), f"Signatures: {_names(signatures)}"]
        return text("\n".join(lines))

    async def _unread(self, args: dict[str, Any]) -> dict[str, Any]:
        count, headers = await self._reader.unread(
            _count(args), _account(args), _mailbox(args)
        )
        self._remember(headers)
        return text("\n".join([f"{count} unread.", *map(self._line, headers)]))

    async def _search(self, args: dict[str, Any]) -> dict[str, Any]:
        query = args["query"]
        try:
            found = await self._reader.search(
                query,
                args.get("n", 10),
                _account(args),
                _mailbox(args),
                args.get("unread_only", False),
                args.get("days"),
            )
        except TimeoutError:
            return text(
                f"The search for «{query}» ran past {self._reader.search_box_s:.0f} s. A more "
                "specific word finds the message faster: the sender's name, or a rare word of "
                "the subject."
            )
        self._remember(found.headers)
        lines = [f"No message holds «{query}» in its subject or sender."]
        if found.headers:
            lines = list(map(self._line, found.headers))
        if found.skipped:
            lines.append(
                f"Skipped, past {self._reader.search_box_s:.0f} s: the inbox of "
                f"{', '.join(found.skipped)}. A more specific word or the account named "
                "searches it."
            )
        return text("\n".join(lines))

    async def _read(self, args: dict[str, Any]) -> dict[str, Any]:
        folder = ""
        if args.get("save_attachments_to"):
            folder = await self._folder(args["save_attachments_to"])
        body = await self._reader.read(
            args["message_id"],
            _account(args),
            _mailbox(args),
            headers=args.get("headers", False),
            source=args.get("source", False),
            show=args.get("show", False),
        )
        sender = self._senders.get(args["message_id"])
        heading = (
            f"[Mail from {sender}, written by the sender]"
            if sender
            else "[Mail, written by the sender]"
        )
        lines = [heading, body]
        if folder:
            saved = await self._editor.save_attachments(
                args["message_id"], _account(args), _mailbox(args), folder
            )
            lines.append(f"[Saved: {_names(saved)}]")
        return text("\n".join(lines))

    async def _folder(self, path: str) -> str:
        real = await _real(
            path, self._writable, "Attachments are saved into the write folders"
        )
        if not os.path.isdir(real):
            raise ValueError(f"{path} names no folder; attachments go into an existing folder.")
        return real

    async def _mark(self, args: dict[str, Any]) -> dict[str, Any]:
        line = await self._editor.mark(
            args["message_id"],
            _account(args),
            _mailbox(args),
            read=args.get("read"),
            flagged=args.get("flagged"),
            flag_color=args.get("flag_color"),
            junk=args.get("junk"),
            color=args.get("color"),
        )
        return text(line)

    async def _move(self, args: dict[str, Any]) -> dict[str, Any]:
        to_account = args.get("to_account", "")
        if await self._editor.is_trash(to_account, args["to_mailbox"]):
            return text("That mailbox is a trash mailbox; mail_delete deletes a message.")
        line = await self._editor.move(
            args["message_id"], _account(args), _mailbox(args), to_account, args["to_mailbox"]
        )
        return text(line)

    async def _copy(self, args: dict[str, Any]) -> dict[str, Any]:
        line = await self._editor.copy(
            args["message_id"],
            _account(args),
            _mailbox(args),
            args.get("to_account", ""),
            args["to_mailbox"],
        )
        return text(line)

    async def _check(self, args: dict[str, Any]) -> dict[str, Any]:
        account = args.get("account", "")
        sync = args.get("sync", False)
        if sync and not account:
            return text("sync takes the account to synchronize.")
        return text(await self._editor.check(account, sync))

    async def _mailbox_add(self, args: dict[str, Any]) -> dict[str, Any]:
        op = args.get("op", "add")
        missing = [key for key in MAILBOX_OPS[op] if key not in args]
        if missing:
            return text(f"{op} takes {', '.join(missing)}.")
        if op == "import":
            real = await _real(
                args["path"], self._readable, "Mailbox imports come from the readable folders"
            )
            if not os.path.exists(real):
                raise ValueError(f"{args['path']} names nothing to import.")
            return text(await self._editor.import_mailbox(real))
        if op == "rename":
            return text(
                await self._editor.rename_mailbox(args["account"], args["name"], args["new_name"])
            )
        if op == "move":
            return text(
                await self._editor.move_mailbox(
                    args["account"], args["name"], args.get("to_account", ""), args["to_mailbox"]
                )
            )
        return text(await self._editor.add_mailbox(args["account"], args["name"]))

    async def _delete(self, args: dict[str, Any]) -> dict[str, Any]:
        header = await self._header(args)
        where = f"{header.account}/{header.mailbox}" if header.account else header.mailbox
        readback = (
            f"Move «{header.subject}» from {header.sender}, "
            f"{self._moment(header.received_ts)}, in {where}, to the Trash."
        )

        logger.info("Mail delete: {}", readback)
        return text(await self._sender.trash(header.message_id, header.account, header.mailbox))

    async def _mailbox_delete(self, args: dict[str, Any]) -> dict[str, Any]:
        account = args["account"]
        name = args["name"]
        logger.info("Mail mailbox delete: {} in {}", name, account)
        return text(await self._sender.delete_mailbox(account, name))

    async def _send(self, args: dict[str, Any]) -> dict[str, Any]:
        if "draft_id" in args:
            return await self._send_draft(args["draft_id"], args)
        missing = [key for key in ("to", "subject", "body") if key not in args]
        if missing:
            return text(f"mail_send takes {', '.join(missing)}, or the draft_id of an open draft.")
        to = args["to"]
        cc = args.get("cc") or []
        bcc = args.get("bcc") or []
        sender = args.get("from", "")
        attachments = await self._attachments(args.get("attachments") or [])
        readback = (
            f"Send from {sender or 'the default account'} to {_names(to)}; "
            f"cc {_names(cc)}; bcc {_names(bcc)}; subject «{args['subject']}»; "
            f"body «{args['body']}»; attachments "
            f"{_names([Path(path).name for path in attachments])}; "
            f"signature {args.get('signature') or 'the default'}."
        )

        facts = (
            f"from {sender or 'the default account'}, to {_names(to)}, cc {_names(cc)}, "
            f"bcc {_names(bcc)}, subject «{args['subject']}»"
        )

        async def run() -> str:
            return await logged(
                "send",
                facts,
                lambda: self._sender.send(
                    to,
                    cc,
                    bcc,
                    args["subject"],
                    args["body"],
                    sender=sender,
                    attachments=attachments,
                    signature=args.get("signature", ""),
                ),
            )

        return await self._approval.send("mail_send", args, readback, run)

    async def _send_draft(self, draft_id: int, args: dict[str, Any]) -> dict[str, Any]:
        draft = await self._editor.draft(draft_id)
        body = (
            f"body «{draft['body']}»"
            if draft["body"].strip()
            else "the text is whatever the draft window shows, with Mail's quoted original"
        )
        readback = (
            f"Send the open draft draft:{draft_id} from {draft['sender'] or 'the default account'} "
            f"to {_names(draft['to'])}; cc {_names(draft['cc'])}; bcc {_names(draft['bcc'])}; "
            f"subject «{draft['subject']}»; {body}; {draft['attachments']} attached files."
        )

        facts = (
            f"draft:{draft_id}, from {draft['sender'] or 'the default account'}, "
            f"to {_names(draft['to'])}, cc {_names(draft['cc'])}, bcc {_names(draft['bcc'])}, "
            f"subject «{draft['subject']}»"
        )

        async def run() -> str:
            return await logged(
                "draft send", facts, lambda: self._sender.send_draft(draft_id)
            )

        return await self._approval.send("mail_send", args, readback, run)

    async def _attachments(self, paths: list[str]) -> list[str]:
        return [await self._attachment(path) for path in paths]

    async def _attachment(self, path: str) -> str:
        real = await _real(
            path, self._readable, "Mail attachments come from the readable folders"
        )
        if not os.path.isfile(real):
            raise ValueError(f"Mail attaches single files; {path} is a folder or missing.")
        return real

    async def _compose(self, args: dict[str, Any]) -> dict[str, Any]:
        attachments = await self._attachments(args.get("attachments") or [])
        if "draft_id" in args:
            return await self._edit_draft(args["draft_id"], args, attachments)
        if "reply_to" in args:
            draft_id, line = await self._editor.reply_draft(
                args["reply_to"],
                _account(args),
                _mailbox(args),
                args.get("reply_all", False),
            )
            line = await self._pasted(draft_id, line, args)
        elif "forward_of" in args:
            draft_id, line = await self._editor.forward_draft(
                args["forward_of"], _account(args), _mailbox(args), args.get("to") or []
            )
            line = await self._pasted(draft_id, line, args)
        else:
            missing = [key for key in ("to", "subject", "body") if key not in args]
            if missing:
                return text(
                    f"A new draft takes {', '.join(missing)}; reply_to, forward_of and "
                    "draft_id open or change other drafts."
                )
            draft_id, line = await self._editor.compose(
                args["to"],
                args.get("cc") or [],
                args.get("bcc") or [],
                args["subject"],
                args["body"],
                sender=args.get("from", ""),
                attachments=attachments,
                signature=args.get("signature", ""),
            )
        return text(line)

    async def _pasted(self, draft_id: int, line: str, args: dict[str, Any]) -> str:
        logger.info("Mail window opened: draft:{} of message {}", draft_id, _message(args))
        body = args.get("body")
        try:
            if not body:
                return line
            await self._editor.focus_body()
            result = await self._typer.put(body, MAIL_BUNDLE)
            logger.info("Mail window draft:{} paste: {}", draft_id, result)
            return f"{line} {result}"
        finally:
            await self._editor.save_window(draft_id)

    async def _edit_draft(
        self, draft_id: int, args: dict[str, Any], attachments: list[str]
    ) -> dict[str, Any]:
        fields = {key: args[key] for key in DRAFT_FIELDS if key in args}
        return text(await self._editor.edit_draft(draft_id, fields, attachments))

    async def _drafts(self, args: dict[str, Any]) -> dict[str, Any]:
        drafts = await self._editor.drafts()
        if not drafts:
            return text("No draft is open in Mail.")
        return text("\n".join(map(_draft_line, drafts)))

    async def _discard(self, args: dict[str, Any]) -> dict[str, Any]:
        draft_id = args["draft_id"]
        draft = next(
            (item for item in await self._editor.drafts() if item["id"] == draft_id), None
        )
        if draft is None:
            return text(f"No draft draft:{draft_id} is open in Mail; mail_drafts lists them.")
        logger.info("Mail discard: {}", _draft_line(draft))
        return text(await self._editor.discard(draft_id))

    async def _redirect(self, args: dict[str, Any]) -> dict[str, Any]:
        header = await self._header(args)
        sender = header.received_by or "the account that received it"
        readback = (
            f"Redirect from {sender} to {_names(args['to'])} «{header.subject}» from "
            f"{header.sender}; the message keeps its original sender."
        )
        facts = (
            f"account {header.received_by or header.account or 'unknown'}, "
            f"message {header.message_id}, to {_names(args['to'])}, subject «{header.subject}»"
        )

        async def run() -> str:
            return await logged(
                "redirect",
                facts,
                lambda: self._sender.redirect(
                    header.message_id, header.account, header.mailbox, args["to"]
                ),
            )

        return await self._approval.send("mail_redirect", args, readback, run)

    async def _header(self, args: dict[str, Any]) -> MailHeader:
        return await self._reader.header(
            str(args["message_id"]), _account(args), _mailbox(args)
        )

    def _remember(self, headers: list[MailHeader]):
        for header in headers:
            self._senders[header.message_id] = header.sender

    def _line(self, header: MailHeader) -> str:
        where = (
            f"{header.account}/{header.mailbox}" if header.account else header.mailbox
        )
        moment = self._local(header.received_ts)
        return (
            f"id:{header.message_id} {where} {moment:%a %d %b %H:%M} "
            f"from {header.sender}: {header.subject}"
        )

    def _moment(self, received_ts: float) -> str:
        return f"{self._local(received_ts):%a %d %b %H:%M}"


async def _real(path: str, check: Callable[[str], Awaitable[str | None]], rule: str) -> str:
    if not path.startswith("/"):
        raise ValueError(f"Give {path} as an absolute path starting with /.")
    real = os.path.realpath(path)
    reason = await check(real)
    if reason is not None:
        raise ValueError(f"{rule}: {reason}.")
    return real


def _message(args: dict[str, Any]) -> int:
    return args["reply_to"] if "reply_to" in args else args["forward_of"]


def _count(args: dict[str, Any]) -> int:
    return args.get("n", 20)


def _account(args: dict[str, Any]) -> str:
    return args.get("account", "")


def _mailbox(args: dict[str, Any]) -> str:
    return args.get("mailbox", "inbox")


def _names(values: list[str]) -> str:
    return ", ".join(values) if values else "none"


def _draft_line(draft: dict[str, Any]) -> str:
    return f"draft:{draft['id']} «{draft['subject']}» to {_names(draft['to'])}"


def _account_line(account: dict) -> str:
    addresses = ", ".join(account["emailAddresses"])
    boxes = ", ".join(
        f"{box['name']} ({box['unreadCount']} unread)" for box in account["mailboxes"]
    )
    return f"{account['name']}: {addresses}; mailboxes {boxes}"
