"""Mail: messages, drafts, mailboxes and settings."""

from jarvis.mac.app import App
from jarvis.mac.context import MacContext
from jarvis.tools import Tool

NAME = "Mail"
BUNDLE = "com.apple.mail"
ORDER = (
    "mail_accounts",
    "mail_mailboxes",
    "mail_list",
    "mail_unread",
    "mail_search",
    "mail_thread",
    "mail_read",
    "mail_mark",
    "mail_move",
    "mail_copy",
    "mail_check",
    "mail_mailbox_add",
    "mail_delete",
    "mail_mailbox_delete",
    "mail_send",
    "mail_draft_open",
    "mail_draft_text",
    "mail_draft_save",
    "mail_draft_discard",
    "mail_drafts",
    "mail_draft_delete",
    "mail_redirect",
    "mail_settings",
)
"""The order the server lists the Mail tools in; a tool it leaves out comes last."""


def _tools(context: MacContext) -> list[Tool]:
    from jarvis.mac.mail.draft_tools import DraftTools
    from jarvis.mac.mail.mail_app import MailApp
    from jarvis.mac.mail.mail_drafts import MailDrafts
    from jarvis.mac.mail.mail_mailboxes import MailMailboxes
    from jarvis.mac.mail.mail_messages import MailMessages
    from jarvis.mac.mail.mail_settings import MailSettings
    from jarvis.mac.mail.mailbox_tools import MailboxTools
    from jarvis.mac.mail.message_tools import MessageTools
    from jarvis.mac.mail.settings_tools import SettingsTools

    app = MailApp(context.app(NAME, BUNDLE))
    messages = MailMessages(app)
    mailboxes = MailMailboxes(app)
    context.mail_addresses = mailboxes.addresses
    tools = [
        *MessageTools(messages, context.approval, context.local, context.writable).tools(),
        *DraftTools(
            MailDrafts(app),
            messages,
            context.typer,
            context.approval,
            context.local,
            context.readable,
        ).tools(),
        *MailboxTools(mailboxes, context.readable).tools(),
        *SettingsTools(MailSettings(app), messages).tools(),
    ]
    return sorted(
        tools, key=lambda tool: ORDER.index(tool.name) if tool.name in ORDER else len(ORDER)
    )


MAIL = App(
    switch="mail",
    line="Mail: accounts, mailboxes, listing messages and threads, unread mail, reading, "
    "marking, moving, copying and deleting messages, mailboxes, drafts, send, redirect, and its "
    "settings: rules, signatures, accounts, LDAP servers and preferences.",
    look_line="Mail: accounts, mailboxes, listing and searching messages and threads, unread "
    "mail, reading, checking for new mail and listing drafts.",
    tools=_tools,
    automation=(NAME,),
    windows={NAME: BUNDLE},
)
