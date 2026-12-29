import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from claude_agent_sdk import ClaudeAgentOptions, HookMatcher

from jarvis.config.claude_config import ClaudeConfig
from jarvis.contracts.literals import Effort
from jarvis.sdk.folder_policy_hook import FolderPolicyHook
from jarvis.tools import Access

LONG_WORK_TOOLS = [
    "Agent",
    "Artifact",
    "ArtifactComments",
    "ArtifactData",
    "Workflow",
    "ReportFindings",
    "ListAgents",
    "SendMessage",
    "TaskOutput",
    "TaskStop",
    "KillShell",
    "BashOutput",
    "Monitor",
    "ScheduleWakeup",
    "CronCreate",
    "CronDelete",
    "CronList",
    "PushNotification",
    "RemoteTrigger",
    "EnterWorktree",
    "ExitWorktree",
    "DesignSync",
]
MAX_BUFFER_SIZE = 16 * 1024 * 1024
ENTRYPOINT = "sdk-py-jarvis"


class ClientFactory:
    """Builds the `ClaudeAgentOptions` every Jarvis client has in common.

    Every option set carries `strict_mcp_config=True` and no claude.ai MCP server, no project
    settings and no CLAUDE.md, no background task, monitor, scheduled wakeup or cron job, the
    CLI's tool time limit `claude.tool_timeout_s`, a file-form system prompt and a 16 MiB
    `max_buffer_size`. What a kind of session holds beyond this is `ClaudeGateway`'s.

    Args:
        config: The Claude settings.
        access: The path rules of the sessions with file tools.
    """

    def __init__(self, config: ClaudeConfig, access: Access | None = None):
        self._config = config
        self._access = access

    def options(
        self,
        *,
        model: str,
        effort: Effort,
        system_prompt: Path,
        cwd: Path,
        persist: bool = True,
        settings: Path | None = None,
        access: Access | None = None,
        env: Mapping[str, str] | None = None,
        hooks: Mapping[str, list[HookMatcher]] | None = None,
        extra_args: Mapping[str, str | None] | None = None,
        **fields: Any,
    ) -> ClaudeAgentOptions:
        """Returns the options of one client.

        Args:
            model: The model alias.
            effort: The effort level, fixed for the client's lifetime.
            system_prompt: The absolute path of the file holding the system prompt.
            cwd: The absolute working directory of the CLI process.
            persist: Whether the CLI keeps the session's transcript.
            settings: The file that receives the deny rules of `access` (mode 0o600) for a session
                with file tools, whose every file-tool call `FolderPolicyHook` then judges.
            access: The path rules of this session; None takes the factory's.
            env: Further environment variables of the CLI process.
            hooks: The session's own hooks by event, run after the folder policy.
            extra_args: Further CLI flags.
            **fields: Further fields of `ClaudeAgentOptions`.

        Returns:
            The client options.

        Raises:
            ValueError: `system_prompt` or `cwd` is a relative path.
        """
        for name, path in (("system_prompt", system_prompt), ("cwd", cwd)):
            if not path.is_absolute():
                raise ValueError(f"{name} {path} is a relative path")
        tool_ms = str(round(self._config.tool_timeout_s * 1000))
        variables = {
            "CLAUDE_CODE_ENTRYPOINT": ENTRYPOINT,
            "CLAUDE_CODE_DISABLE_ATTACHMENTS": "1",
            "ENABLE_CLAUDEAI_MCP_SERVERS": "false",
            "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
            "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1",
            "BASH_DEFAULT_TIMEOUT_MS": tool_ms,
            "BASH_MAX_TIMEOUT_MS": tool_ms,
            "MCP_TOOL_TIMEOUT": tool_ms,
            **(env or {}),
        }
        flags = dict(extra_args or {})
        if not persist:
            variables["CLAUDE_CODE_SKIP_PROMPT_HISTORY"] = "1"
            flags["no-session-persistence"] = None
        if self._config.config_dir is not None:
            variables["CLAUDE_CONFIG_DIR"] = str(self._config.config_dir)
        matchers = dict(hooks or {})
        if settings is not None:
            access = access or self._access
            _write_settings(settings, access)
            folder_policy = HookMatcher(
                matcher="Read|Glob|Grep|Write|Edit|NotebookEdit",
                hooks=[FolderPolicyHook(access)],
                on_failure="block",
            )
            matchers["PreToolUse"] = [folder_policy, *matchers.get("PreToolUse", [])]
        return ClaudeAgentOptions(
            model=model,
            effort=effort,
            system_prompt={"type": "file", "path": str(system_prompt)},
            cwd=cwd,
            strict_mcp_config=True,
            setting_sources=[],
            env=variables,
            settings=str(settings) if settings else None,
            extra_args=flags,
            hooks=matchers or None,
            forward_subagent_text=True,
            max_buffer_size=MAX_BUFFER_SIZE,
            **fields,
        )


def _write_settings(path: Path, access: Access):
    path.parent.mkdir(parents=True, exist_ok=True)
    rules = {"permissions": {"deny": access.cli_rules()}}
    path.write_text(json.dumps(rules, indent=2) + "\n", encoding="utf-8")
    os.chmod(path, 0o600)
