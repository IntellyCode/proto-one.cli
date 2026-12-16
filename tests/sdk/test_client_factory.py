from pathlib import Path

import pytest
from claude_agent_sdk import create_sdk_mcp_server

from jarvis.config import JarvisConfig
from jarvis.sdk.chrome_hook import ChromeHook
from jarvis.sdk.client_factory import (
    CHROME_TOOLS,
    COMMIT_WAIT_S,
    DEFAULT_TOOLS,
    LONG_WORK_TOOLS,
    ClientFactory,
)
from jarvis.sdk.commit_gate_hook import CommitGateHook
from jarvis.sdk.folder_policy_hook import FolderPolicyHook
from jarvis.sdk.tool_fence import ToolFence
from jarvis.skills.skills import Skills

CONFIG = JarvisConfig.load(Path("config/jarvis.yaml"))
WIKI = CONFIG.paths.wiki_dir
PROMPT = CONFIG.paths.config_dir / "prompts" / "role.md"
RUN = CONFIG.paths.data_dir / "run"
READ_TOOLS = ["Read", "Glob", "Grep"]
REQUEST_ENV = ["API_TIMEOUT_MS", "CLAUDE_STREAM_FIRST_BYTE_TIMEOUT_MS", "CLAUDE_CODE_MAX_RETRIES"]
RESPONDER_MCP = ["calendar_events", "mute", "list_sessions"]
MUTATING = ["Write", "Edit", "Bash", "NotebookEdit"]
HOOK_MATCHER = "Read|Glob|Grep|Write|Edit|NotebookEdit"
BASE_ENV = {
    "CLAUDE_CODE_DISABLE_CLAUDE_MDS",
    "CLAUDE_CODE_DISABLE_ATTACHMENTS",
    "ENABLE_CLAUDEAI_MCP_SERVERS",
    "CLAUDE_CODE_SKIP_PROMPT_HISTORY",
    "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS",
    "CLAUDE_CODE_ENTRYPOINT",
    "BASH_DEFAULT_TIMEOUT_MS",
    "BASH_MAX_TIMEOUT_MS",
    "MCP_TOOL_TIMEOUT",
}


async def context() -> str:
    return "<jarvis-context></jarvis-context>"


async def chrome() -> bool:
    return True


ROLES = {
    "responder": (
        "sonnet",
        "medium",
        dict(
            cwd=RUN / "responder",
            tools=READ_TOOLS,
            read_roots=[WIKI],
            mcp=create_sdk_mcp_server("jarvis"),
            mcp_tools=RESPONDER_MCP,
            prompt_context=context,
            partial=True,
            thinking="adaptive",
            auto_compact=False,
        ),
    ),
    "summary": ("sonnet", "low", dict(cwd=RUN / "summary", max_budget_usd=20.0)),
    "probe": ("haiku", "low", dict(cwd=RUN / "probe", max_budget_usd=0.01)),
}


def responder(permissions: str = "safe", **kwargs):
    claude = CONFIG.claude.model_copy(update={"permissions": permissions})
    _, effort, base = ROLES["responder"]
    return ClientFactory(claude).options(
        "responder", effort, system_prompt=PROMPT, **{**base, **kwargs}
    )


def test_options_match_the_sdk_topology():
    for role, (model, effort, kwargs) in ROLES.items():
        options = ClientFactory(CONFIG.claude).options(
            role, effort, system_prompt=PROMPT, **kwargs
        )
        tools = kwargs.get("tools", [])
        mcp_tools = [f"mcp__jarvis__{name}" for name in kwargs.get("mcp_tools", [])]
        assert options.model == model, role
        assert options.effort == effort, role
        assert options.tools == tools, role
        assert options.allowed_tools == tools + mcp_tools, role
        assert options.disallowed_tools == (
            [*MUTATING, *LONG_WORK_TOOLS] if role == "responder" else MUTATING
        ), role
        assert options.setting_sources == [], role
        assert options.permission_mode == "dontAsk", role
        assert options.system_prompt == {"type": "file", "path": str(PROMPT)}, role
        assert options.cwd == kwargs["cwd"], role
        assert options.max_budget_usd == kwargs.get("max_budget_usd"), role
        assert options.include_partial_messages == kwargs.get("partial", False), role
        persistent = {"CLAUDE_CODE_SKIP_PROMPT_HISTORY"} if role == "responder" else set()
        assert set(options.env) - {"DISABLE_AUTO_COMPACT"} == (BASE_ENV - persistent) | (
            set(REQUEST_ENV) if role == "responder" else set()
        ), role
        assert options.forward_subagent_text, role
        assert options.env["ENABLE_CLAUDEAI_MCP_SERVERS"] == "false", role
        assert options.strict_mcp_config is True, role
        assert options.mcp_servers == ({"jarvis": kwargs["mcp"]} if "mcp" in kwargs else {})
        persisted = {} if role == "responder" else {"no-session-persistence": None}
        assert options.extra_args == persisted, role
        assert options.resume is None and not options.fork_session, role
        assert options.max_buffer_size == 16 * 1024 * 1024, role
        hooks = options.hooks or {}
        folder_policy = [
            m for m in hooks.get("PreToolUse", []) if isinstance(m.hooks[0], FolderPolicyHook)
        ]
        assert len(folder_policy) == ("read_roots" in kwargs), role
        assert all(m.matcher == HOOK_MATCHER and m.on_failure == "block" for m in folder_policy)
        assert len(hooks.get("UserPromptSubmit", [])) == ("prompt_context" in kwargs), role
        assert options.env["CLAUDE_CODE_ENTRYPOINT"] == "sdk-py-jarvis", role


@pytest.mark.parametrize("permissions", ["safe", "auto"])
def test_permissions_open_auto_mode_for_the_responder_alone(permissions):
    claude = CONFIG.claude.model_copy(update={"permissions": permissions})
    for role, (_, effort, kwargs) in ROLES.items():
        options = ClientFactory(claude).options(role, effort, system_prompt=PROMPT, **kwargs)
        auto = permissions == "auto" and role == "responder"
        assert options.permission_mode == ("auto" if auto else "dontAsk"), role
        assert options.setting_sources == [], role


def test_an_auto_responder_allows_the_read_tools_and_the_jarvis_tools_alone():
    options = responder("auto", tools=[*READ_TOOLS, "WebSearch"])
    assert options.allowed_tools == [*READ_TOOLS] + [f"mcp__jarvis__{n}" for n in RESPONDER_MCP]
    assert options.disallowed_tools == [*MUTATING, *LONG_WORK_TOOLS]


def test_an_auto_responder_leaves_the_judged_tools_out_of_allowed_tools():
    options = responder("auto", tools=[*READ_TOOLS], judged_tools=["mute", "missing"])
    assert options.allowed_tools == [*READ_TOOLS] + [
        f"mcp__jarvis__{n}" for n in RESPONDER_MCP if n != "mute"
    ]


def test_a_safe_responder_allows_the_judged_tools():
    options = responder("safe", judged_tools=["mute"])
    assert "mcp__jarvis__mute" in options.allowed_tools


def test_the_agent_options_ignore_an_empty_judged_set_under_auto():
    plain = agent("auto")
    empty = agent("auto", judged_tools=[])
    assert plain.allowed_tools == empty.allowed_tools
    assert plain.disallowed_tools == empty.disallowed_tools


def test_an_auto_responder_opens_with_the_default_tool_preset():
    options = responder("auto")
    assert options.tools == DEFAULT_TOOLS == {"type": "preset", "preset": "claude_code"}
    assert "Agent" in options.disallowed_tools


def test_the_other_roles_keep_their_tool_lists_under_auto():
    claude = CONFIG.claude.model_copy(update={"permissions": "auto"})
    for role in ("summary", "probe"):
        _, effort, kwargs = ROLES[role]
        options = ClientFactory(claude).options(role, effort, system_prompt=PROMPT, **kwargs)
        assert options.tools == [] and options.disallowed_tools == MUTATING, role


def test_a_writing_auto_responder_holds_the_write_tools_over_its_write_roots(tmp_path):
    options = responder("auto", writes=True, write_roots=[tmp_path])
    assert options.tools == DEFAULT_TOOLS
    assert options.disallowed_tools == LONG_WORK_TOOLS
    assert options.add_dirs == [tmp_path]


def test_a_safe_responder_keeps_the_write_tools_out_whatever_it_writes(tmp_path):
    options = responder("safe", writes=True, write_roots=[tmp_path])
    assert options.tools == READ_TOOLS
    assert options.disallowed_tools == [*MUTATING, *LONG_WORK_TOOLS]


def test_chrome_carries_the_flag_the_hook_and_in_safe_mode_the_allow_rule():
    safe = responder("safe", chrome=chrome)
    auto = responder("auto", chrome=chrome)
    assert safe.extra_args == {"chrome": None}
    assert CHROME_TOOLS in safe.allowed_tools
    assert CHROME_TOOLS not in auto.allowed_tools
    hooks = [m for m in safe.hooks["PreToolUse"] if isinstance(m.hooks[0], ChromeHook)]
    assert [m.matcher for m in hooks] == ["mcp__claude-in-chrome__.*"]


def test_a_gate_adds_the_commit_gate_hook_with_its_wait_and_no_gate_adds_none():
    async def gate() -> bool:
        return True

    gated = responder("safe", gate=gate)
    matchers = [m for m in gated.hooks["PreToolUse"] if isinstance(m.hooks[0], CommitGateHook)]
    assert len(matchers) == 1
    assert matchers[0].on_failure == "block" and matchers[0].timeout == COMMIT_WAIT_S
    assert not any(
        isinstance(m.hooks[0], CommitGateHook)
        for m in (responder("safe").hooks or {}).get("PreToolUse", [])
    )


def test_tool_search_adds_the_tool_and_the_env_variable():
    on = responder(tool_search=True)
    off = responder()
    assert on.tools == [*READ_TOOLS, "ToolSearch"]
    assert "ToolSearch" in on.allowed_tools
    assert on.env["ENABLE_TOOL_SEARCH"] == "true"
    assert off.tools == READ_TOOLS
    assert "ENABLE_TOOL_SEARCH" not in off.env


@pytest.mark.parametrize("permissions", ["safe", "auto"])
def test_a_plugin_loads_and_brings_the_skill_tool(permissions, tmp_path):
    with_plugin = responder(permissions, plugins=[tmp_path])
    without = responder(permissions)
    assert with_plugin.plugins == [{"type": "local", "path": str(tmp_path)}]
    assert "Skill" in with_plugin.allowed_tools
    assert without.plugins == []
    assert "Skill" not in without.allowed_tools
    if permissions == "safe":
        assert "Skill" in with_plugin.tools
        assert "Skill" not in without.tools


def test_a_model_overrides_the_role_alias():
    options = ClientFactory(CONFIG.claude).options(
        "summary", "low", model="haiku", system_prompt=PROMPT, cwd=RUN
    )
    assert options.model == "haiku"


def test_replay_adds_the_echo_flag():
    options = responder(replay=True)
    assert options.extra_args == {"replay-user-messages": None}


def test_settings_and_add_dirs_reach_the_options(tmp_path):
    settings = tmp_path / "read.settings.json"
    options = responder(settings=settings, write_roots=[tmp_path])
    assert options.settings == str(settings)
    assert options.add_dirs == [tmp_path]


def test_jarvis_writes_no_secret_into_its_environment():
    root = Path(__file__).parents[2] / "src" / "jarvis"
    forbidden = ["load_dotenv", "os.environ[", "os.putenv", "environ.update("]
    for path in root.rglob("*.py"):
        text = path.read_text()
        for needle in forbidden:
            assert needle not in text, f"{path} holds {needle}"


async def test_prompt_context_becomes_additional_context():
    hook = responder().hooks["UserPromptSubmit"][0].hooks[0]
    output = await hook({"prompt": "hi"}, None, None)
    assert output["hookSpecificOutput"] == {
        "hookEventName": "UserPromptSubmit",
        "additionalContext": "<jarvis-context></jarvis-context>",
    }


def test_config_dir_sets_claude_config_dir():
    claude = CONFIG.claude.model_copy(update={"config_dir": Path("data/claude")})
    options = ClientFactory(claude).options("summary", "low", system_prompt=PROMPT, cwd=RUN)
    assert options.env["CLAUDE_CONFIG_DIR"] == "data/claude"


def test_tool_timeout_reaches_the_cli_tool_env_of_every_role():
    claude = CONFIG.claude.model_copy(update={"tool_timeout_s": 42.0})
    for role in ("responder", "summary"):
        options = ClientFactory(claude).options(role, "low", system_prompt=PROMPT, cwd=RUN)
        assert options.env["BASH_DEFAULT_TIMEOUT_MS"] == "42000", role
        assert options.env["BASH_MAX_TIMEOUT_MS"] == "42000", role
        assert options.env["MCP_TOOL_TIMEOUT"] == "42000", role


def test_request_timeout_and_retries_reach_the_responder_env():
    claude = CONFIG.claude.model_copy(update={"request_timeout_s": 7.5, "request_retries": 2})
    options = ClientFactory(claude).options("responder", "low", system_prompt=PROMPT, cwd=RUN)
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
            "summary", "low", system_prompt=system_prompt, cwd=cwd
        )


def test_the_responder_runs_on_a_full_model_id_with_thinking_disabled():
    config = CONFIG.claude.model_copy(
        update={"roles": {**CONFIG.claude.roles, "responder": "claude-sonnet-5"}}
    )
    options = ClientFactory(config).options(
        "responder", "medium", system_prompt=PROMPT, cwd=RUN / "responder", thinking="disabled"
    )
    assert options.model == "claude-sonnet-5"
    assert options.thinking == {"type": "disabled"}


def test_adaptive_thinking_sends_no_extra_body():
    options = ClientFactory(CONFIG.claude).options(
        "responder", "medium", system_prompt=PROMPT, cwd=RUN / "responder", thinking="adaptive"
    )
    assert options.thinking == {"type": "adaptive"}
    assert "CLAUDE_CODE_EXTRA_BODY" not in options.env


@pytest.mark.parametrize(("permissions", "allowed"), [("safe", True), ("auto", False)])
def test_external_servers_sit_beside_jarvis_and_safe_mode_allows_them(permissions, allowed):
    fusion = {"type": "http", "url": "http://127.0.0.1:27182/mcp"}
    mcp = create_sdk_mcp_server("jarvis", tools=[])
    options = responder(permissions, mcp=mcp, mcp_servers={"fusion360": fusion})
    assert options.mcp_servers == {"jarvis": mcp, "fusion360": fusion}
    assert ("mcp__fusion360" in options.allowed_tools) is allowed


def test_an_owner_root_whose_skills_link_to_the_claude_skills_loads_that_root_alone(tmp_path):
    claude_skills = tmp_path / "claude" / "skills"
    (claude_skills / "draft-email").mkdir(parents=True)
    root = tmp_path / "owner_plugin"
    root.mkdir()
    (root / "skills").symlink_to(claude_skills)
    options = responder(plugins=Skills(tmp_path / "bundled", root).plugins())
    assert options.plugins == [{"type": "local", "path": str(root)}]
    assert [path.name for path in root.iterdir()] == ["skills"]
    assert (root / "skills" / "draft-email").resolve() == (claude_skills / "draft-email").resolve()


def test_a_rewind_opens_the_responder_as_a_fork_resumed_up_to_the_message():
    options = responder(rewind=("s-1", "u-7"))
    assert options.resume == "s-1"
    assert options.resume_session_at == "u-7"
    assert options.fork_session is True


def test_a_session_id_names_the_session_through_the_cli_flag():
    sid = "11111111-1111-4111-8111-111111111111"
    assert responder(session_id=sid).extra_args["session-id"] == sid
    assert responder(rewind=("s-1", "u-7"), session_id=sid).extra_args["session-id"] == sid
    assert "session-id" not in responder().extra_args


def agent(permissions: str = "safe", **kwargs):
    claude = CONFIG.claude.model_copy(update={"permissions": permissions})
    return ClientFactory(claude).options(
        "agent",
        "medium",
        model="opus",
        system_prompt=PROMPT,
        cwd=RUN / "agent",
        mcp=create_sdk_mcp_server("jarvis"),
        mcp_tools=["calendar_events", "escalate"],
        read_roots=[WIKI],
        **kwargs,
    )


def test_the_long_work_tools_cover_background_work():
    assert {"Monitor", "ScheduleWakeup", "CronCreate", "CronDelete", "CronList"} <= set(
        LONG_WORK_TOOLS
    )
    assert {"BashOutput", "KillShell", "TaskOutput", "TaskStop"} <= set(LONG_WORK_TOOLS)


@pytest.mark.parametrize("permissions", ["safe", "auto"])
def test_an_agent_opens_in_auto_mode_with_its_own_tools_and_persists(permissions):
    options = agent(permissions, tools=["Read", "Bash"])
    assert options.model == "opus"
    assert options.permission_mode == "auto"
    assert options.tools == ["Read", "Bash"]
    assert set(LONG_WORK_TOOLS) <= set(options.disallowed_tools)
    assert "Bash" not in options.disallowed_tools
    assert {"Write", "Edit", "NotebookEdit"} <= set(options.disallowed_tools)
    assert "no-session-persistence" not in options.extra_args
    assert "CLAUDE_CODE_SKIP_PROMPT_HISTORY" not in options.env
    assert "API_TIMEOUT_MS" not in options.env


def test_an_agent_holds_the_write_tools_only_with_writes(tmp_path):
    assert {"Write", "Edit", "NotebookEdit"} <= set(agent().disallowed_tools)
    writing = agent(write_roots=[tmp_path], writes=True)
    assert not set(MUTATING) & set(writing.disallowed_tools)


def test_a_writing_agent_holds_each_write_tool_once_over_its_write_roots(tmp_path):
    options = agent(
        tools=["Read", "Bash"], write_roots=[tmp_path], writes=True, add_dirs=[WIKI]
    )
    assert sorted(options.tools) == sorted(["Read", "Bash", "Write", "Edit", "NotebookEdit"])
    assert options.disallowed_tools == LONG_WORK_TOOLS
    assert options.add_dirs == [tmp_path, WIKI]
    assert any(isinstance(m.hooks[0], FolderPolicyHook) for m in options.hooks["PreToolUse"])


def test_an_agent_resumes_a_persisted_session_under_its_own_id():
    options = agent(resume="s-9")
    assert (options.resume, options.fork_session) == ("s-9", False)
    assert agent().resume is None


def test_fenced_tools_carry_a_pre_tool_use_hook_over_every_server():
    options = agent(fenced_tools=["mail_send", "safari_click"])
    matcher = next(
        m for m in options.hooks["PreToolUse"] if isinstance(m.hooks[0], ToolFence)
    )
    assert matcher.matcher == "mcp__.*__(mail_send|safari_click)"
    assert agent().hooks["PreToolUse"][0].matcher == HOOK_MATCHER


def test_the_responder_keeps_the_long_work_tools_closed_in_both_modes():
    for permissions in ("safe", "auto"):
        options = responder(permissions)
        assert set(LONG_WORK_TOOLS) <= set(options.disallowed_tools)
