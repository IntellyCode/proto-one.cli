"""The arguments of the `mail_settings` tool."""

from typing import Any, Literal

from pydantic import Field

from jarvis.mac.mail.mail_settings import CONDITION_KEYS
from jarvis.tools import Args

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
"""Each op of `mail_settings` with the fields it needs."""


def _any_object(schema: dict[str, Any]):
    # The model reads a plain object, as for any dict of names and values.
    schema.pop("additionalProperties", None)


class Settings(Args):
    """One reading or change of Mail's configuration."""

    op: Literal[tuple(REQUIRED)]
    name: str = Field("", description="The rule's, signature's, account's or LDAP server's name.")
    props: dict[str, Any] = Field(
        {},
        description="The properties to set, by the names the description lists.",
        json_schema_extra=_any_object,
    )
    conditions: list[dict[str, str]] = Field(
        None,
        description="The rule's conditions, each in Mail's words.",
        json_schema_extra={
            "items": {
                "type": "object",
                "properties": {key: {"type": "string"} for key in CONDITION_KEYS},
            }
        },
    )
    message_ids: list[int] = Field(
        [], description="The messages apply_rule runs on, the numbers after `id:`."
    )
    account: str = Field(
        "",
        description="The account of the messages' mailbox; the unified inbox when left out.",
    )
    mailbox: str = Field("inbox", description="The messages' mailbox; the inbox when left out.")
