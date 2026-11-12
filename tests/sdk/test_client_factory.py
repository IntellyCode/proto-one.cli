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
REQUEST_ENV = ["API_TIMEOUT_MS", "CLAUDE_STREAM_FIRST_BYTE_TIMEOUT_MS", "CLAUDE_CODE_MAX_RETRIES"]
RESPONDER_MCP = ["start_task", "task_status", "cancel_task", "recall_deep"]


async def context() -> str:
    return "<jarvis-context></jarvis-context>"


ROLES = {
    "reflect": (
        "opus",
        "medium",
        dict(
            cwd=RUN / "reflect",
            tools=["Read", "Glob", "Grep"],
            confine=[WIKI],
            tool_cap=4,
            mcp=create_sdk_mcp_server("jarvis"),
            mcp_tools=["pass_thought", "tasks"],
            partial=False,
            thinking="adaptive",
            auto_compact=False,
        ),
    ),
    "responder": (
        "haiku",
        "medium",
        dict(
            cwd=RUN / "responder",
            mcp=create_sdk_mcp_server("jarvis"),
            mcp_tools=RESPONDER_MCP,
            prompt_context=context,
            partial=True,
            thinking="adaptive",
            auto_compact=False,
        ),
    ),
    "worker": (
        "opus",
        "medium",
        dict(
            cwd=WIKI,
            tools=WORKER_TOOLS,
            confine=[WIKI],
            tool_cap=30,
            max_budget_usd=1.5,
        ),
    ),
    "escalation": (
        "opus",
        "high",
        dict(cwd=RUN / "escalation", max_budget_usd=1.0),
    ),
    "sleep_agent": (
        "sonnet",
        "medium",
        dict(cwd=RUN / "sleep", max_budget_usd=0.30),
    ),
    "lessons": (
        "sonnet",
        "low",
        dict(cwd=RUN / "lessons", max_budget_usd=0.10),
    ),
    "heartbeat": (
        "sonnet",
        "low",
        dict(
            cwd=WIKI,
            tools=["Read", "Glob", "Grep"],
            confine=[WIKI],
            tool_cap=4,
            max_budget_usd=0.05,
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
    assert options.max_budget_usd == kwargs.get("max_budget_usd")
    assert options.include_partial_messages == kwargs.get("partial", False)
    assert set(options.env) - {"DISABLE_AUTO_COMPACT"} == {
        "CLAUDE_CODE_DISABLE_CLAUDE_MDS",
        "CLAUDE_CODE_DISABLE_ATTACHMENTS",
        "ENABLE_CLAUDEAI_MCP_SERVERS",
        "CLAUDE_CODE_SKIP_PROMPT_HISTORY",
    } | (set(REQUEST_ENV) if role == "responder" else set())
    assert options.env.get("DISABLE_AUTO_COMPACT") == (
        "1" if kwargs.get("auto_compact") is False else None
    )
    assert options.env["ENABLE_CLAUDEAI_MCP_SERVERS"] == "false"
    assert options.strict_mcp_config is True
    if "mcp" in kwargs:
        assert options.mcp_servers == {"jarvis": kwargs["mcp"]}
    else:
        assert options.mcp_servers == {}
    if "thinking" in kwargs:
        assert options.thinking == {"type": kwargs["thinking"]}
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


@pytest.mark.parametrize("permissions", ["safe", "auto"])
@pytest.mark.parametrize("role", sorted(CONFIG.claude.roles))
def test_permissions_open_auto_mode_for_the_worker_role_only(role, permissions):
    claude = CONFIG.claude.model_copy(update={"permissions": permissions})
    kwargs = {
        "cwd": WIKI,
        "tools": WORKER_TOOLS,
        "confine": [WIKI],
        "mcp": create_sdk_mcp_server("jarvis"),
        "mcp_tools": RESPONDER_MCP,
    }
    options = ClientFactory(claude).options(role, "medium", system_prompt=PROMPT, **kwargs)
    mutating = ["Write", "Edit", "Bash", "NotebookEdit"]
    if permissions == "auto" and role == "worker":
        assert options.setting_sources == ["project"]
        assert options.permission_mode == "auto"
        assert options.disallowed_tools == []
        assert options.tools == [*WORKER_TOOLS, *mutating]
        assert "CLAUDE_CODE_DISABLE_CLAUDE_MDS" not in options.env
    else:
        assert options.env["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] == "1"
        assert options.setting_sources == []
        assert options.permission_mode == "dontAsk"
        assert options.disallowed_tools == mutating
        assert options.tools == WORKER_TOOLS
    assert options.strict_mcp_config is True
    assert options.env["CLAUDE_CODE_DISABLE_ATTACHMENTS"] == "1"
    assert options.env["ENABLE_CLAUDEAI_MCP_SERVERS"] == "false"
    assert set(options.mcp_servers) == {"jarvis"}
    assert options.extra_args == {"no-session-persistence": None}
    assert options.cwd.is_absolute()
    assert Path(options.system_prompt["path"]).is_absolute()
    confinement = [m for m in options.hooks["PreToolUse"] if m.matcher == "Read|Glob|Grep"]
    assert isinstance(confinement[0].hooks[0], WikiConfinementHook)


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
        ("responder", "adaptive", {"type": "adaptive"}),
        ("responder", "disabled", {"type": "disabled"}),
        ("reflect", "adaptive", {"type": "adaptive"}),
        ("escalation", "adaptive", {"type": "adaptive"}),
    ],
)
def test_thinking_display_stays_unset_for_every_role(role, thinking, expected):
    options = ClientFactory(CONFIG.claude).options(
        role, "medium", system_prompt=PROMPT, cwd=RUN, thinking=thinking
    )
    assert options.thinking == expected


def test_config_dir_sets_claude_config_dir():
    claude = CONFIG.claude.model_copy(update={"config_dir": Path("data/claude")})
    options = ClientFactory(claude).options(
        "lessons", "low", system_prompt=PROMPT, cwd=RUN
    )
    assert options.env["CLAUDE_CONFIG_DIR"] == "data/claude"


def test_request_timeout_and_retries_reach_the_responder_env():
    claude = CONFIG.claude.model_copy(update={"request_timeout_s": 7.5, "request_retries": 2})
    options = ClientFactory(claude).options(
        "responder", "low", system_prompt=PROMPT, cwd=RUN
    )
    assert options.env["API_TIMEOUT_MS"] == "7500"
    assert options.env["CLAUDE_STREAM_FIRST_BYTE_TIMEOUT_MS"] == "7500"
    assert options.env["CLAUDE_CODE_MAX_RETRIES"] == "2"


@pytest.mark.parametrize(
    "role",
    ["reflect", "worker", "escalation", "sleep_agent", "sleep_light", "lessons", "heartbeat"]
    + ["verifier", "personality", "probe"],
)
def test_other_roles_keep_the_cli_request_defaults(role):
    options = ClientFactory(CONFIG.claude).options(
        role, "low", system_prompt=PROMPT, cwd=RUN
    )
    assert not set(REQUEST_ENV) & set(options.env)


@pytest.mark.parametrize(
    ("system_prompt", "cwd"),
    [(Path("config/prompts/role.md"), RUN), (PROMPT, Path("data/run"))],
)
def test_options_reject_a_relative_system_prompt_or_cwd(system_prompt: Path, cwd: Path):
    with pytest.raises(ValueError, match="relative path"):
        ClientFactory(CONFIG.claude).options(
            "lessons", "low", system_prompt=system_prompt, cwd=cwd
        )
