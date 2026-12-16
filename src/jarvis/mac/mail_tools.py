"""The Mail tools of the workers."""

import os
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from claude_agent_sdk import SdkMcpTool, tool

from jarvis.mac.mail_app import BUNDLE as MAIL_BUNDLE
from jarvis.mac.mail_editor import BACKGROUND_COLORS, MailEditor, opened_line
from jarvis.mac.mail_header import MailHeader
from jarvis.mac.mail_lister import MailLister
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

DRAFT = {
    "type": "integer",
    "description": "The number after `draft:` that `mail_drafts` wrote.",
}
DRAFT_SUBJECT = {
    "type": "string",
    "description": "The draft's subject, as `mail_drafts` wrote it.",
}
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

MAIL_MAILBOXES = (
    "mail_mailboxes",
    "Lists Mail's mailboxes with their message and unread counts: the All mailboxes, On My "
    "Mac, and every account's mailboxes.\n"
    "\n"
    "- One mailbox per line: `account/name`, or the All name alone, then the message count and "
    "the unread count.\n"
    "- `mail_list` reads a mailbox: All Inboxes, All Sent, All Junk, All Bins and All Drafts are "
    "`inbox`, `sent`, `junk`, `trash` and `drafts` with no account.",
    EMPTY_SCHEMA,
    READ_ONLY,
)

MAIL_LIST = (
    "mail_list",
    "Lists one mailbox's messages, newest first, a page at a time.\n"
    "\n"
    "- The first line names the range and the total: `messages 1-20 of 14,479`.\n"
    "- One message per line: `id:<message id>`, then the mailbox and arrival time, the sender "
    "and the subject; `[unread]` and `[flagged]` mark the states.\n"
    "- `mailbox` and `account` name the mailbox; the unified inbox when both are left out. "
    "`mail_mailboxes` lists the mailboxes and their names.\n"
    "- `n` is how many to list: 20 by default, at most 200. `offset` skips that many of the "
    "newest messages.\n"
    "- `unread_only` and `flagged_only` keep only those messages.\n"
    "- To find an email, list the Sent mailbox, or the mailbox it would be filed in: that is the "
    "default way to find one. `mail_search` is for when the box is unknown.",
    {
        "type": "object",
        "properties": {
            "n": N,
            "offset": {
                "type": "integer",
                "minimum": 0,
                "default": 0,
                "description": "How many of the newest messages to skip; 0 by default.",
            },
            "account": ACCOUNT,
            "mailbox": MAILBOX,
            "unread_only": {"type": "boolean", "description": "True lists unread messages only."},
            "flagged_only": {"type": "boolean", "description": "True lists flagged messages only."},
        },
    },
    READ_ONLY,
)

MAIL_THREAD = (
    "mail_thread",
    "Lists the messages of one message's thread, oldest first.\n"
    "\n"
    "- One message per line: `id:<message id>`, then the mailbox and arrival time, the sender "
    "and the subject. `inbox` is All Inboxes and `sent` is All Sent.\n"
    "- A message joins the thread by its Message-ID, In-Reply-To and References headers. The "
    "newest 50 messages of All Inboxes and All Sent whose subject, without Re: and Fwd:, "
    "matches the thread's are checked.\n"
    "- A checked message whose headers fail to read is skipped, and the reply counts the "
    "skipped messages.\n"
    "- `message_id` is the number after `id:` that a mail list wrote; `account` and `mailbox` "
    "name the mailbox it sits in.",
    {
        "type": "object",
        "properties": {"message_id": MESSAGE_ID, "account": ACCOUNT, "mailbox": MAILBOX},
        "required": ["message_id"],
    },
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
        "- Search is for when the box is unknown; a known box is listed with `mail_list`.\n"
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
    "Sends an open draft in the owner's name.\n"
    "\n"
    "- To send a new email, open a draft with `mail_draft_open`, add the text with "
    "`mail_draft_text`, then send that draft.\n"
    "- `draft` is the draft's number after `draft:` and `subject` its subject, both as "
    "`mail_drafts` wrote them.\n"
    "- The first call, without `confirm`, returns the preview and a one-time code; the "
    "preview names the sender account, every recipient, the subject, the whole body and the "
    "attachment count.\n"
    "- The preview names the saved copy as `saved copy id:<message id>`.\n"
    "- A second call with the same arguments, `previous` set to that saved copy id and "
    "`confirm` set to the code sends the draft as it stands.\n"
    "- After a declined send, `mail_draft_discard` takes that saved copy id as `message_id`.",
    {
        "type": "object",
        "properties": {
            "subject": {
                "type": "string",
                "description": "The open draft's subject, as `mail_drafts` wrote it.",
            },
            "draft": DRAFT,
            "previous": {
                "type": "integer",
                "description": "The saved copy id the preview named, passed with `confirm`.",
            },
            "confirm": CONFIRM,
        },
    },
)

MAIL_DRAFT_OPEN = (
    "mail_draft_open",
    "Opens a new message, or Mail's reply or forward of a message, in a Mail window in front "
    "and returns a line naming its `draft:` number.\n"
    "\n"
    "- A new message takes `to`, `cc`, `bcc`, `subject` (required), `from`, `signature` and "
    "`attachments`, absolute paths of files inside the readable folders; `mail_draft_text` "
    "writes its body.\n"
    "- `reply_to`, a message's id with its `account` and `mailbox`, opens Mail's reply with the "
    "original quoted; `reply_all` answers every recipient.\n"
    "- `forward_of`, a message's id, opens Mail's forward to the `to` recipients.",
    {
        "type": "object",
        "properties": {
            "to": TO,
            "cc": CC,
            "bcc": BCC,
            "subject": {"type": "string", "description": "The subject line."},
            "from": {
                "type": "string",
                "description": "An account address to write from, the default account when left "
                "out.",
            },
            "attachments": ATTACHMENTS,
            "signature": {
                "type": "string",
                "description": "A signature's name as Mail holds it.",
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

MAIL_DRAFT_TEXT = (
    "mail_draft_text",
    "Pastes text at the caret of an open draft's body in the Mail window in front and returns a "
    "line naming the draft.\n"
    "\n"
    "- `draft` and `subject` name the draft as `mail_drafts` wrote them.\n"
    "- The text lands at the caret: above Mail's quote in a reply or forward, in the empty body "
    "of a new message.\n"
    "- The draft stays open and unsaved until `mail_draft_save`.",
    {
        "type": "object",
        "properties": {
            "draft": DRAFT,
            "subject": DRAFT_SUBJECT,
            "body": {"type": "string", "description": "The text to paste."},
        },
        "required": ["draft", "subject", "body"],
    },
)

MAIL_DRAFT_SAVE = (
    "mail_draft_save",
    "Saves an open draft in Drafts, closes its window and returns a line naming the saved "
    "copy's id.\n"
    "\n"
    "- `draft` and `subject` name the draft as `mail_drafts` wrote them.\n"
    "- `mail_drafts` lists the saved copy under its `id:`.",
    {
        "type": "object",
        "properties": {"draft": DRAFT, "subject": DRAFT_SUBJECT},
        "required": ["draft", "subject"],
    },
)

MAIL_DRAFT_DISCARD = (
    "mail_draft_discard",
    "Closes an open draft without saving it and returns a line naming it.\n"
    "\n"
    "- `draft` and `subject` name the draft as `mail_drafts` wrote them.\n"
    "- `message_id`, the `id:` of a saved copy of that draft, is deleted with it; after a declined "
    "`mail_send`, it is the saved copy id its preview named.",
    {
        "type": "object",
        "properties": {
            "draft": DRAFT,
            "subject": DRAFT_SUBJECT,
            "message_id": {
                "type": "integer",
                "description": "The saved copy's id, the number after `id:`.",
            },
        },
        "required": ["draft", "subject"],
    },
)

MAIL_DRAFTS = (
    "mail_drafts",
    "Lists the open drafts and the drafts saved in Drafts, one line each.\n"
    "\n"
    "- An open draft reads `draft:<number>`, its subject, its recipients and the start of its "
    "body.\n"
    "- A saved draft reads `id:<message id>`, its account, its date, its subject and its "
    "recipients.",
    EMPTY_SCHEMA,
    READ_ONLY,
)

MAIL_DRAFT_DELETE = (
    "mail_draft_delete",
    "Deletes one saved draft from Drafts by its message id and returns a line naming it.\n"
    "\n"
    "- `message_id` is the number after `id:` that `mail_drafts` wrote.",
    {
        "type": "object",
        "properties": {"message_id": MESSAGE_ID},
        "required": ["message_id"],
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
    "- `mail_draft_open` opens a reply or a forward as a draft.",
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

    Reading tools return one message per line, `id:<message id>` first. `mail_list` and
    `mail_mailboxes` list through the lister, and `mail_thread` lists a thread through it.
    `mail_read` heads the body with the sender the last listing gave. Acting tools call the
    reader, the editor or the sender with the arguments they take; `mail_copy` copies one message
    into another mailbox.
    Drafts are opened, written, saved or discarded through six tools: `mail_draft_open` opens a
    new message, a reply or a forward in a Mail window in front; `mail_draft_text` pastes text at
    the caret of any draft through `TextTyper`, the one path every draft takes; `mail_draft_save`
    saves a draft in Drafts and closes it; `mail_draft_discard` closes one unsaved; `mail_drafts`
    lists the open and the saved drafts; `mail_draft_delete` deletes a saved draft by id. An open
    draft is addressed by its `draft:` number and its subject, a saved one by its `id:`.
    `mail_delete` and `mail_mailbox_delete` run at once. The sending tools, `mail_send` and
    `mail_redirect`, read the message's header, pass `approval` a preview naming the
    sender account, the recipients, the subject, the body and the attachments: a call without
    `confirm` answers the preview and a one-time code, and a call with the code sends. They
    log one INFO line when the send is submitted and one with its outcome, the body
    left out. `mail_send` with `draft` and `subject` previews the open draft with its own sender,
    recipients, subject, body and attachment count; a body Mail reads as empty, as in reply and
    forward windows, previews as the window's text with Mail's quoted original.
    `mail_draft_open` attaches each file at its real path once `readable` accepts it, and
    `mail_mailbox_add` imports a mailbox the same way. `mail_read` saves attachments into a folder
    once `writable` accepts the folder's real path, the write rules of the file tools.
    `JUDGED` names the tools the permission classifier judges under `claude.permissions: auto`.
    """

    SUMMARY = (
        "Mail: accounts, mailboxes, listing messages and threads, unread mail, reading, marking, "
        "moving, copying and deleting messages, mailboxes, drafts, send, redirect, and its "
        "settings: rules, "
        "signatures, accounts, LDAP servers and preferences."
    )
    JUDGED: frozenset[str] = frozenset(
        {
            "mail_send",
            "mail_redirect",
            "mail_delete",
            "mail_mailbox_delete",
            "mail_draft_discard",
            "mail_draft_delete",
        }
    )

    def __init__(
        self,
        reader: MailReader,
        lister: MailLister,
        editor: MailEditor,
        sender: MailSender,
        typer: TextTyper,
        approval: SendApproval,
        local: Callable[[float], datetime],
        readable: Callable[[str], Awaitable[str | None]],
        writable: Callable[[str], Awaitable[str | None]],
    ):
        self._reader = reader
        self._lister = lister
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
            tool(*MAIL_MAILBOXES)(guarded(self._mailboxes)),
            tool(*MAIL_LIST)(guarded(self._list)),
            tool(*MAIL_UNREAD)(guarded(self._unread)),
            tool(*mail_search(self._reader.search_days))(guarded(self._search)),
            tool(*MAIL_THREAD)(guarded(self._thread)),
            tool(*MAIL_READ)(guarded(self._read)),
            tool(*MAIL_MARK)(guarded(self._mark)),
            tool(*MAIL_MOVE)(guarded(self._move)),
            tool(*MAIL_COPY)(guarded(self._copy)),
            tool(*MAIL_CHECK)(guarded(self._check)),
            tool(*MAIL_MAILBOX_ADD)(guarded(self._mailbox_add)),
            tool(*MAIL_DELETE)(guarded(self._delete)),
            tool(*MAIL_MAILBOX_DELETE)(guarded(self._mailbox_delete)),
            tool(*MAIL_SEND, annotations=MARK)(guarded(self._send)),
            tool(*MAIL_DRAFT_OPEN)(guarded(self._draft_open)),
            tool(*MAIL_DRAFT_TEXT)(guarded(self._draft_text)),
            tool(*MAIL_DRAFT_SAVE)(guarded(self._draft_save)),
            tool(*MAIL_DRAFT_DISCARD)(guarded(self._draft_discard)),
            tool(*MAIL_DRAFTS)(guarded(self._drafts)),
            tool(*MAIL_DRAFT_DELETE)(guarded(self._draft_delete)),
            tool(*MAIL_REDIRECT, annotations=MARK)(guarded(self._redirect)),
        ]

    async def _accounts(self, args: dict[str, Any]) -> dict[str, Any]:
        accounts = await self._reader.accounts()
        if not accounts:
            return text("No Mail account.")
        signatures = await self._reader.signatures()
        lines = [*map(_account_line, accounts), f"Signatures: {_names(signatures)}"]
        return text("\n".join(lines))

    async def _mailboxes(self, args: dict[str, Any]) -> dict[str, Any]:
        boxes = await self._lister.mailboxes()
        return text("\n".join(map(_mailbox_line, boxes)))

    async def _list(self, args: dict[str, Any]) -> dict[str, Any]:
        n = _count(args)
        offset = args.get("offset", 0)
        if not 1 <= n <= 200:
            raise ValueError("mail_list takes n from 1 to 200.")
        total, headers = await self._lister.messages(
            n,
            offset,
            _account(args),
            _mailbox(args),
            args.get("unread_only", False),
            args.get("flagged_only", False),
        )
        self._remember(headers)
        if not headers:
            return text(f"No message from offset {offset}; {total:,} match.")
        first, last = offset + 1, offset + len(headers)
        range_line = f"messages {first}-{last} of {total:,}"
        return text("\n".join([range_line, *map(self._list_line, headers)]))

    async def _thread(self, args: dict[str, Any]) -> dict[str, Any]:
        headers, skipped = await self._lister.thread(
            args["message_id"], _account(args), _mailbox(args)
        )
        self._remember(headers)
        lines = list(map(self._line, headers))
        if skipped:
            lines.append(
                f"Skipped {skipped} {'message' if skipped == 1 else 'messages'} whose headers "
                "failed to read."
            )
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
        account, mailbox = self._locate(args)
        folder = ""
        if args.get("save_attachments_to"):
            folder = await self._folder(args["save_attachments_to"])
        body = await self._reader.read(
            args["message_id"],
            account,
            mailbox,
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
                args["message_id"], account, mailbox, folder
            )
            lines.append(f"[Saved: {_names(saved)}]")
        return text("\n".join(lines))

    def _locate(self, args: dict[str, Any]) -> tuple[str, str]:
        if "account" in args or "mailbox" in args:
            return _account(args), _mailbox(args)
        return self._lister.places.get(args["message_id"], ("", "inbox"))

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
        return text(
            await logged(
                "delete",
                f"message:{header.message_id}",
                lambda: self._sender.trash(header.message_id, header.account, header.mailbox),
            )
        )

    async def _mailbox_delete(self, args: dict[str, Any]) -> dict[str, Any]:
        account = args["account"]
        name = args["name"]
        return text(
            await logged("mailbox delete", "", lambda: self._sender.delete_mailbox(account, name))
        )

    async def _send(self, args: dict[str, Any]) -> dict[str, Any]:
        if "draft" not in args:
            return text("mail_send takes draft and subject, the open draft to send.")
        return await self._send_draft(args["draft"], args)

    async def _send_draft(self, draft: int, args: dict[str, Any]) -> dict[str, Any]:
        if "subject" not in args:
            return text("mail_send takes subject with draft, the subject of the open draft.")
        info = await self._editor.draft(draft, args["subject"], args.get("previous"))
        body = info["body"].strip()
        body = (
            f"body «{body}»"
            if body
            else "the text is whatever the draft window shows, with Mail's quoted original"
        )
        readback = (
            f"Send the open draft draft:{draft} from {info['sender'] or 'the default account'} "
            f"to {_names(info['to'])}; cc {_names(info['cc'])}; "
            f"bcc {_names(info['bcc'])}; subject «{info['subject']}»; {body}; "
            f"{info['attachments']} attached files."
        )

        async def run() -> str:
            return await logged(
                "draft send",
                f"draft:{draft}",
                lambda: self._sender.send_draft(draft, args["subject"]),
            )

        reply = await self._approval.send(
            "mail_send",
            args,
            readback,
            run,
            changed="The draft changed since the read-back; ask again.",
        )
        if "confirm" in args:
            return reply
        copy = f"\nSaved copy id:{info['id']}; pass it as `previous` on the confirm call."
        first = reply["content"][0]
        return {**reply, "content": [{**first, "text": first["text"] + copy}]}

    async def _attachments(self, paths: list[str]) -> list[str]:
        return [await self._attachment(path) for path in paths]

    async def _attachment(self, path: str) -> str:
        real = await _real(
            path, self._readable, "Mail attachments come from the readable folders"
        )
        if not os.path.isfile(real):
            raise ValueError(f"Mail attaches single files; {path} is a folder or missing.")
        return real

    async def _draft_open(self, args: dict[str, Any]) -> dict[str, Any]:
        if "reply_to" in args:
            line = await self._editor.open_reply(
                args["reply_to"], _account(args), _mailbox(args), args.get("reply_all", False)
            )
        elif "forward_of" in args:
            line = await self._editor.open_forward(
                args["forward_of"], _account(args), _mailbox(args), args.get("to") or []
            )
        else:
            subject = args.get("subject", "")
            if not subject:
                return text("mail_draft_open takes subject for a new message.")
            attachments = await self._attachments(args.get("attachments") or [])
            draft = await self._editor.open_draft(
                args.get("to") or [],
                args.get("cc") or [],
                args.get("bcc") or [],
                subject,
                sender=args.get("from", ""),
                attachments=attachments,
                signature=args.get("signature", ""),
            )
            line = opened_line(draft, subject)
        return text(line)

    async def _draft_text(self, args: dict[str, Any]) -> dict[str, Any]:
        draft, subject = args["draft"], args["subject"]
        result = await self._paste(draft, subject, args["body"])
        return text(f"Draft draft:{draft} «{subject}»: {result}")

    async def _paste(self, draft: int, subject: str, body: str) -> str:
        await self._editor.check_draft(draft, subject)
        await self._editor.focus_body(subject)
        return await self._typer.put(body, MAIL_BUNDLE)

    async def _draft_save(self, args: dict[str, Any]) -> dict[str, Any]:
        return text(
            await logged(
                "draft save",
                f"draft:{args['draft']}",
                lambda: self._editor.save_draft(args["draft"], args["subject"]),
            )
        )

    async def _draft_discard(self, args: dict[str, Any]) -> dict[str, Any]:
        return text(
            await logged(
                "discard",
                f"draft:{args['draft']}",
                lambda: self._editor.discard_draft(
                    args["draft"], args["subject"], args.get("message_id")
                ),
            )
        )

    async def _drafts(self, args: dict[str, Any]) -> dict[str, Any]:
        listing = await self._editor.drafts()
        lines = [
            *map(_open_draft_line, listing["open"]),
            *(self._saved_draft_line(draft) for draft in listing["saved"]),
        ]
        if not lines:
            return text("No draft is open in Mail or saved in Drafts.")
        return text("\n".join(lines))

    async def _draft_delete(self, args: dict[str, Any]) -> dict[str, Any]:
        message_id = args["message_id"]
        return text(
            await logged(
                "draft delete",
                f"message:{message_id}",
                lambda: self._editor.delete_draft(message_id),
            )
        )

    async def _redirect(self, args: dict[str, Any]) -> dict[str, Any]:
        header = await self._header(args)
        sender = header.received_by or "the account that received it"
        readback = (
            f"Redirect from {sender} to {_names(args['to'])} «{header.subject}» from "
            f"{header.sender}; the message keeps its original sender."
        )
        async def run() -> str:
            return await logged(
                "redirect",
                f"message:{header.message_id}",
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

    def _saved_draft_line(self, draft: dict[str, Any]) -> str:
        moment = self._local(draft["date"])
        return (
            f"id:{draft['id']} {draft['account']}/Drafts {moment:%a %d %b %H:%M} "
            f"«{draft['subject']}» to {_names(draft['to'])}"
        )

    def _line(self, header: MailHeader) -> str:
        where = (
            f"{header.account}/{header.mailbox}" if header.account else header.mailbox
        )
        moment = self._local(header.received_ts)
        return (
            f"id:{header.message_id} {where} {moment:%a %d %b %H:%M} "
            f"from {header.sender}: {header.subject}"
        )

    def _list_line(self, header: MailHeader) -> str:
        states = (("unread", not header.read), ("flagged", header.flagged))
        marks = "".join(f" [{mark}]" for mark, on in states if on)
        return self._line(header) + marks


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


def _open_draft_line(draft: dict[str, Any]) -> str:
    begins = " ".join(draft["body"].split())[:80]
    return (
        f"draft:{draft['draft']} «{draft['subject']}» to {_names(draft['to'])}; "
        f"begins «{begins}»"
    )


def _mailbox_line(box: dict) -> str:
    name = f"{box['account']}/{box['name']}" if box["account"] else box["name"]
    return f"{name}: {box['unread']:,} unread"


def _account_line(account: dict) -> str:
    addresses = ", ".join(account["emailAddresses"])
    boxes = ", ".join(
        f"{box['name']} ({box['unreadCount']} unread)" for box in account["mailboxes"]
    )
    return f"{account['name']}: {addresses}; mailboxes {boxes}"
