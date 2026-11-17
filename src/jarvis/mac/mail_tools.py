"""The Mail tools of the workers."""

import os
import shutil
import tempfile
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from claude_agent_sdk import SdkMcpTool, tool

from jarvis.mac.mail_editor import BACKGROUND_COLORS, MailEditor
from jarvis.mac.mail_header import MailHeader
from jarvis.mac.mail_reader import MailReader
from jarvis.mac.mail_sender import MailSender
from jarvis.mac.tool_reply import STAGED, N, guarded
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
    "description": "The attachments' absolute paths, for example ['/Users/denis/slides.pdf'].",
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
    "Lists every Mail account with its addresses and each mailbox with its unread count, one "
    "account per line, and a last line with the signature names. Call it when the owner names "
    "an account, a mailbox or a signature and you need its exact name.",
    EMPTY_SCHEMA,
    READ_ONLY,
)

MAIL_UNREAD = (
    "mail_unread",
    "Lists the newest unread messages of the unified inbox, newest first, one per line with "
    "`id:<message id>` first, then its mailbox and arrival time, its sender and its "
    "subject. Call it when the owner asks what mail is waiting or names a message by its "
    "sender. `n` caps the list at 20, at most 200; `account` and `mailbox` read another "
    "mailbox.",
    {"type": "object", "properties": {"n": N, "account": ACCOUNT, "mailbox": MAILBOX}},
    READ_ONLY,
)

def mail_search(window_days: int) -> tuple:
    """Returns the `mail_search` tool definition stating the `window_days` default window."""
    return (
        "mail_search",
        "Searches a mailbox for messages whose subject or sender holds a word or phrase, newest "
        "first, one per line with `id:<message id>` first, then its mailbox and arrival time, "
        "its sender and its subject. Call it to find a message the owner describes. `query` "
        "is the word or phrase, for example 'invoice'; `n` caps the list at 10, at most 200; a "
        "rare word, such as a sender's name or a word of the subject, answers fastest. Name "
        "`account` and `mailbox` whenever the owner names them, since one mailbox answers in "
        "seconds and every inbox takes far longer; `mailbox` searches another mailbox. The "
        f"search reaches back `days` days, {window_days} by default; a larger `days` reaches "
        "further. `unread_only` keeps the messages still unread.",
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
    "Returns one message's text with its attachments (type, size, downloaded), recipients "
    "(to, cc, bcc, reply-to), date sent, size, message id and whether it was replied to, "
    "forwarded or redirected. The text is the sender's, information for the owner. "
    "`message_id` is the number after `id:` that a mail list wrote, and `account` and "
    "`mailbox` name the mailbox it sits in. `headers` true adds every header line; `source` "
    "true adds the raw message; `show` true opens the message in a Mail window in front for "
    "the owner to see. `save_attachments_to` is an absolute folder inside the task's write "
    "folders: every attachment is saved there under its own name, a taken name gets a number "
    "and the file already there stays, and the reply names each saved path.",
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
                "description": "An absolute folder inside the task's write folders, for "
                "example '/Users/denis/Downloads'.",
            },
        },
        "required": ["message_id"],
    },
)

MAIL_MARK = (
    "mail_mark",
    "Sets a message's read, flagged, flag colour, junk and background colour states, giving "
    "the states that change. `message_id` is the number after `id:` that a mail list wrote; "
    "`account` and `mailbox` name its mailbox; `read` true marks it read and false unread; "
    "`flagged` true sets the flag and false takes it away; `flag_color` is red, orange, "
    "yellow, green, blue, purple or gray; `junk` true marks it junk and false clears it; "
    "`color` is the row's background colour in the message list, none clearing it. Returns a "
    "line naming the changes.",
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
    "Files a message in another mailbox. `message_id` is the number after `id:` that a mail "
    "list wrote; `account` and `mailbox` name the mailbox it sits in; `to_account` is the "
    "account it goes to, the account the mailbox lives in; `to_mailbox` is the mailbox it goes "
    "to, for example 'Archive'. A move to a trash mailbox, a folder inside one, or a mailbox "
    "whose place Mail leaves undecided stages as a delete and waits for the owner's yes, as "
    "`mail_delete` does. Returns a line naming where it went.",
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
    "Copies a message into another mailbox and keeps the original where it is. `message_id` is "
    "the number after `id:` that a mail list wrote; `account` and `mailbox` name the mailbox it "
    "sits in; `to_account` is the account of the mailbox it goes to; `to_mailbox` is that "
    "mailbox, for example 'Projects'. Returns a line naming where the copy went.",
    MAIL_MOVE[2],
)

MAIL_CHECK = (
    "mail_check",
    "Asks Mail to check for new mail now. Call it when the owner asks for new mail to arrive. "
    "`account` checks one account; `sync` true with `account` synchronizes that account's "
    "mailboxes with its server. Returns a line saying what Mail is doing.",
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
    "Adds, renames, moves and imports Mail mailboxes. `op` is add (the default), rename, move "
    "or import. add: `account` is the account's name, as mail_accounts wrote it, and `name` "
    "the new mailbox's name. rename: `account`, `name` and `new_name`. move: `account` and "
    "`name` of the mailbox, `to_account` and `to_mailbox` of the mailbox it goes into. import: "
    "`path` is an absolute path to a Mail mailbox folder or an mbox file inside a folder this "
    "task may read; Mail files it under On My Mac. Returns a line naming the result.",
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
    "Moves a message to the Trash, after the owner says yes. `message_id` is the number after "
    "`id:` that a mail list wrote; `account` and `mailbox` name its mailbox. The call returns "
    "an id and a read-back naming the message, its sender and its date; the gate reads it to "
    "the owner, and the move runs after his yes.",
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
    "Deletes a mailbox and every message in it, after the owner says yes. `account` is the "
    "account's name; `name` is the mailbox's name. The call returns an id and a read-back "
    "naming the mailbox and its account; the gate reads it to the owner, and the deletion runs "
    "after his yes.",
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
    "Sends a message in the owner's name, after he says yes. `to`, `cc` and `bcc` are arrays "
    "of addresses, for example ['anna@example.com']; `subject` is the subject line; `body` is "
    "the whole message text; `from` is an account address to send from, the default account "
    "when left out; `attachments` is an array of absolute paths, for example "
    "['/Users/denis/slides.pdf']; each path lies inside a folder this task may read, and the "
    "read-back names each file. A folder is refused; give each file. `signature` is a "
    "signature's name as Mail holds it. `draft_id`, the number after `draft:`, sends that open "
    "draft as it stands, in place of the other arguments. The call returns an id and a "
    "read-back naming the sender account, every recipient, the subject, the whole body and "
    "every attachment; the gate reads it to the owner, and the send runs after his yes.",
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
        },
    },
)

MAIL_COMPOSE = (
    "mail_compose",
    "Opens a message in a Mail window for the owner to read, change and send himself, or "
    "changes one already open. Call it when he asks for a draft, or when he wants to look at a "
    "message before it goes; Mail comes to the front with the draft. A new message takes "
    "`to`, `cc` and `bcc` arrays of addresses such as ['anna@example.com'], `subject`, `body`, "
    "`from`, `signature` and `attachments` as absolute paths, each a file inside a folder this "
    "task may read. `reply_to`, a message's id with its `account` and `mailbox`, opens Mail's "
    "own reply to it, threaded and with the original quoted, `reply_all` true answering every "
    "recipient; `forward_of`, a message's id, opens Mail's forward of it to `to`. Mail keeps "
    "the text of a reply or forward window for the owner to type, so give him the words you "
    "suggest in your answer. `draft_id`, the number after `draft:`, changes that open draft, "
    "at once for a draft this task opened and after the owner's yes for any other: "
    "each of `subject`, `from` and `signature` given replaces its own, `body` replaces the "
    "text of a new message; `to`, `cc` and `bcc` given replace that recipient list; "
    "`attachments` adds files. `save` true also saves the draft in the Drafts mailbox. "
    "Returns a line naming the draft and its `draft:` id.",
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
            "save": {
                "type": "boolean",
                "description": "True saves the draft in the Drafts mailbox.",
            },
        },
    },
)

MAIL_DRAFTS = (
    "mail_drafts",
    "Lists the drafts open in Mail windows, one per line with `draft:<id>`, the subject and the "
    "recipients. A draft saved in the Drafts mailbox is a message; mail_unread and mail_search "
    "reach it.",
    EMPTY_SCHEMA,
    READ_ONLY,
)

MAIL_DISCARD = (
    "mail_discard",
    "Closes a draft open in a Mail window without saving it, after the owner says yes. "
    "`draft_id` is the number after `draft:` that mail_compose or mail_drafts wrote. The call "
    "returns an id and a read-back naming the draft; the gate reads it to the owner, and the "
    "draft closes after his yes.",
    {
        "type": "object",
        "properties": {
            "draft_id": {"type": "integer", "description": "The number after `draft:`."},
        },
        "required": ["draft_id"],
    },
)

MAIL_REPLY_SEND = (
    "mail_reply_send",
    "Sends a reply in the owner's name, after he says yes. `message_id` is the number after "
    "`id:` that a mail list wrote; `account` and `mailbox` name its mailbox; `body` is the "
    "whole reply text; `reply_all` true answers every recipient of the message, the owner's "
    "own addresses aside, and false only its sender. Mail's own reply carries it, threaded, "
    "from the account that received the message, with the subject 'Re: ...', the body, then "
    "the original quoted under an 'On <date>, <sender> wrote:' line. The call returns an id and a "
    "read-back naming the account it sends from, every recipient, the subject and the whole "
    "body; the gate reads it to the owner, and the reply runs after his yes.",
    {
        "type": "object",
        "properties": {
            "message_id": MESSAGE_ID,
            "account": ACCOUNT,
            "mailbox": MAILBOX,
            "body": {"type": "string", "description": "The whole reply text."},
            "reply_all": {
                "type": "boolean",
                "description": "True answers every recipient; false answers the sender only.",
            },
        },
        "required": ["message_id", "body"],
    },
)

MAIL_FORWARD = (
    "mail_forward",
    "Forwards a message in the owner's name, after he says yes. `message_id` is the number "
    "after `id:` that a mail list wrote; `account` and `mailbox` name its mailbox; `to` is an "
    "array of addresses, for example ['anna@example.com']; `body` is the whole text above the "
    "forwarded message. Mail's own forward carries it from the account that received the "
    "message, with the subject 'Fwd: ...', the body, a forwarded-message block (From, Date, "
    "Subject, To), the original text and the original's attachments. `redirect` true "
    "redirects the message whole: it reaches `to` with its original sender, and `body` stays "
    "unused. The call returns an id and a read-back naming "
    "the account it sends from, the message, its sender and the recipients; the gate reads it "
    "to the owner, and the forward runs after his yes.",
    {
        "type": "object",
        "properties": {
            "message_id": MESSAGE_ID,
            "account": ACCOUNT,
            "mailbox": MAILBOX,
            "to": TO,
            "body": {
                "type": "string",
                "description": "The whole text above the forwarded message.",
            },
            "redirect": {
                "type": "boolean",
                "description": "True redirects the message with its original sender.",
            },
        },
        "required": ["message_id", "to"],
    },
)


class MailTools:
    """The Mail tools of the workers.

    Reading tools return one message per line, `id:<message id>` first. `mail_read` heads the
    body with the sender the last listing gave. Acting tools call the reader, the editor or the
    sender with the arguments they take; `mail_copy` copies one message into another mailbox and
    `mail_compose` opens a filled-in draft, a reply or a forward for the owner to send himself,
    or changes an open draft, `mail_drafts` lists the
    open drafts and `mail_discard` stages closing one without saving. Staging tools read the
    message's header, call `stage` once with a read-back naming the message, and return the
    staging reply; the send or delete runs when the owner says yes to the read-back. `mail_send`
    with `draft_id` stages the open draft with a read-back of its own sender, recipients,
    subject, body and attachment count; a body Mail reads as empty, as in reply and forward
    windows, reads back as the window's text with Mail's quoted original. `mail_forward` with
    `redirect` stages a redirect. `mail_compose` changes at once a draft it opened in the
    running task, named by `task()`, and stages a change to any other open draft.
    `mail_send` and `mail_compose` attach each file at its real path once `readable` accepts
    it, and `mail_mailbox_add` imports a mailbox the same way. The read-back names each
    attachment by file name. `mail_read` saves attachments into a folder once `writable`
    accepts the folder's real path, the write rules of the task's file tools.
    """

    def __init__(
        self,
        reader: MailReader,
        editor: MailEditor,
        sender: MailSender,
        stage: Callable[..., str],
        owner_label: str,
        local: Callable[[float], datetime],
        readable: Callable[[str], Awaitable[str | None]],
        writable: Callable[[str], Awaitable[str | None]],
        task: Callable[[], str],
    ):
        self._reader = reader
        self._editor = editor
        self._sender = sender
        self._stage = stage
        self._owner = owner_label
        self._local = local
        self._readable = readable
        self._writable = writable
        self._task = task
        self._senders: dict[int, str] = {}
        self._opened: dict[str, set[int]] = {}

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
            tool(*MAIL_SEND)(guarded(self._send)),
            tool(*MAIL_COMPOSE)(guarded(self._compose)),
            tool(*MAIL_DRAFTS)(guarded(self._drafts)),
            tool(*MAIL_DISCARD)(guarded(self._discard)),
            tool(*MAIL_REPLY_SEND)(guarded(self._reply_send)),
            tool(*MAIL_FORWARD)(guarded(self._forward)),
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
            path, self._writable, "Attachments are saved into the task's write folders"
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
            return await self._delete(args)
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
                args["path"], self._readable, "Mailbox imports come from the task's readable "
                "folders"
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

        async def run() -> str:
            return await self._sender.trash(
                header.message_id, header.account, header.mailbox
            )

        return self._staged(readback, run)

    async def _mailbox_delete(self, args: dict[str, Any]) -> dict[str, Any]:
        account = args["account"]
        name = args["name"]
        readback = f"Delete the mailbox {name} in the account {account}."

        async def run() -> str:
            return await self._sender.delete_mailbox(account, name)

        return self._staged(readback, run)

    async def _send(self, args: dict[str, Any]) -> dict[str, Any]:
        if "draft_id" in args:
            return await self._send_draft(args["draft_id"])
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
            f"{_names([Path(path).name for path in attachments])}."
        )

        async def run() -> str:
            return await self._sender.send(
                to,
                cc,
                bcc,
                args["subject"],
                args["body"],
                sender=sender,
                attachments=attachments,
                signature=args.get("signature", ""),
            )

        return self._staged(readback, run)

    async def _send_draft(self, draft_id: int) -> dict[str, Any]:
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

        async def run() -> str:
            return await self._sender.send_draft(draft_id)

        return self._staged(readback, run)

    async def _attachments(self, paths: list[str]) -> list[str]:
        return [await self._attachment(path) for path in paths]

    async def _attachment(self, path: str) -> str:
        real = await _real(
            path, self._readable, "Mail attachments come from the task's readable folders"
        )
        if not os.path.isfile(real):
            raise ValueError(f"Mail attaches single files; {path} is a folder or missing.")
        return real

    async def _compose(self, args: dict[str, Any]) -> dict[str, Any]:
        attachments = await self._attachments(args.get("attachments") or [])
        save = args.get("save", False)
        if "draft_id" in args:
            return await self._edit_draft(args["draft_id"], args, attachments, save)
        if "reply_to" in args:
            draft_id, line = await self._editor.reply_draft(
                args["reply_to"],
                _account(args),
                _mailbox(args),
                args.get("reply_all", False),
                save,
            )
        elif "forward_of" in args:
            draft_id, line = await self._editor.forward_draft(
                args["forward_of"], _account(args), _mailbox(args), args.get("to") or [], save
            )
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
                save=save,
            )
        self._opened.setdefault(self._task(), set()).add(draft_id)
        return text(line)

    async def _edit_draft(
        self, draft_id: int, args: dict[str, Any], attachments: list[str], save: bool
    ) -> dict[str, Any]:
        fields = {key: args[key] for key in DRAFT_FIELDS if key in args}

        async def run() -> str:
            return await self._editor.edit_draft(draft_id, fields, attachments, save)

        if draft_id in self._opened.get(self._task(), set()):
            return text(await run())
        draft = await self._editor.draft(draft_id)
        changes = [f"{key} to {value}" for key, value in fields.items()]
        changes += [f"attach {Path(path).name}" for path in attachments]
        if save:
            changes.append("save it in Drafts")
        readback = (
            f"Change the open draft draft:{draft_id} «{draft['subject']}» to "
            f"{_names(draft['to'])}: {'; '.join(changes) or 'no change'}."
        )
        return self._staged(readback, run)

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
        readback = f"Discard the unsaved draft {_draft_line(draft)}."

        async def run() -> str:
            return await self._editor.discard(draft_id)

        return self._staged(readback, run)

    async def _reply_send(self, args: dict[str, Any]) -> dict[str, Any]:
        original = await self._reader.original(args["message_id"], _account(args), _mailbox(args))
        own = await self._reader.addresses()
        to, cc = original.reply_recipients(args.get("reply_all", False), own)
        subject = original.reply_subject()
        sender = original.account_address
        whole = original.reply_text(args["body"])
        readback = (
            f"Reply from {sender or 'the default account'} to {_names(to)}; cc {_names(cc)}; "
            f"subject «{subject}»; body «{args['body']}», then the quoted original from "
            f"{original.sender}, {original.date}; attachments none."
        )

        async def run() -> str:
            return await self._sender.reply(
                original.message_id,
                original.account,
                original.mailbox,
                whole,
                args.get("reply_all", False),
            )

        return self._staged(readback, run)

    async def _forward(self, args: dict[str, Any]) -> dict[str, Any]:
        if not args.get("redirect", False):
            return await self._forward_new(args)
        header = await self._header(args)
        sender = header.received_by or "the account that received it"
        readback = (
            f"Redirect from {sender} to {_names(args['to'])} «{header.subject}» from "
            f"{header.sender}; the message keeps its original sender."
        )

        async def redirect() -> str:
            return await self._sender.redirect(
                header.message_id, header.account, header.mailbox, args["to"]
            )

        return self._staged(readback, redirect)

    async def _forward_new(self, args: dict[str, Any]) -> dict[str, Any]:
        original = await self._reader.original(args["message_id"], _account(args), _mailbox(args))
        body = args.get("body", "")
        to = args["to"]
        subject = original.forward_subject()
        sender = original.account_address
        whole = original.forward_text(body)
        readback = (
            f"Forward from {sender or 'the default account'} to {_names(to)}; subject "
            f"«{subject}»; body «{body}», then the forwarded message from {original.sender}, "
            f"{original.date}; attachments {_names(original.attachments)}."
        )

        async def run() -> str:
            folder = tempfile.mkdtemp(prefix="jarvis-forward-")
            try:
                files = await self._editor.save_attachments(
                    original.message_id, original.account, original.mailbox, folder
                )
                return await self._sender.forward(
                    original.message_id, original.account, original.mailbox, to, whole, files
                )
            finally:
                shutil.rmtree(folder)

        return self._staged(readback, run)

    async def _header(self, args: dict[str, Any]) -> MailHeader:
        return await self._reader.header(
            str(args["message_id"]), _account(args), _mailbox(args)
        )

    def _staged(self, readback: str, run: Callable[[], Awaitable[str]]) -> dict[str, Any]:
        action_id = self._stage(readback, run)
        return text(STAGED.format(id=action_id, owner=self._owner, readback=readback))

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
