"""The `mail_settings` tool of the workers."""

from collections.abc import Awaitable, Callable
from typing import Any

from claude_agent_sdk import SdkMcpTool, tool

from jarvis.mac.mail_editor import TRASH_NAMES
from jarvis.mac.mail_log import logged
from jarvis.mac.mail_settings import (
    ACCOUNT_PROPS,
    CONDITION_KEYS,
    LDAP_PROPS,
    PREF_PROPS,
    RULE_PROPS,
    MailSettings,
)
from jarvis.mac.tool_reply import STAGED, guarded
from jarvis.sdk.tool_reply import text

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
REQUIRED = {
    "rules": (),
    "rule_add": ("name", "conditions"),
    "rule_edit": ("name",),
    "rule_delete": ("name",),
    "apply_rule": ("name", "message_ids"),
    "signatures": (),
    "signature_add": ("name", "props"),
    "signature_edit": ("name", "props"),
    "signature_delete": ("name",),
    "account": ("name",),
    "ldap": (),
    "ldap_add": ("name",),
    "ldap_delete": ("name",),
    "prefs": (),
}

MAIL_SETTINGS = (
    "mail_settings",
    "Reads and changes Mail's configuration: rules, signatures, account options, LDAP servers "
    "and preferences. `op` picks the action. `rules` lists every rule with its conditions and "
    "actions; `rule_add` creates the rule `name` from `conditions` and `props`; `rule_edit` "
    "changes the rule `name`, `conditions` replacing all of its conditions; `rule_delete` "
    "removes it; `apply_rule` runs it now on `message_ids` in `account` and `mailbox`. "
    "`signatures` lists each signature with its text; `signature_add` and `signature_edit` take "
    "`name` and `props` {name, content}; `signature_delete` removes one. `account` reads the "
    "account `name`, and with `props` changes it. `ldap` lists the LDAP servers, and with "
    "`name` and `props` changes one; `ldap_add` creates one; `ldap_delete` removes one. "
    "`prefs` reads Mail's preferences with the primary address, the outbox and the background "
    "activity count, and with `props` changes them. A rule that forwards, redirects, replies, "
    "deletes or moves mail to a trash mailbox acts in the owner's name on every match, so "
    "adding, changing, deleting or applying it, every signature and LDAP server delete, and "
    f"account changes of {', '.join(GATED_ACCOUNT)} stage and wait for "
    "the owner's yes; the call then returns an id and a read-back the gate reads to him. "
    f"Rule props: {', '.join(RULE_PROPS)}; `move_message` and `copy_message` name a mailbox "
    "as 'account/mailbox', `color_message` is blue, gray, green, orange, purple, red, yellow "
    f"or none. A condition holds {', '.join(CONDITION_KEYS)}, in Mail's words: `rule_type` "
    "such as 'from header', 'subject header', 'to or cc header', 'any recipient', 'message "
    "content', 'header key' (with `header`), 'account'; `qualifier` such as 'does contain "
    "value', 'does not contain value', 'begins with value', 'ends with value', 'equal to "
    f"value'. Account props: {', '.join(ACCOUNT_PROPS)}; `message_caching` is 'all messages "
    "but omit attachments' or 'all messages and their attachments'. LDAP props: "
    f"{', '.join(LDAP_PROPS)}; `scope` is base, one level or subtree. Preference props: "
    f"{', '.join(PREF_PROPS)}; `default_message_format` is 'plain format' or 'rich format'.",
    {
        "type": "object",
        "properties": {
            "op": {"type": "string", "enum": list(REQUIRED)},
            "name": {
                "type": "string",
                "description": "The rule's, signature's, account's or LDAP server's name.",
            },
            "props": {
                "type": "object",
                "description": "The properties to set, by the names the description lists.",
            },
            "conditions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {key: {"type": "string"} for key in CONDITION_KEYS},
                },
                "description": "The rule's conditions, each in Mail's words.",
            },
            "message_ids": {
                "type": "array",
                "items": {"type": "integer"},
                "description": "The messages apply_rule runs on, the numbers after `id:`.",
            },
            "account": {
                "type": "string",
                "description": "The account of the messages' mailbox; the unified inbox when "
                "left out.",
            },
            "mailbox": {
                "type": "string",
                "description": "The messages' mailbox; the inbox when left out.",
            },
        },
        "required": ["op"],
    },
)


class MailSettingsTools:
    """The `mail_settings` tool: Mail's rules, signatures, accounts, LDAP servers and prefs.

    Reads and plain changes run at once through `MailSettings`. A rule whose result forwards,
    redirects, replies, deletes or moves mail into a mailbox named in `TRASH_NAMES` stages its
    add, change or run with a read-back naming its conditions and those actions; a rule,
    signature or LDAP server delete and an account change to a property of `GATED_ACCOUNT`
    stage too. `stage(readback, run)` takes each such action, and
    the change runs on the owner's yes.
    """

    def __init__(
        self,
        settings: MailSettings,
        stage: Callable[[str, Callable[[], Awaitable[str]]], str],
        owner_label: str,
    ):
        self._settings = settings
        self._stage = stage
        self._owner = owner_label

    def tools(self) -> list[SdkMcpTool[Any]]:
        """Returns a fresh list holding the `mail_settings` tool."""
        return [tool(*MAIL_SETTINGS)(guarded(self._run))]

    async def _run(self, args: dict[str, Any]) -> dict[str, Any]:
        op = args["op"]
        missing = [key for key in REQUIRED[op] if key not in args]
        if missing:
            return text(f"{op} takes {', '.join(missing)}.")
        name = args.get("name", "")
        props = args.get("props", {})
        if op == "rules":
            rules = await self._settings.items("rule")
            return text("\n".join(map(_rule_line, rules)) or "Mail holds no rule.")
        if op in ("rule_add", "rule_edit"):
            return await self._save_rule(op, name, props, args.get("conditions"))
        if op == "rule_delete":
            return self._staged(
                f"Delete the Mail rule «{name}».", lambda: self._settings.delete("rule", name)
            )
        if op == "apply_rule":
            return await self._apply_rule(name, args)
        if op == "signatures":
            signatures = await self._settings.items("signature")
            lines = [f"«{item['name']}»: {item['content']}" for item in signatures]
            return text("\n".join(lines) or "Mail holds no signature.")
        if op in ("signature_add", "signature_edit"):
            return text(
                await self._settings.save("signature", name, props, new=op == "signature_add")
            )
        if op == "signature_delete":
            return self._staged(
                f"Delete the Mail signature «{name}».",
                lambda: self._settings.delete("signature", name),
            )
        if op == "account":
            return await self._account(name, props)
        if op == "ldap_delete":
            return self._staged(
                f"Delete the Mail LDAP server «{name}».",
                lambda: self._settings.delete("ldap", name),
            )
        if op == "ldap_add" or (op == "ldap" and props):
            return text(await self._settings.save("ldap", name, props, new=op == "ldap_add"))
        if op == "ldap":
            servers = await self._settings.items("ldap")
            return text("\n".join(map(_props_line, servers)) or "Mail holds no LDAP server.")
        if props:
            return text(await self._settings.save("prefs", "", props))
        return text(_props_line(await self._settings.read("prefs")))

    async def _save_rule(
        self,
        op: str,
        name: str,
        props: dict[str, Any],
        conditions: list[dict[str, str]] | None,
    ) -> dict[str, Any]:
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
            return text(await run())
        verb = "Add" if new else "Change"
        return self._staged(f"{verb} the Mail rule {_rule_line(rule)}", run)

    async def _apply_rule(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        rule = _find(await self._settings.items("rule"), name)
        ids = args["message_ids"]

        async def run() -> str:
            return await self._settings.apply_rule(
                name, ids, args.get("account", ""), args.get("mailbox", "inbox")
            )

        if not _outward(rule):
            return text(await run())
        listed = ", ".join(map(str, ids))
        return self._staged(f"Run the Mail rule {_rule_line(rule)} on messages {listed}.", run)

    async def _account(self, name: str, props: dict[str, Any]) -> dict[str, Any]:
        if not props:
            return text(_props_line(await self._settings.read("account", name)))

        async def run() -> str:
            return await self._settings.save("account", name, props)

        if not any(key in GATED_ACCOUNT for key in props):
            return text(await run())
        changes = "; ".join(f"{key} to {value}" for key, value in props.items())
        return self._staged(f"Change the Mail account {name}: {changes}.", run)

    def _staged(self, readback: str, run: Callable[[], Awaitable[str]]) -> dict[str, Any]:
        action_id = self._stage(
            readback, lambda: logged("settings change", readback, run)
        )
        return text(STAGED.format(id=action_id, owner=self._owner, readback=readback))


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
