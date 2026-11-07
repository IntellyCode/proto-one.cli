from pathlib import Path

import pytest
from claude_agent_sdk import create_sdk_mcp_server

from jarvis.config import JarvisConfig
from jarvis.sdk.client_factory import ClientFactory
from jarvis.sdk.tool_budget_hook import ToolBudgetHook
from jarvis.sdk.wiki_confinement_hook import WikiConfinementHook

CONFIG = JarvisConfig.load(Path("config/jarvis.yaml"))
WIKI = CONFIG.paths.wiki_dir
PROMPT = CONFIG.paths.config_dir / "prompts" / "role.md"
RUN = CONFIG.paths.data_dir / "run"
WORKER_TOOLS = ["Read", "Glob", "Grep", "WebSearch", "WebFetch"]
RESPONDER_MCP = ["start_task", "task_status", "cancel_task", "recall_deep"]


async def context() -> str:
    return "<jarvis-context></jarvis-context>"


ROLES = {
    "responder": (
        "opus",
        "medium",
        dict(
            cwd=RUN / "responder",
            max_turns=4,
            mcp=create_sdk_mcp_server("jarvis"),
            mcp_tools=RESPONDER_MCP,
            prompt_context=context,
            partial=True,
            thinking="adaptive",
            auto_compact=False,
        ),
    ),
    "bridge": (
        "haiku",
        "low",
        dict(cwd=RUN / "bridge", max_turns=1, partial=True, thinking="disabled", stateless=True),
    ),
    "worker": (
        "opus",
        "medium",
        dict(
            cwd=WIKI,
            max_turns=25,
            tools=WORKER_TOOLS,
            confine=[WIKI],
            tool_cap=30,
            max_budget_usd=1.5,
            stateless=True,
        ),
    ),
    "escalation": (
        "opus",
        "high",
        dict(cwd=RUN / "escalation", max_turns=1, max_budget_usd=1.0, stateless=True),
    ),
    "sleep_agent": (
        "sonnet",
        "medium",
        dict(cwd=RUN / "sleep", max_turns=1, max_budget_usd=0.30, stateless=True),
    ),
    "lessons": (
        "sonnet",
        "low",
        dict(cwd=RUN / "lessons", max_turns=1, max_budget_usd=0.10, stateless=True),
    ),
    "heartbeat": (
        "sonnet",
        "low",
        dict(
            cwd=WIKI,
            max_turns=4,
            tools=["Read", "Glob", "Grep"],
            confine=[WIKI],
            tool_cap=4,
            max_budget_usd=0.05,
            stateless=True,
        ),
    ),
}


@pytest.mark.parametrize("role", ROLES)
def test_options_match_the_sdk_topology(role):
    model, effort, kwargs = ROLES[role]
    options = ClientFactory(CONFIG.claude).options(role, effort, system_prompt=PROMPT, **kwargs)
    tools = kwargs.get("tools", [])
    mcp_tools = [f"mcp__jarvis__{name}" for name in kwargs.get("mcp_tools", [])]
    assert options.model == model
    assert options.effort == effort
    assert options.tools == tools
    assert options.allowed_tools == tools + mcp_tools
    assert options.disallowed_tools == ["Write", "Edit", "Bash", "NotebookEdit"]
    assert options.setting_sources == []
    assert options.permission_mode == "dontAsk"
    assert options.system_prompt == {"type": "file", "path": str(PROMPT)}
    assert options.cwd == kwargs["cwd"]
    assert options.max_turns == kwargs["max_turns"]
    assert options.max_budget_usd == kwargs.get("max_budget_usd")
    assert options.include_partial_messages == kwargs.get("partial", False)
    assert set(options.env) - {"DISABLE_AUTO_COMPACT"} == {
        "CLAUDE_CODE_DISABLE_CLAUDE_MDS",
        "CLAUDE_CODE_DISABLE_ATTACHMENTS",
        "ENABLE_CLAUDEAI_MCP_SERVERS",
        "CLAUDE_CODE_SKIP_PROMPT_HISTORY",
    }
    assert options.env.get("DISABLE_AUTO_COMPACT") == ("1" if role == "responder" else None)
    assert options.env["ENABLE_CLAUDEAI_MCP_SERVERS"] == "false"
    assert options.strict_mcp_config is True
    if "mcp" in kwargs:
        assert options.mcp_servers == {"jarvis": kwargs["mcp"]}
    else:
        assert options.mcp_servers == {}
    if "thinking" in kwargs:
        display = {"display": "summarized"} if role == "responder" else {}
        assert options.thinking == {"type": kwargs["thinking"], **display}
    assert options.extra_args == {"no-session-persistence": None}
    assert options.max_buffer_size == 16 * 1024 * 1024
    hooks = options.hooks or {}
    pre_tool = hooks.get("PreToolUse", [])
    confinement = [m for m in pre_tool if isinstance(m.hooks[0], WikiConfinementHook)]
    budget = [m for m in pre_tool if isinstance(m.hooks[0], ToolBudgetHook)]
    assert len(confinement) == ("confine" in kwargs)
    assert len(budget) == ("tool_cap" in kwargs)
    assert all(m.matcher == "Read|Glob|Grep" and m.on_failure == "block" for m in confinement)
    assert all(m.matcher is None and m.on_failure == "block" for m in budget)
    assert len(hooks.get("UserPromptSubmit", [])) == ("prompt_context" in kwargs)


async def test_prompt_context_becomes_additional_context():
    _, effort, kwargs = ROLES["responder"]
    factory = ClientFactory(CONFIG.claude)
    options = factory.options("responder", effort, system_prompt=PROMPT, **kwargs)
    hook = options.hooks["UserPromptSubmit"][0].hooks[0]
    output = await hook({"prompt": "hi"}, None, None)
    assert output["hookSpecificOutput"] == {
        "hookEventName": "UserPromptSubmit",
        "additionalContext": "<jarvis-context></jarvis-context>",
    }


@pytest.mark.parametrize(
    ("role", "thinking", "expected"),
    [
        ("responder", "adaptive", {"type": "adaptive", "display": "summarized"}),
        ("responder", "disabled", {"type": "disabled"}),
        ("escalation", "adaptive", {"type": "adaptive"}),
        ("bridge", "disabled", {"type": "disabled"}),
    ],
)
def test_only_the_mind_role_streams_summarized_thinking(role, thinking, expected):
    options = ClientFactory(CONFIG.claude).options(
        role, "medium", system_prompt=PROMPT, cwd=RUN, max_turns=1, thinking=thinking
    )
    assert options.thinking == expected


def test_config_dir_sets_claude_config_dir():
    claude = CONFIG.claude.model_copy(update={"config_dir": Path("data/claude")})
    options = ClientFactory(claude).options(
        "lessons", "low", system_prompt=PROMPT, cwd=RUN, max_turns=1
    )
    assert options.env["CLAUDE_CONFIG_DIR"] == "data/claude"


@pytest.mark.parametrize(
    ("system_prompt", "cwd"),
    [(Path("config/prompts/role.md"), RUN), (PROMPT, Path("data/run"))],
)
def test_options_reject_a_relative_system_prompt_or_cwd(system_prompt: Path, cwd: Path):
    with pytest.raises(ValueError, match="relative path"):
        ClientFactory(CONFIG.claude).options(
            "lessons", "low", system_prompt=system_prompt, cwd=cwd, max_turns=1
        )
