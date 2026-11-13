import inspect
from pathlib import Path

from claude_agent_sdk import create_sdk_mcp_server

from jarvis.sdk.client_factory import ClientFactory
from jarvis.workers.worker_options import WorkerOptions

GATEWAY_KEYWORDS = {
    "system_prompt",
    "cwd",
    "tools",
    "read_roots",
    "write_roots",
    "writes",
    "trusted",
    "settings",
    "deny",
    "max_budget_usd",
    "worker_mcp",
    "mcp_tools",
    "model",
    "loop_guard",
}


def test_the_options_dump_as_gateway_keywords():
    options = WorkerOptions(
        effort="high",
        job_id="K-1",
        system_prompt=Path("/notes/system.md"),
        cwd=Path("/notes"),
        tools=["Read", "Glob", "Grep"],
        read_roots=[Path("/wiki")],
        write_roots=[Path("/out")],
        writes=True,
        trusted=True,
        settings=Path("/notes/settings.json"),
        deny=["**/.env"],
        max_budget_usd=2.0,
        worker_mcp=create_sdk_mcp_server("jarvis"),
        mcp_tools=["think", "recall_deep"],
        model="sonnet",
        loop_guard=False,
    )
    keywords = set(options.model_dump(exclude={"effort", "job_id"}))
    parameters = set(inspect.signature(ClientFactory.options).parameters)
    assert keywords <= parameters
    assert keywords == GATEWAY_KEYWORDS
