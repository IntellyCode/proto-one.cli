"""Every served Mac tool keeps one contract, whatever app it drives."""

import re
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import jsonschema
import pytest

from jarvis.config.automation_config import AutomationConfig
from jarvis.mac import Mac
from jarvis.mac.osa_runner import OsaRunner
from jarvis.tools import Act, Toolset
from tests.rig.permission import invoke


@pytest.fixture
def mac(monkeypatch) -> tuple[Mac, list]:
    """Every app on, over stand-ins, with the commands any call would have run."""
    ran: list = []

    async def run(self, *command: str, timeout_s: float | None = None) -> str:
        ran.append(command)
        return ""

    monkeypatch.setattr(OsaRunner, "run", run)
    monkeypatch.setattr("jarvis.mac.event_store.EventStore", lambda: object())
    switches = dict.fromkeys(AutomationConfig.model_fields, True) | {"chrome": False}
    built = Mac(
        AutomationConfig(**switches),
        "the owner",
        parse=float,
        local=datetime.fromtimestamp,
        queue_name="Queue",
        queue_file=Path("queue.json"),
        readable=lambda path: None,
        writable=lambda path: None,
        chrome_env={},
        typer=object(),
        clipboard=object(),
    )
    return built, ran


def test_every_tool_declares_its_act_and_a_schema_that_parses(mac):
    tools = mac[0].tools.tools()
    assert len({tool.name for tool in tools}) == len(tools) > 90
    for tool in tools:
        jsonschema.Draft202012Validator.check_schema(tool.input_schema())
        assert tool.input_schema()["type"] == "object"
        assert isinstance(tool.act, Act)


def test_every_description_is_one_sentence_and_then_bullets(mac):
    for tool in mac[0].tools.tools():
        head, _, bullets = tool.description.partition("\n\n")
        assert head.endswith(".") and "\n" not in head, tool.name
        assert not re.search(r"\.\s+[A-Z]", head), tool.name
        assert all(line.startswith("- ") for line in bullets.splitlines()), tool.name


async def test_a_wrong_argument_answers_a_sentence_and_reaches_nothing(mac):
    built, ran = mac
    options = SimpleNamespace(
        mcp_servers={"jarvis": Toolset(built.tools.tools(), None).server("jarvis")}
    )
    for tool in built.tools.tools():
        properties = tool.input_schema().get("properties", {})
        if not properties:
            continue
        name, schema = next(iter(properties.items()))
        wrong = 5 if schema.get("type") == "object" else {"x": 1}
        reply, _ = await invoke(options, tool.name, {name: wrong})
        if isinstance(tool.schema, dict):
            assert reply.startswith("Input validation error: "), (tool.name, reply)
        else:
            assert reply.startswith(f"`{name}`") and "\n" not in reply, (tool.name, reply)
    assert ran == []
