import re
from pathlib import Path

from jarvis.agents.agent_opener import JARVIS_TOOLS
from jarvis.mac.send_approval import SEND_TOOLS

MAC = Path(__file__).parents[2] / "src" / "jarvis" / "mac"


def test_every_agent_tool_exists_in_the_mac_tool_set():
    defined = {
        name
        for path in MAC.glob("*_tools.py")
        for name in re.findall(r'^\s*"([a-z_]+)",\s*$', path.read_text(), re.M)
    } | {
        name
        for path in MAC.glob("*_tools.py")
        for name in re.findall(r'tool\(\s*"([a-z_]+)"', path.read_text())
    }
    assert JARVIS_TOOLS <= defined


def test_the_agents_cannot_run_page_scripts():
    assert "safari_js" not in JARVIS_TOOLS


def test_no_agent_tool_sends():
    assert not JARVIS_TOOLS & SEND_TOOLS
