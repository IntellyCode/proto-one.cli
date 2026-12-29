import asyncio
import json
import stat
from pathlib import Path

import pytest

from jarvis.bus import EventBus
from jarvis.config import JarvisConfig
from jarvis.sdk import ClaudeGateway
from jarvis.sdk.chrome_hook import ChromeHook
from jarvis.sdk.claude_gateway import (
    AGENT_TOOLS,
    COMMIT_WAIT_S,
    DEFAULT_TOOLS,
    MUTATING_TOOLS,
)
from jarvis.sdk.client_factory import LONG_WORK_TOOLS
from jarvis.sdk.commit_gate_hook import CommitGateHook
from jarvis.sdk.folder_policy_hook import FolderPolicyHook
from jarvis.sdk.tool_fence import ToolFence
from jarvis.skills.skills import Skills
from jarvis.tools import Access, Act, Tool, Toolset
from jarvis.tools.reply import EMPTY_SCHEMA, text
from tests.fakes import FakeRunSink

CONFIG = JarvisConfig.load(Path("config/jarvis.yaml"))
WIKI = CONFIG.paths.wiki_dir
PROMPT = CONFIG.paths.config_dir / "prompts" / "role.md"
RUN = CONFIG.paths.data_dir / "run"
READ_TOOLS = ["Read", "Glob", "Grep"]
REQUEST_ENV = ["API_TIMEOUT_MS", "CLAUDE_STREAM_FIRST_BYTE_TIMEOUT_MS", "CLAUDE_CODE_MAX_RETRIES"]
LOOKING = ["calendar_events", "mute", "list_sessions"]
CHANGING = ["reminder_add"]
JUDGING = ["mail_delete", "mail_send"]
ACCESS = Access([WIKI], [], ["**/.env"])
HOOK_MATCHER = "Read|Glob|Grep|Write|Edit|NotebookEdit"
SESSION_ID = "11111111-1111-4111-8111-111111111111"
BASE_ENV = {
    "CLAUDE_CODE_DISABLE_CLAUDE_MDS",
    "CLAUDE_CODE_DISABLE_ATTACHMENTS",
    "ENABLE_CLAUDEAI_MCP_SERVERS",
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


async def passing(tool_use_id) -> bool:
    return True


async def done(args: dict) -> dict:
    return text("done")


def jarvis_tools() -> Toolset:
    sends = {"type": "object", "properties": {"confirm": {"type": "string"}}}
    acts = {"calendar_events": Act.LOOK, "mute": Act.LOOK, "list_sessions": Act.LOOK}
    acts |= {"reminder_add": Act.CHANGE, "mail_delete": Act.JUDGED, "mail_send": Act.SEND}
    return Toolset(
        [
            Tool(name, name, sends if act is Act.SEND else EMPTY_SCHEMA, act, done)
            for name, act in acts.items()
        ],
        60.0,
    )


def named(names: list[str]) -> list[str]:
    return [f"mcp__jarvis__{name}" for name in names]


class Client:
    """`ClaudeSDKClient` stand-in that keeps the options each session connects with."""

    opened: list = []

    def __init__(self, options):
        Client.opened.append(options)

    async def connect(self):
        """Connects."""

    def receive_messages(self):
        """A stream with no message."""

        async def none():
            return
            yield

        return none()


@pytest.fixture(autouse=True)
def client(monkeypatch: pytest.MonkeyPatch):
    Client.opened = []
    monkeypatch.setattr("jarvis.sdk.claude_gateway.ClaudeSDKClient", Client)


@pytest.fixture
def settings(tmp_path) -> Path:
    return tmp_path / "read.settings.json"


def gateway(permissions: str = "safe", **claude) -> ClaudeGateway:
    updated = CONFIG.claude.model_copy(update={"permissions": permissions, **claude})
    return ClaudeGateway(
        updated, FakeRunSink(), EventBus(asyncio.get_running_loop()), access=ACCESS
    )


@pytest.fixture
def mind(settings):
    """Opens System 1's session and returns its options."""

    async def open_(permissions: str = "safe", claude: dict | None = None, **given):
        arguments = {
            "effort": "medium",
            "system_prompt": PROMPT,
            "cwd": RUN / "responder",
            "toolset": jarvis_tools(),
            "read_files": True,
            "add_dirs": [],
            "settings": settings,
            "session_id": SESSION_ID,
            "prompt_context": context,
            "gate": passing,
            "thinking": "adaptive",
            "tool_search": False,
            "plugins": [],
            "mcp_servers": {},
            "chrome": None,
            "rewind": None,
            **given,
        }
        await gateway(permissions, **(claude or {})).open_mind("J-1", **arguments)
        return Client.opened[-1]

    return open_


@pytest.fixture
def agent(settings):
    """Opens an agent's session and returns its options."""

    async def open_(permissions: str = "safe", claude: dict | None = None, **given):
        arguments = {
            "model": "opus",
            "effort": "medium",
            "system_prompt": PROMPT,
            "cwd": RUN / "agent",
            "toolset": jarvis_tools(),
            "add_dirs": [],
            "settings": settings,
            "tool_search": False,
            "plugins": [],
            "fenced_tools": [],
            "resume": None,
            **given,
        }
        await gateway(permissions, **(claude or {})).open_agent("J-1", **arguments)
        return Client.opened[-1]

    return open_


@pytest.fixture
def once(tmp_path, monkeypatch):
    """Asks one question and returns the options of its session."""

    async def answered(session, prompt):
        return "", None

    async def closed(session):
        return None

    monkeypatch.setattr("jarvis.sdk.sdk_session.SdkSession.text", answered)
    monkeypatch.setattr("jarvis.sdk.sdk_session.SdkSession.close", closed)

    async def open_(role: str = "summary", permissions: str = "safe", claude=None, **given):
        arguments = {"system_prompt": PROMPT, "cwd": tmp_path / "once", **given}
        await gateway(permissions, **(claude or {})).ask_once(
            role,
            "A question.",
            arguments["system_prompt"],
            arguments["cwd"],
            20.0,
            effort="low",
            job_id="J-1",
        )
        return Client.opened[-1]

    return open_


def hooks_of(options, kind) -> list:
    return [m for m in (options.hooks or {}).get("PreToolUse", []) if isinstance(m.hooks[0], kind)]


async def test_system_1_opens_under_safe_with_the_read_and_look_tools(mind):
    options = await mind()
    assert options.model == CONFIG.claude.roles["responder"]
    assert options.tools == READ_TOOLS
    assert options.allowed_tools == READ_TOOLS + named(LOOKING)
    assert options.disallowed_tools == [*MUTATING_TOOLS, *LONG_WORK_TOOLS]
    assert options.permission_mode == "dontAsk"
    assert options.include_partial_messages and options.thinking == {"type": "adaptive"}
    assert options.extra_args == {"session-id": SESSION_ID, "replay-user-messages": None}
    assert set(options.env) == BASE_ENV | set(REQUEST_ENV) | {"DISABLE_AUTO_COMPACT"}
    assert set(options.mcp_servers) == {"jarvis"}
    assert len(options.hooks["UserPromptSubmit"]) == 1


async def test_an_agent_opens_in_auto_mode_with_its_own_tools_and_persists(agent):
    for permissions in ("safe", "auto"):
        options = await agent(permissions)
        assert options.model == "opus"
        assert options.permission_mode == "auto"
        assert options.tools[: len(AGENT_TOOLS)] == AGENT_TOOLS
        assert set(LONG_WORK_TOOLS) <= set(options.disallowed_tools)
        assert options.extra_args == {"replay-user-messages": None}
        assert set(options.env) == BASE_ENV
        assert not options.include_partial_messages and options.thinking is None


async def test_a_one_question_session_holds_no_tool_and_no_transcript(once):
    for permissions in ("safe", "auto"):
        for role in ("summary", "probe"):
            options = await once(role, permissions)
            assert options.model == CONFIG.claude.roles[role], role
            assert options.tools == [] and options.allowed_tools == [], role
            assert options.disallowed_tools == MUTATING_TOOLS, role
            assert options.permission_mode == "dontAsk", role
            assert options.mcp_servers == {} and options.hooks is None, role
            assert options.extra_args == {"no-session-persistence": None}, role
            assert set(options.env) == BASE_ENV | {"CLAUDE_CODE_SKIP_PROMPT_HISTORY"}, role
            assert options.max_budget_usd == 20.0, role


async def test_every_kind_keeps_the_common_invariants(mind, agent, once):
    for options in (await mind(), await agent(), await once()):
        assert options.setting_sources == []
        assert options.strict_mcp_config is True
        assert options.env["ENABLE_CLAUDEAI_MCP_SERVERS"] == "false"
        assert options.env["CLAUDE_CODE_ENTRYPOINT"] == "sdk-py-jarvis"
        assert options.system_prompt == {"type": "file", "path": str(PROMPT)}
        assert options.forward_subagent_text
        assert options.max_buffer_size == 16 * 1024 * 1024


async def test_the_file_tools_of_system_1_and_an_agent_answer_to_the_folder_policy(mind, agent):
    for options in (await mind(), await agent()):
        [policy] = hooks_of(options, FolderPolicyHook)
        assert policy.matcher == HOOK_MATCHER and policy.on_failure == "block"


async def test_an_auto_system_1_allows_the_read_tools_and_the_look_and_change_tools(mind):
    options = await mind("auto")
    assert options.allowed_tools == [*READ_TOOLS, *named([*LOOKING, *CHANGING])]
    assert options.disallowed_tools == LONG_WORK_TOOLS
    assert options.permission_mode == "auto"


async def test_an_auto_system_1_opens_with_the_default_tool_preset(mind, tmp_path):
    options = await mind("auto", add_dirs=[tmp_path])
    assert options.tools == DEFAULT_TOOLS == {"type": "preset", "preset": "claude_code"}
    assert "Agent" in options.disallowed_tools
    assert options.add_dirs == [tmp_path]


async def test_chrome_opens_with_its_flag_and_hook_under_auto_alone(mind):
    safe = await mind(chrome=chrome)
    auto = await mind("auto", chrome=chrome)
    assert "chrome" not in safe.extra_args and not hooks_of(safe, ChromeHook)
    assert auto.extra_args["chrome"] is None
    assert [m.matcher for m in hooks_of(auto, ChromeHook)] == ["mcp__claude-in-chrome__.*"]


async def test_system_1_waits_at_the_commit_gate(mind):
    [matcher] = hooks_of(await mind(), CommitGateHook)
    assert matcher.on_failure == "block" and matcher.timeout == COMMIT_WAIT_S


async def test_tool_search_adds_the_tool_and_the_env_variable(mind, agent):
    for open_ in (mind, agent):
        on = await open_(tool_search=True)
        off = await open_()
        assert "ToolSearch" in on.tools and "ToolSearch" in on.allowed_tools
        assert on.env["ENABLE_TOOL_SEARCH"] == "true"
        assert "ToolSearch" not in off.tools and "ENABLE_TOOL_SEARCH" not in off.env


@pytest.mark.parametrize("permissions", ["safe", "auto"])
async def test_a_plugin_loads_and_brings_the_skill_tool(mind, permissions, tmp_path):
    with_plugin = await mind(permissions, plugins=[tmp_path])
    without = await mind(permissions)
    assert with_plugin.plugins == [{"type": "local", "path": str(tmp_path)}]
    assert "Skill" in with_plugin.allowed_tools
    assert without.plugins == [] and "Skill" not in without.allowed_tools


async def test_an_open_writes_the_deny_rules_for_the_owner_alone(mind, tmp_path):
    settings = tmp_path / "run" / "policy" / "read.settings.json"
    options = await mind(settings=settings)
    assert options.settings == str(settings)
    assert json.loads(settings.read_text()) == {"permissions": {"deny": ACCESS.cli_rules()}}
    assert stat.S_IMODE(settings.stat().st_mode) == 0o600


def test_jarvis_writes_no_secret_into_its_environment():
    root = Path(__file__).parents[2] / "src" / "jarvis"
    forbidden = ["load_dotenv", "os.environ[", "os.putenv", "environ.update("]
    for path in root.rglob("*.py"):
        text = path.read_text()
        for needle in forbidden:
            assert needle not in text, f"{path} holds {needle}"


async def test_prompt_context_becomes_additional_context(mind):
    hook = (await mind()).hooks["UserPromptSubmit"][0].hooks[0]
    output = await hook({"prompt": "hi"}, None, None)
    assert output["hookSpecificOutput"] == {
        "hookEventName": "UserPromptSubmit",
        "additionalContext": "<jarvis-context></jarvis-context>",
    }


async def test_the_claude_settings_reach_every_kind(mind, agent, once):
    claude = {"config_dir": Path("data/claude"), "tool_timeout_s": 42.0}
    opened = (
        await mind(claude=claude),
        await agent(claude=claude),
        await once(claude=claude),
    )
    for options in opened:
        assert options.env["CLAUDE_CONFIG_DIR"] == "data/claude"
        assert options.env["BASH_DEFAULT_TIMEOUT_MS"] == "42000"
        assert options.env["BASH_MAX_TIMEOUT_MS"] == "42000"
        assert options.env["MCP_TOOL_TIMEOUT"] == "42000"


async def test_request_timeout_and_retries_reach_system_1s_env(mind):
    options = await mind(claude={"request_timeout_s": 7.5, "request_retries": 2})
    assert options.env["API_TIMEOUT_MS"] == "7500"
    assert options.env["CLAUDE_STREAM_FIRST_BYTE_TIMEOUT_MS"] == "7500"
    assert options.env["CLAUDE_CODE_MAX_RETRIES"] == "2"


@pytest.mark.parametrize(
    ("system_prompt", "cwd"),
    [(Path("config/prompts/role.md"), RUN), (PROMPT, Path("data/run"))],
)
async def test_a_relative_system_prompt_or_cwd_is_refused(mind, system_prompt, cwd):
    with pytest.raises(ValueError, match="relative path"):
        await mind(system_prompt=system_prompt, cwd=cwd)


async def test_system_1_runs_on_a_full_model_id_with_thinking_disabled(mind):
    roles = {**CONFIG.claude.roles, "responder": "claude-sonnet-5"}
    options = await mind(claude={"roles": roles}, thinking="disabled")
    assert options.model == "claude-sonnet-5"
    assert options.thinking == {"type": "disabled"}
    assert "CLAUDE_CODE_EXTRA_BODY" not in options.env


@pytest.mark.parametrize(("permissions", "served"), [("safe", False), ("auto", True)])
async def test_external_servers_sit_beside_jarvis_under_auto_alone(mind, permissions, served):
    fusion = {"type": "http", "url": "http://127.0.0.1:27182/mcp"}
    options = await mind(permissions, mcp_servers={"fusion360": fusion})
    assert ("fusion360" in options.mcp_servers) is served
    assert "mcp__fusion360" not in options.allowed_tools


async def test_an_owner_root_whose_skills_link_to_the_claude_skills_loads_alone(mind, tmp_path):
    claude_skills = tmp_path / "claude" / "skills"
    (claude_skills / "draft-email").mkdir(parents=True)
    root = tmp_path / "owner_plugin"
    root.mkdir()
    (root / "skills").symlink_to(claude_skills)
    options = await mind(plugins=Skills(tmp_path / "bundled", root).plugins())
    assert options.plugins == [{"type": "local", "path": str(root)}]
    assert [path.name for path in root.iterdir()] == ["skills"]
    assert (root / "skills" / "draft-email").resolve() == (claude_skills / "draft-email").resolve()


async def test_a_rewind_opens_system_1_as_a_fork_resumed_up_to_the_message(mind):
    options = await mind(rewind=("s-1", "u-7"))
    assert (options.resume, options.resume_session_at, options.fork_session) == ("s-1", "u-7", True)
    assert options.extra_args["session-id"] == SESSION_ID


def test_the_long_work_tools_cover_background_work():
    assert {"Monitor", "ScheduleWakeup", "CronCreate", "CronDelete", "CronList"} <= set(
        LONG_WORK_TOOLS
    )
    assert {"BashOutput", "KillShell", "TaskOutput", "TaskStop"} <= set(LONG_WORK_TOOLS)


async def test_a_safe_agent_holds_no_shell_and_no_file_write(agent):
    options = await agent("safe")
    assert options.tools == AGENT_TOOLS
    assert set(MUTATING_TOOLS) <= set(options.disallowed_tools)


async def test_an_auto_agent_holds_each_write_tool_once(agent):
    options = await agent("auto", add_dirs=[WIKI])
    assert sorted(options.tools) == sorted([*AGENT_TOOLS, *MUTATING_TOOLS])
    assert options.disallowed_tools == LONG_WORK_TOOLS
    assert options.add_dirs == [WIKI]


async def test_an_agent_resumes_a_persisted_session_under_its_own_id(agent):
    options = await agent(resume="s-9")
    assert (options.resume, options.fork_session) == ("s-9", False)
    assert (await agent()).resume is None


async def test_fenced_tools_carry_a_pre_tool_use_hook_over_every_server(agent):
    [matcher] = hooks_of(await agent(fenced_tools=["mail_send", "safari_click"]), ToolFence)
    assert matcher.matcher == "mcp__.*__(mail_send|safari_click)"
    assert not hooks_of(await agent(), ToolFence)
