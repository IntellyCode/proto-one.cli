"""The `mail_settings` tool."""

from collections.abc import Awaitable, Callable
from typing import Any

from jarvis.mac.mail.mail_log import logged
from jarvis.mac.mail.mail_messages import TRASH_NAMES, MailMessages
from jarvis.mac.mail.mail_settings import (
    ACCOUNT_PROPS,
    CONDITION_KEYS,
    LDAP_PROPS,
    PREF_PROPS,
    RULE_PROPS,
    MailSettings,
)
from jarvis.mac.mail.settings_args import REQUIRED, Settings
from jarvis.tools import Act, Tool

OUTWARD = ("forward_message", "redirect_message", "reply_text", "delete_message")
GATED_ACCOUNT = (
    "enabled",
    "email_addresses",
    "delivery_account",
    "empty_trash_frequency",
    "empty_trash_on_quit",
    "move_deleted_messages_to_trash",
    "store_deleted_messages_on_server",
    "delayed_message_deletion_interval",
    "delete_mail_on_server",
    "delete_messages_when_moved_from_inbox",
)


class SettingsTools:
    """The `mail_settings` tool: Mail's rules, signatures, accounts, LDAP servers and prefs.

    Every op runs at once through `MailSettings`. The add, change or run of a rule whose result
    forwards, redirects, replies, deletes or moves mail into a mailbox named in `TRASH_NAMES`, a
    rule, signature or LDAP server delete, and an account change to a property of
    `GATED_ACCOUNT` log a line naming the change and one with its outcome.
    """

    def __init__(self, settings: MailSettings, messages: MailMessages):
        self._settings = settings
        self._messages = messages

    def tools(self) -> list[Tool]:
        """Returns a fresh list holding the `mail_settings` tool."""
        return [
            Tool(
                "mail_settings",
                "Reads and changes Mail's configuration: rules, signatures, account options, LDAP "
                "servers "
                "and preferences.\n"
                "\n"
                "- `op` picks the action.\n"
                "- `rules` lists every rule with its conditions and actions; `rule_add` creates "
                "the rule "
                "`name` from `conditions` and `props`; `rule_edit` changes the rule `name`, "
                "`conditions` "
                "replacing all of its conditions; `rule_delete` removes it; `apply_rule` runs it "
                "now on "
                "`message_ids` in `account` and `mailbox`.\n"
                "- `signatures` lists each signature with its text; `signature_add` and "
                "`signature_edit` "
                "take `name` and `props` {name, content}; `signature_delete` removes one.\n"
                "- `account` reads the account `name`, and with `props` changes it.\n"
                "- `ldap` lists the LDAP servers, and with `name` and `props` changes one; "
                "`ldap_add` "
                "creates one; `ldap_delete` removes one.\n"
                "- `prefs` reads Mail's preferences with the primary address, the outbox and the "
                "background activity count, and with `props` changes them.\n"
                "- A rule that forwards, redirects, replies, deletes or moves mail to a trash "
                "mailbox acts "
                "in the owner's name on every match.\n"
                f"- Rule props: {', '.join(RULE_PROPS)}; `move_message` and `copy_message` name a "
                "mailbox "
                "as 'account/mailbox', `color_message` is blue, gray, green, orange, purple, red, "
                "yellow "
                "or none.\n"
                f"- A condition holds {', '.join(CONDITION_KEYS)}, in Mail's words: `rule_type` "
                "such as "
                "'from header', 'subject header', 'to or cc header', 'any recipient', 'message "
                "content', "
                "'header key' (with `header`), 'account'; `qualifier` such as 'does contain "
                "value', 'does "
                "not contain value', 'begins with value', 'ends with value', 'equal to value'.\n"
                f"- Account props: {', '.join(ACCOUNT_PROPS)}; `message_caching` is 'all messages "
                "but "
                "omit attachments' or 'all messages and their attachments'.\n"
                f"- LDAP props: {', '.join(LDAP_PROPS)}; `scope` is base, one level or subtree.\n"
                f"- Preference props: {', '.join(PREF_PROPS)}; `default_message_format` is 'plain "
                "format' "
                "or 'rich format'.",
                Settings,
                Act.JUDGED,
                self._run,
            )
        ]

    async def _run(self, args: Settings) -> str:
        op, name, props = args.op, args.name, args.props
        missing = [key for key in REQUIRED[op] if key not in args.model_fields_set]
        if missing:
            return f"{op} takes {', '.join(missing)}."
        if op == "rules":
            rules = await self._settings.items("rule")
            return "\n".join(map(_rule_line, rules)) or "Mail holds no rule."
        if op in ("rule_add", "rule_edit"):
            return await self._save_rule(op, name, props, args.conditions)
        if op == "rule_delete":
            return await self._logged(lambda: self._settings.delete("rule", name))
        if op == "apply_rule":
            return await self._apply_rule(args)
        if op == "signatures":
            signatures = await self._settings.items("signature")
            lines = [f"«{item['name']}»: {item['content']}" for item in signatures]
            return "\n".join(lines) or "Mail holds no signature."
        if op in ("signature_add", "signature_edit"):
            return await self._settings.save("signature", name, props, new=op == "signature_add")
        if op == "signature_delete":
            return await self._logged(lambda: self._settings.delete("signature", name))
        if op == "account":
            return await self._account(name, props)
        if op == "ldap_delete":
            return await self._logged(lambda: self._settings.delete("ldap", name))
        if op == "ldap_add" or (op == "ldap" and props):
            return await self._settings.save("ldap", name, props, new=op == "ldap_add")
        if op == "ldap":
            servers = await self._settings.items("ldap")
            return "\n".join(map(_props_line, servers)) or "Mail holds no LDAP server."
        if props:
            return await self._settings.save("prefs", "", props)
        return _props_line(await self._settings.read("prefs"))

    async def _save_rule(
        self,
        op: str,
        name: str,
        props: dict[str, Any],
        conditions: list[dict[str, str]] | None,
    ) -> str:
        new = op == "rule_add"
        rule = {"name": name, "conditions": conditions or []}
        if not new:
            rule = _find(await self._settings.items("rule"), name)
            if conditions is not None:
                rule["conditions"] = conditions
        rule |= props

        async def run() -> str:
            return await self._settings.save("rule", name, props, conditions, new)

        if not _outward(rule):
            return await run()
        return await self._logged(run)

    async def _apply_rule(self, args: Settings) -> str:
        name = args.name
        rule = _find(await self._settings.items("rule"), name)
        messages = [(*self._messages.find(i, args), i) for i in args.message_ids]

        async def run() -> str:
            return await self._settings.apply_rule(name, messages)

        if not _outward(rule):
            return await run()
        return await self._logged(run)

    async def _account(self, name: str, props: dict[str, Any]) -> str:
        if not props:
            return _props_line(await self._settings.read("account", name))

        async def run() -> str:
            return await self._settings.save("account", name, props)

        if not any(key in GATED_ACCOUNT for key in props):
            return await run()
        return await self._logged(run)

    async def _logged(self, run: Callable[[], Awaitable[str]]) -> str:
        return await logged("settings change", "", run)


def _find(rules: list[dict[str, Any]], name: str) -> dict[str, Any]:
    for rule in rules:
        if rule["name"] == name:
            return rule
    raise ValueError(f"Mail holds no rule named {name}; mail_settings op rules lists them.")


def _outward(rule: dict[str, Any]) -> bool:
    target = (rule.get("move_message") or "").split("/")[-1].strip().lower()
    trashes = bool(rule.get("should_move_message")) and target in TRASH_NAMES
    return trashes or any(rule.get(key) for key in OUTWARD)


def _rule_line(rule: dict[str, Any]) -> str:
    joiner = " or " if rule.get("all_conditions_must_be_met") is False else " and "
    conditions = joiner.join(
        " ".join(
            part
            for part in (
                condition.get("rule_type", ""),
                condition.get("header", ""),
                condition.get("qualifier", ""),
                f"«{condition['expression']}»" if condition.get("expression") else "",
            )
            if part
        )
        for condition in rule["conditions"]
    )
    actions = [
        f"{key} {value}"
        for key, value in rule.items()
        if key not in ("name", "conditions", "enabled", "all_conditions_must_be_met")
        and value not in (None, False, "", "none")
    ]
    state = "" if rule.get("enabled", True) else " (off)"
    return (
        f"«{rule['name']}»{state}: when {conditions or 'any message arrives'}, "
        f"{', '.join(actions) or 'no action'}."
    )


def _props_line(props: dict[str, Any]) -> str:
    return "; ".join(f"{key} {value}" for key, value in props.items())
