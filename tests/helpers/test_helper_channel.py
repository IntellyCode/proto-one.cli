import json
import subprocess
import sys

SCRIPT = (
    "from jarvis.helpers.helper_channel import HelperChannel\n"
    "channel = HelperChannel()\n"
    "spec = channel.read_spec()\n"
    "print('library noise')\n"
    "channel.ready(mode='x', n=spec['n'])\n"
    "channel.event(key='a')\n"
    "channel.error('bad')\n"
    "channel.failed(next(channel.lines()).strip())\n"
    "channel.wake()\n"
    "channel.wait_closed()\n"
)

FLOOD = (
    "from jarvis.helpers.helper_channel import HelperChannel\n"
    "channel = HelperChannel()\n"
    "for _ in range(200000):\n"
    "    channel.wake()\n"
    "print('flooded')\n"
)


def test_the_channel_reads_the_spec_and_writes_one_json_line_per_report():
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        input=b'{"n": 7}\nworse\n',
        capture_output=True,
        timeout=30,
    )
    lines, _, after = result.stdout.rpartition(b"\n")
    assert [json.loads(line) for line in lines.split(b"\n")] == [
        {"ready": {"mode": "x", "n": 7}},
        {"event": {"key": "a"}},
        {"error": "bad"},
        {"failed": "worse"},
    ]
    assert after == b"\0"
    assert b"library noise" in result.stderr
    assert result.returncode == 0


def test_a_full_pipe_drops_wake_bytes_and_returns():
    child = subprocess.Popen(
        [sys.executable, "-c", FLOOD],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        assert child.stderr.readline() == b"flooded\n"
    finally:
        child.kill()
        child.communicate()
