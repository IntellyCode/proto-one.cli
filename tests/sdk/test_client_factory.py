from pathlib import Path

import pytest
from claude_agent_sdk import create_sdk_mcp_server

from jarvis.config import JarvisConfig
from jarvis.sdk.client_factory import ClientFactory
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
    assert options.disallowed_tools == MUTATING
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
    folder_policy = [m for m in pre_tool if isinstance(m.hooks[0], FolderPolicyHook)]
    assert len(folder_policy) == ("read_roots" in kwargs)
    assert all(m.matcher == HOOK_MATCHER and m.on_failure == "block" for m in folder_policy)
    assert len(hooks.get("UserPromptSubmit", [])) == ("prompt_context" in kwargs)


def test_max_turns_reaches_the_options():
    options = ClientFactory(CONFIG.claude).options(
        "heartbeat", "low", system_prompt=PROMPT, cwd=RUN, max_turns=12
    )
    assert options.max_turns == 12


def test_max_turns_defaults_to_the_cli_default():
    options = ClientFactory(CONFIG.claude).options(
        "heartbeat", "low", system_prompt=PROMPT, cwd=RUN
    )
    assert options.max_turns is None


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


def test_no_loop_guard_no_breaker():
    options = ClientFactory(CONFIG.claude).options(
        "worker", "medium", system_prompt=PROMPT, cwd=RUN
    )
    hooks = (options.hooks or {}).get("PreToolUse", [])
    assert not [m for m in hooks if isinstance(m.hooks[0], RepeatBreakerHook)]


@pytest.mark.parametrize("permissions", ["safe", "auto"])
@pytest.mark.parametrize("role", sorted(CONFIG.claude.roles))
def test_permissions_open_auto_mode_for_the_worker_role_only(role, permissions):
    claude = CONFIG.claude.model_copy(update={"permissions": permissions})
    kwargs = {
        "cwd": WIKI,
        "tools": WORKER_TOOLS,
        "read_roots": [WIKI],
        "mcp": create_sdk_mcp_server("jarvis"),
        "mcp_tools": RESPONDER_MCP,
    }
    options = ClientFactory(claude).options(role, "medium", system_prompt=PROMPT, **kwargs)
    mcp_names = [f"mcp__jarvis__{name}" for name in RESPONDER_MCP]
    if permissions == "auto" and role == "worker":
        assert options.setting_sources == []
        assert options.permission_mode == "auto"
        assert options.disallowed_tools == MUTATING
        assert options.tools == WORKER_TOOLS
        assert options.allowed_tools == ["Read", "Glob", "Grep"] + mcp_names
        assert options.env["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] == "1"
    else:
        assert options.env["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] == "1"
        assert options.setting_sources == []
        assert options.permission_mode == "dontAsk"
        assert options.disallowed_tools == MUTATING
        assert options.tools == WORKER_TOOLS
        assert options.allowed_tools == WORKER_TOOLS + mcp_names
    assert options.strict_mcp_config is True
    assert options.env["CLAUDE_CODE_DISABLE_ATTACHMENTS"] == "1"
    assert options.env["ENABLE_CLAUDEAI_MCP_SERVERS"] == "false"
    assert set(options.mcp_servers) == {"jarvis"}
    assert options.extra_args == {"no-session-persistence": None}
    assert options.cwd.is_absolute()
    assert Path(options.system_prompt["path"]).is_absolute()
    folder_policy = [m for m in options.hooks["PreToolUse"] if m.matcher == HOOK_MATCHER]
    assert isinstance(folder_policy[0].hooks[0], FolderPolicyHook)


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


def test_web_tools_stay_allowed_in_safe():
    options = ClientFactory(CONFIG.claude).options(
        "worker", "medium", system_prompt=PROMPT, cwd=WIKI, tools=WORKER_TOOLS
    )
    assert options.allowed_tools == WORKER_TOOLS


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


def test_a_persisted_resume_writes_its_transcript():
    options = ClientFactory(CONFIG.claude).options(
        "worker", "low", system_prompt=PROMPT, cwd=RUN, resume="s-1", persist=True
    )
    assert "no-session-persistence" not in options.extra_args
    assert "CLAUDE_CODE_SKIP_PROMPT_HISTORY" not in options.env


@pytest.mark.parametrize("role", ["responder", "reflect", "heartbeat", "worker"])
def test_every_unpersisted_session_skips_its_transcript(role):
    options = ClientFactory(CONFIG.claude).options(
        role, "medium", system_prompt=PROMPT, cwd=RUN
    )
    assert options.env["CLAUDE_CODE_SKIP_PROMPT_HISTORY"] == "1"


@pytest.mark.parametrize(
    "role", ["responder", "reflect", "heartbeat", "lessons", "escalation"]
)
def test_every_other_role_keeps_no_session_persistence(role):
    options = ClientFactory(CONFIG.claude).options(
        role, "low", system_prompt=PROMPT, cwd=RUN
    )
    assert options.extra_args == {"no-session-persistence": None}


def test_a_model_overrides_the_role_alias():
    options = ClientFactory(CONFIG.claude).options(
        "worker", "medium", model="sonnet", system_prompt=PROMPT, cwd=WIKI
    )
    assert options.model == "sonnet"


def test_no_model_keeps_the_role_alias():
    options = ClientFactory(CONFIG.claude).options(
        "worker", "medium", model=None, system_prompt=PROMPT, cwd=WIKI
    )
    assert options.model == CONFIG.claude.roles["worker"]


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
