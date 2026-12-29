import stat
import sys
from pathlib import Path

from jarvis.mac.chrome.chrome_bridge import ChromeBridge

FAKE = Path(__file__).parent.parent / "fakes" / "fake_chrome_cli.py"


def bridge(tmp_path: Path, empty: int) -> tuple[ChromeBridge, Path]:
    cli = tmp_path / "cli"
    cli.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE}" "$@"\n')
    cli.chmod(cli.stat().st_mode | stat.S_IXUSR)
    counter = tmp_path / "counter"
    env = {"FAKE_CHROME_COUNTER": str(counter), "FAKE_CHROME_EMPTY": str(empty)}
    return ChromeBridge(cli, env, 0.01), counter


async def test_the_local_browser_appears_after_empty_polls(tmp_path: Path):
    chrome, counter = bridge(tmp_path, 3)
    assert await chrome.listed(20.0) is True
    assert len(counter.read_text().splitlines()) == 4


async def test_an_empty_listing_returns_false_at_the_deadline(tmp_path: Path):
    chrome, counter = bridge(tmp_path, 10**6)
    assert await chrome.listed(2.0) is False
    assert counter.exists()


async def test_a_missing_cli_returns_false_at_the_deadline(tmp_path: Path):
    chrome = ChromeBridge(tmp_path / "absent", {}, 0.01)
    assert await chrome.listed(0.5) is False
