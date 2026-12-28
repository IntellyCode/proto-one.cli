import json
from typing import Any

from jarvis.mac.focus_keeper import FocusKeeper
from jarvis.mac.mail_app import BUNDLE, LOCATE, MailApp

TARGET = """function target(mail,kind,name){if(kind==="prefs"){return mail;}
const list={account:"accounts",rule:"rules",signature:"signatures",ldap:"ldapServers"}[kind];
const x=mail[list].byName(name);if(!x.exists()){throw new Error({account:"NO_ACCOUNT",
rule:"NO_RULE",signature:"NO_SIGNATURE",ldap:"NO_LDAP"}[kind]);}return x}
function plain(v){if(v===null||v===undefined){return null;}
if(typeof v==="function"){const name=v.name();
try{return v.account().name()+"/"+name}catch(e){return name}}
if(typeof v==="object"&&!Array.isArray(v)){return String(v);}return v}
function read(t,keys){const out={};for(let i=0;i<keys.length;i++){
try{out[keys[i]]=plain(t[keys[i]]())}catch(e){}}return out}
"""

LIST = (
    TARGET
    + """function run(a){const mail=Application("com.apple.mail");
const keys=JSON.parse(a[1]);const list=mail[a[0]];const out=[];
for(let i=0;i<list.length;i++){const x=list[i];const item=read(x,keys);
if(a[0]==="rules"){item.conditions=[];const c=x.ruleConditions;
for(let j=0;j<c.length;j++){item.conditions.push({ruleType:c[j].ruleType(),
qualifier:c[j].qualifier(),expression:c[j].expression(),header:c[j].header()});}}
out.push(item);}return JSON.stringify(out)}"""
)

READ = (
    TARGET
    + """function run(a){const mail=Application("com.apple.mail");
return JSON.stringify(read(target(mail,a[1],a[0]),JSON.parse(a[2])))}"""
)

SAVE = (
    TARGET
    + """function run(a){const mail=Application("com.apple.mail");
const lists={rule:"rules",signature:"signatures",ldap:"ldapServers"};
const make={rule:"Rule",signature:"Signature",ldap:"LdapServer"};
if(a[3]==="new"){mail[lists[a[1]]].push(mail[make[a[1]]]({name:a[0]}));}
const t=target(mail,a[1],a[0]);const p=JSON.parse(a[2]);
for(const k in p){if(k==="name"){continue;}let v=p[k];
if(k==="moveMessage"||k==="copyMessage"){const s=v.split("/");
const acc=mail.accounts.byName(s[0]);if(!acc.exists()){throw new Error("RULE_BOX");}
v=acc.mailboxes.byName(s.slice(1).join("/"));if(!v.exists()){throw new Error("RULE_BOX");}}
else if(k==="deliveryAccount"){v=mail.smtpServers.byName(v);}
t[k]=v;}
const c=JSON.parse(a[4]);if(c!==null){const list=t.ruleConditions;
for(let i=list.length-1;i>=0;i--){mail.delete(list[i]);}
for(let i=0;i<c.length;i++){list.push(mail.RuleCondition(c[i]));}}
if("name" in p){t.name=p.name;}return "ok"}"""
)

DELETE = (
    TARGET
    + """function run(a){const mail=Application("com.apple.mail");
mail.delete(target(mail,a[1],a[0]));return "ok"}"""
)

APPLY = (
    LOCATE
    + TARGET
    + """function run(a){const mail=Application("com.apple.mail");
const b=box(mail,a[0],a[1]);const ids=JSON.parse(a[2]);
const msgs=ids.map(function(id){return message(b,id)});
mail.performMailActionWithMessages(msgs,{forRule:target(mail,"rule",a[3])});return "ok"}"""
)

RULE_PROPS = (
    "name",
    "enabled",
    "all_conditions_must_be_met",
    "color_message",
    "highlight_text_using_color",
    "mark_read",
    "mark_flagged",
    "mark_flag_index",
    "play_sound",
    "should_move_message",
    "move_message",
    "should_copy_message",
    "copy_message",
    "delete_message",
    "forward_message",
    "forward_text",
    "redirect_message",
    "reply_text",
    "stop_evaluating_rules",
)
ACCOUNT_PROPS = (
    "name",
    "full_name",
    "enabled",
    "email_addresses",
    "delivery_account",
    "empty_junk_messages_frequency",
    "empty_junk_messages_on_quit",
    "empty_trash_frequency",
    "empty_trash_on_quit",
    "move_deleted_messages_to_trash",
    "compact_mailboxes_when_closing",
    "message_caching",
    "store_drafts_on_server",
    "store_junk_mail_on_server",
    "store_sent_messages_on_server",
    "store_deleted_messages_on_server",
    "big_message_warning_size",
    "delayed_message_deletion_interval",
    "delete_mail_on_server",
    "delete_messages_when_moved_from_inbox",
)
LDAP_PROPS = ("name", "enabled", "host_name", "port", "scope", "search_base")
PREF_PROPS = (
    "always_bcc_myself",
    "always_cc_myself",
    "fetch_interval",
    "fetches_automatically",
    "choose_signature_when_composing",
    "selected_signature",
    "default_message_format",
    "download_html_attachments",
    "expand_group_addresses",
    "include_all_original_message_text",
    "quote_original_message",
    "same_reply_format",
    "check_spelling_while_typing",
    "use_address_completion",
    "new_mail_sound",
    "should_play_other_mail_sounds",
)
SIGNATURE_PROPS = ("name", "content")
PROPS = {
    "rule": RULE_PROPS,
    "account": ACCOUNT_PROPS,
    "ldap": LDAP_PROPS,
    "prefs": PREF_PROPS,
    "signature": SIGNATURE_PROPS,
}
READS = {
    **PROPS,
    "account": ("account_type", "account_directory", *ACCOUNT_PROPS),
    "prefs": ("primary_email", "outbox", "background_activity_count", *PREF_PROPS),
}
LISTS = {"rule": "rules", "signature": "signatures", "ldap": "ldapServers"}
CONDITION_KEYS = ("rule_type", "qualifier", "expression", "header")
KINDS = {"rule": "rule", "signature": "signature", "ldap": "LDAP server", "account": "account"}


class MailSettings:
    """Reads and changes Mail's rules, signatures, accounts, LDAP servers and preferences.

    Every call starts a closed Mail hidden, runs one fixed script from this module through
    `MailApp`, and gives the front back to the app that held it. Properties travel as JSON in
    argv under the snake-case names of `PROPS`, one tuple per kind: `rule`, `account`, `ldap`,
    `prefs` and `signature`; rule conditions under `CONDITION_KEYS`. Enumerated values use
    Mail's own words, for example `from header` and `does contain value`; a rule's
    `move_message` and `copy_message` name a mailbox as `account/mailbox`, and an account's
    `delivery_account` names an SMTP server. Any other property name raises `ValueError` naming
    the kind's properties. `items(kind)` lists the rules (with their conditions), signatures
    or LDAP servers; `read(kind, name)` reads one account, or the preferences; `save(kind,
    name, props, conditions, new)` creates or changes one item, a new `name` among the props
    renaming it, and `conditions` replacing a rule's conditions; `delete(kind, name)` removes
    one; `apply_rule(name, message_ids, account, mailbox)` runs a rule on named messages.
    """

    def __init__(self, app: MailApp, keeper: FocusKeeper):
        self._app = app
        self._keeper = keeper

    async def items(self, kind: str) -> list[dict[str, Any]]:
        """Returns every rule, signature or LDAP server with its properties."""
        listed = json.loads(
            await self._ask(LIST, LISTS[kind], json.dumps(list(map(_camel, READS[kind]))))
        )
        return [_snake(item) for item in listed]

    async def read(self, kind: str, name: str = "") -> dict[str, Any]:
        """Returns the properties of one account, or of the preferences."""
        keys = json.dumps(list(map(_camel, READS[kind])))
        return _snake(json.loads(await self._ask(READ, name, kind, keys)))

    async def save(
        self,
        kind: str,
        name: str,
        props: dict[str, Any],
        conditions: list[dict[str, str]] | None = None,
        new: bool = False,
    ) -> str:
        """Creates or changes one item and returns a line naming it and what changed."""
        await self._ask(
            SAVE,
            name,
            kind,
            json.dumps(_camel_props(kind, props)),
            "new" if new else "",
            json.dumps(None if conditions is None else list(map(_condition, conditions))),
        )
        changed = sorted(props) + (["conditions"] if conditions is not None else [])
        what = f"the {KINDS[kind]} {name}" if kind != "prefs" else "Mail's preferences"
        verb = "Added" if new else "Changed"
        return f"{verb} {what}" + (f": {', '.join(changed)}." if changed else ".")

    async def delete(self, kind: str, name: str) -> str:
        """Removes one rule, signature or LDAP server and returns a line naming it."""
        await self._ask(DELETE, name, kind)
        return f"Deleted the {KINDS[kind]} {name}."

    async def apply_rule(
        self, name: str, message_ids: list[int], account: str, mailbox: str
    ) -> str:
        """Runs the rule `name` on the named messages and returns a line naming them."""
        await self._ask(APPLY, account, mailbox, json.dumps(message_ids), name)
        return f"Ran the rule {name} on messages {', '.join(map(str, message_ids))}."

    async def _ask(self, script: str, *args: str) -> str:
        before = await self._keeper.front()
        try:
            await self._app.start()
            return await self._app.ask(script, *args)
        finally:
            await self._keeper.restore(before, BUNDLE)


def _camel(name: str) -> str:
    first, *rest = name.split("_")
    return first + "".join(part.capitalize() for part in rest)


def _snake_name(name: str) -> str:
    return "".join(f"_{char.lower()}" if char.isupper() else char for char in name)


def _snake(item: dict[str, Any]) -> dict[str, Any]:
    out = {_snake_name(key): value for key, value in item.items()}
    if "conditions" in out:
        out["conditions"] = [_snake(condition) for condition in out["conditions"]]
    return out


def _camel_props(kind: str, props: dict[str, Any]) -> dict[str, Any]:
    unknown = [key for key in props if key not in PROPS[kind]]
    if unknown:
        raise ValueError(f"{', '.join(unknown)}: the {kind} props are {', '.join(PROPS[kind])}.")
    return {_camel(key): value for key, value in props.items()}


def _condition(condition: dict[str, str]) -> dict[str, str]:
    unknown = [key for key in condition if key not in CONDITION_KEYS]
    if unknown:
        raise ValueError(
            f"{', '.join(unknown)}: a rule condition takes {', '.join(CONDITION_KEYS)}."
        )
    return {_camel(key): value for key, value in condition.items()}
