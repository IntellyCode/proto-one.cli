from pathlib import Path

import pytest
from claude_agent_sdk import create_sdk_mcp_server

from jarvis.config import JarvisConfig
from jarvis.sdk.chrome_hook import ChromeHook
from jarvis.sdk.client_factory import CHROME_TOOLS, ClientFactory
from jarvis.sdk.folder_policy_hook import FolderPolicyHook
from jarvis.sdk.repeat_breaker_hook import RepeatBreakerHook

CONFIG = JarvisConfig.load(Path("config/jarvis.yaml"))
WIKI = CONFIG.paths.wiki_dir
PROMPT = CONFIG.paths.config_dir / "prompts" / "role.md"
RUN = CONFIG.paths.data_dir / "run"
WORKER_TOOLS = ["Read", "Glob", "Grep", "WebSearch", "WebFetch"]
REQUEST_ENV = ["API_TIMEOUT_MS", "CLAUDE_STREAM_FIRST_BYTE_TIMEOUT_MS", "CLAUDE_CODE_MAX_RETRIES"]
RESPONDER_MCP = ["start_task", "task_status", "cancel_task", "recall_deep"]
MUTATING = ["Write", "Edit", "Bash", "NotebookEdit"]
HOOK_MATCHER = "Read|Glob|Grep|Write|Edit|NotebookEdit"


async def context() -> str:
    return "<jarvis-context></jarvis-context>"


async def chrome() -> bool:
    return True


ROLES = {
    "reflect": (
        "opus",
        "medium",
        dict(
            cwd=RUN / "reflect",
            tools=["Read", "Glob", "Grep"],
            read_roots=[WIKI],
            mcp=create_sdk_mcp_server("jarvis"),
            mcp_tools=["pass_thought", "tasks"],
            partial=False,
            thinking="adaptive",
            auto_compact=False,
        ),
    ),
    "responder": (
        "sonnet",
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
            read_roots=[WIKI],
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
            read_roots=[WIKI],
            max_budget_usd=0.05,
        ),
    ),
}


def test_options_match_the_sdk_topology():
    for role in ROLES:
        model, effort, kwargs = ROLES[role]
        options = ClientFactory(CONFIG.claude).options(
            role, effort, system_prompt=PROMPT, **kwargs
        )
        tools = kwargs.get("tools", [])
        mcp_tools = [f"mcp__jarvis__{name}" for name in kwargs.get("mcp_tools", [])]
        assert options.model == model, role
        assert options.effort == effort, role
        assert options.tools == tools, role
        assert options.allowed_tools == tools + mcp_tools, role
        assert options.disallowed_tools == MUTATING, role
        assert options.setting_sources == [], role
        assert options.permission_mode == "dontAsk", role
        assert options.system_prompt == {"type": "file", "path": str(PROMPT)}, role
        assert options.cwd == kwargs["cwd"], role
        assert options.max_budget_usd == kwargs.get("max_budget_usd"), role
        assert options.include_partial_messages == kwargs.get("partial", False), role
        assert set(options.env) - {"DISABLE_AUTO_COMPACT"} == {
            "CLAUDE_CODE_DISABLE_CLAUDE_MDS",
            "CLAUDE_CODE_DISABLE_ATTACHMENTS",
            "ENABLE_CLAUDEAI_MCP_SERVERS",
            "CLAUDE_CODE_SKIP_PROMPT_HISTORY",
            "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS",
            "CLAUDE_CODE_ENTRYPOINT",
        } | (set(REQUEST_ENV) if role == "responder" else set()), role
        assert options.forward_subagent_text, role
        assert options.env.get("DISABLE_AUTO_COMPACT") == (
            "1" if kwargs.get("auto_compact") is False else None
        ), role
        assert options.env["ENABLE_CLAUDEAI_MCP_SERVERS"] == "false", role
        assert options.strict_mcp_config is True, role
        if "mcp" in kwargs:
            assert options.mcp_servers == {"jarvis": kwargs["mcp"]}, role
        else:
            assert options.mcp_servers == {}, role
        if "thinking" in kwargs:
            assert options.thinking == {"type": kwargs["thinking"]}, role
        assert options.extra_args == {"no-session-persistence": None}, role
        assert options.max_buffer_size == 16 * 1024 * 1024, role
        hooks = options.hooks or {}
        pre_tool = hooks.get("PreToolUse", [])
        folder_policy = [m for m in pre_tool if isinstance(m.hooks[0], FolderPolicyHook)]
        assert len(folder_policy) == ("read_roots" in kwargs), role
        assert all(
            m.matcher == HOOK_MATCHER and m.on_failure == "block" for m in folder_policy
        ), role
        assert len(hooks.get("UserPromptSubmit", [])) == ("prompt_context" in kwargs), role


def test_max_turns_reaches_the_options():
    options = ClientFactory(CONFIG.claude).options(
        "heartbeat", "low", system_prompt=PROMPT, cwd=RUN, max_turns=12
    )
    assert options.max_turns == 12


def test_loop_guard_adds_the_repeat_breaker():
    options = ClientFactory(CONFIG.claude).options(
        "worker", "medium", system_prompt=PROMPT, cwd=RUN, loop_guard=True
    )
    [matcher] = [
        m for m in options.hooks["PreToolUse"] if isinstance(m.hooks[0], RepeatBreakerHook)
    ]
    assert matcher.matcher is None
    assert matcher.on_failure == "block"


def test_a_worker_mcp_server_is_registered_and_allowed():
    server = create_sdk_mcp_server("jarvis")
    options = ClientFactory(CONFIG.claude).options(
        "worker",
        "medium",
        system_prompt=PROMPT,
        cwd=WIKI,
        worker_mcp=server,
        mcp_tools=["think", "recall_deep"],
    )
    assert options.mcp_servers == {"jarvis": server}
    assert "mcp__jarvis__think" in options.allowed_tools
    assert "mcp__jarvis__recall_deep" in options.allowed_tools


def test_a_chrome_worker_carries_the_flag_the_allow_rule_and_the_hook():
    server = create_sdk_mcp_server("jarvis")
    options = ClientFactory(CONFIG.claude).options(
        "worker",
        "medium",
        system_prompt=PROMPT,
        cwd=WIKI,
        worker_mcp=server,
        mcp_tools=["think"],
        chrome=chrome,
    )
    assert options.strict_mcp_config is True
    assert options.extra_args["chrome"] is None
    assert options.allowed_tools == ["mcp__jarvis__think", CHROME_TOOLS]
    [matcher] = [
        m for m in options.hooks["PreToolUse"] if isinstance(m.hooks[0], ChromeHook)
    ]
    assert matcher.matcher == "mcp__claude-in-chrome__.*"
    assert matcher.on_failure == "block"


def test_an_auto_chrome_worker_leaves_the_browser_to_the_classifier():
    claude = CONFIG.claude.model_copy(update={"permissions": "auto"})
    options = ClientFactory(claude).options(
        "worker", "medium", system_prompt=PROMPT, cwd=WIKI, chrome=chrome
    )
    assert options.extra_args["chrome"] is None
    assert options.allowed_tools == []


@pytest.mark.parametrize("permissions", ["safe", "auto"])
def test_permissions_open_auto_mode_for_the_worker_role_only(permissions):
    for role in sorted(CONFIG.claude.roles):
        claude = CONFIG.claude.model_copy(update={"permissions": permissions})
        kwargs = {
            "cwd": WIKI,
            "tools": WORKER_TOOLS,
            "read_roots": [WIKI],
            "mcp": create_sdk_mcp_server("jarvis"),
            "mcp_tools": RESPONDER_MCP,
        }
        options = ClientFactory(claude).options(
            role, "medium", system_prompt=PROMPT, **kwargs
        )
        mcp_names = [f"mcp__jarvis__{name}" for name in RESPONDER_MCP]
        if permissions == "auto" and role == "worker":
            assert options.setting_sources == [], role
            assert options.permission_mode == "auto", role
            assert options.disallowed_tools == MUTATING, role
            assert options.tools == WORKER_TOOLS, role
            assert options.allowed_tools == ["Read", "Glob", "Grep"] + mcp_names, role
            assert options.env["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] == "1", role
        else:
            assert options.env["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] == "1", role
            assert options.setting_sources == [], role
            assert options.permission_mode == "dontAsk", role
            assert options.disallowed_tools == MUTATING, role
            assert options.tools == WORKER_TOOLS, role
            assert options.allowed_tools == WORKER_TOOLS + mcp_names, role
        assert options.strict_mcp_config is True, role
        assert options.env["CLAUDE_CODE_DISABLE_ATTACHMENTS"] == "1", role
        assert options.env["ENABLE_CLAUDEAI_MCP_SERVERS"] == "false", role
        assert set(options.mcp_servers) == {"jarvis"}, role
        assert options.extra_args == {"no-session-persistence": None}, role
        assert options.cwd.is_absolute(), role
        assert Path(options.system_prompt["path"]).is_absolute(), role
        folder_policy = [m for m in options.hooks["PreToolUse"] if m.matcher == HOOK_MATCHER]
        assert isinstance(folder_policy[0].hooks[0], FolderPolicyHook), role


def auto_worker(**kwargs):
    claude = CONFIG.claude.model_copy(update={"permissions": "auto"})
    return ClientFactory(claude).options(
        "worker", "medium", system_prompt=PROMPT, cwd=WIKI, tools=WORKER_TOOLS, **kwargs
    )


def test_web_tools_leave_allowed_tools_in_auto():
    options = auto_worker()
    assert "WebSearch" not in options.allowed_tools
    assert "WebFetch" not in options.allowed_tools
    assert options.tools == WORKER_TOOLS


def test_a_read_only_auto_worker_holds_no_write_tools():
    options = auto_worker()
    assert options.tools == WORKER_TOOLS
    assert options.disallowed_tools == MUTATING


def test_a_writing_auto_worker_holds_the_write_tools():
    options = auto_worker(writes=True)
    assert options.tools == [*WORKER_TOOLS, *MUTATING]
    assert options.disallowed_tools == []
    assert options.allowed_tools == ["Read", "Glob", "Grep"]


@pytest.mark.parametrize("trusted", [True, False])
def test_project_settings_load_only_in_a_trusted_folder(trusted):
    options = auto_worker(trusted=trusted)
    if trusted:
        assert options.setting_sources == ["project"]
        assert "CLAUDE_CODE_DISABLE_CLAUDE_MDS" not in options.env
    else:
        assert options.setting_sources == []
        assert options.env["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] == "1"


def test_a_persisted_worker_drops_the_persistence_flag():
    options = auto_worker(persist=True)
    assert options.extra_args == {}


def test_a_persisted_session_writes_its_transcript():
    options = auto_worker(persist=True)
    assert "CLAUDE_CODE_SKIP_PROMPT_HISTORY" not in options.env


def test_every_unpersisted_session_skips_its_transcript():
    for role in ["responder", "reflect", "heartbeat", "worker"]:
        options = ClientFactory(CONFIG.claude).options(
            role, "medium", system_prompt=PROMPT, cwd=RUN
        )
        assert options.env["CLAUDE_CODE_SKIP_PROMPT_HISTORY"] == "1", role


def test_every_other_role_keeps_no_session_persistence():
    for role in ["responder", "reflect", "heartbeat", "lessons", "escalation"]:
        options = ClientFactory(CONFIG.claude).options(
            role, "low", system_prompt=PROMPT, cwd=RUN
        )
        assert options.extra_args == {"no-session-persistence": None}, role


def test_a_model_overrides_the_role_alias():
    options = ClientFactory(CONFIG.claude).options(
        "worker", "medium", model="sonnet", system_prompt=PROMPT, cwd=WIKI
    )
    assert options.model == "sonnet"


def test_replay_adds_the_echo_flag():
    options = ClientFactory(CONFIG.claude).options(
        "worker", "medium", replay=True, system_prompt=PROMPT, cwd=WIKI
    )
    assert options.extra_args == {
        "no-session-persistence": None,
        "replay-user-messages": None,
    }


def test_settings_and_add_dirs_reach_the_options(tmp_path):
    settings = tmp_path / "policy" / "read.settings.json"
    write_root = tmp_path / "out"
    options = ClientFactory(CONFIG.claude).options(
        "worker",
        "medium",
        system_prompt=PROMPT,
        cwd=WIKI,
        settings=settings,
        write_roots=[write_root],
    )
    assert options.settings == str(settings)
    assert options.add_dirs == [write_root]
    assert (options.session_id, options.resume) == (None, None)


def test_jarvis_writes_no_secret_into_its_environment():
    root = Path(__file__).parents[2] / "src" / "jarvis"
    forbidden = ["load_dotenv", "os.environ[", "os.putenv", "environ.update("]
    for path in root.rglob("*.py"):
        text = path.read_text()
        for needle in forbidden:
            assert needle not in text, f"{path} holds {needle}"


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
    ("system_prompt", "cwd"),
    [(Path("config/prompts/role.md"), RUN), (PROMPT, Path("data/run"))],
)
def test_options_reject_a_relative_system_prompt_or_cwd(system_prompt: Path, cwd: Path):
    with pytest.raises(ValueError, match="relative path"):
        ClientFactory(CONFIG.claude).options(
            "lessons", "low", system_prompt=system_prompt, cwd=cwd
        )


def test_tool_search_adds_the_tool_and_the_env_variable():
    on = auto_worker(tool_search=True)
    off = auto_worker()
    assert on.tools == [*WORKER_TOOLS, "ToolSearch"]
    assert "ToolSearch" in on.allowed_tools
    assert on.env["ENABLE_TOOL_SEARCH"] == "true"
    assert off.tools == WORKER_TOOLS
    assert "ENABLE_TOOL_SEARCH" not in off.env


@pytest.mark.parametrize("role", ["responder", "reflect"])
def test_mind_and_reflection_options_carry_no_tool_search(role):
    _, effort, kwargs = ROLES[role]
    options = ClientFactory(CONFIG.claude).options(role, effort, system_prompt=PROMPT, **kwargs)
    assert "ToolSearch" not in options.tools
    assert "ENABLE_TOOL_SEARCH" not in options.env


@pytest.mark.parametrize("permissions", ["safe", "auto"])
def test_a_worker_with_a_plugin_loads_it_and_holds_the_skill_tool(permissions, tmp_path):
    claude = CONFIG.claude.model_copy(update={"permissions": permissions})
    factory = ClientFactory(claude)
    with_plugin = factory.options(
        "worker", "medium", system_prompt=PROMPT, cwd=WIKI, tools=WORKER_TOOLS, plugins=[tmp_path]
    )
    without = factory.options(
        "worker", "medium", system_prompt=PROMPT, cwd=WIKI, tools=WORKER_TOOLS
    )
    assert with_plugin.plugins == [{"type": "local", "path": str(tmp_path)}]
    assert "Skill" in with_plugin.tools
    assert "Skill" in with_plugin.allowed_tools
    assert without.plugins == []
    assert "Skill" not in without.tools
    assert "Skill" not in without.allowed_tools


def test_a_writing_auto_worker_with_a_plugin_keeps_the_write_tools_beside_skill(tmp_path):
    options = auto_worker(writes=True, plugins=[tmp_path])
    assert options.tools == [*WORKER_TOOLS, "Skill", *MUTATING]
    assert options.allowed_tools == ["Read", "Glob", "Grep", "Skill"]


@pytest.mark.parametrize("role", ["reflect", "responder", "worker"])
def test_every_role_launches_with_the_jarvis_entrypoint(role):
    _, effort, kwargs = ROLES[role]
    options = ClientFactory(CONFIG.claude).options(
        role, effort, system_prompt=PROMPT, **kwargs
    )
    assert options.env["CLAUDE_CODE_ENTRYPOINT"] == "sdk-py-jarvis"


def test_the_responder_runs_on_a_full_model_id_with_thinking_disabled():
    config = CONFIG.claude.model_copy(
        update={"roles": {**CONFIG.claude.roles, "responder": "claude-sonnet-5"}}
    )
    options = ClientFactory(config).options(
        "responder", "medium", system_prompt=PROMPT, cwd=RUN / "responder", thinking="disabled"
    )
    assert options.model == "claude-sonnet-5"
    assert options.thinking == {"type": "disabled"}
