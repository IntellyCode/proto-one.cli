import json
import os
import subprocess
import sys

SCRIPT = (
    "import os\n"
    "from jarvis.helpers.helper_channel import HelperChannel\n"
    "channel = HelperChannel()\n"
    "spec = channel.read_spec()\n"
    "print('library noise')\n"
    "channel.ready(mode='x', n=spec['n'])\n"
    "channel.event(key='a')\n"
    "channel.error('bad')\n"
    "channel.failed('worse')\n"
    "for _ in range(200000):\n"
    "    channel.wake()\n"
    "channel.wait_closed()\n"
)


def test_the_channel_reads_the_spec_and_writes_one_json_line_per_report():
    reader, writer = os.pipe()
    try:
        result = subprocess.run(
            [sys.executable, "-c", SCRIPT],
            input=json.dumps({"n": 7, "wake": writer}) + "\n",
            capture_output=True,
            text=True,
            pass_fds=(writer,),
            timeout=30,
        )
    finally:
        os.close(writer)
        os.close(reader)
    assert [json.loads(line) for line in result.stdout.splitlines()] == [
        {"ready": {"mode": "x", "n": 7}},
        {"event": {"key": "a"}},
        {"error": "bad"},
        {"failed": "worse"},
    ]
    assert "library noise" in result.stderr
    assert result.returncode == 0


def test_wait_closed_hands_each_command_line_to_the_callback():
    script = (
        "from jarvis.helpers.helper_channel import HelperChannel\n"
        "channel = HelperChannel()\n"
        "channel.read_spec()\n"
        "channel.wait_closed(lambda command: channel.event(got=command))\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", script],
        input='{}\n{"tap": "request"}\n',
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert [json.loads(line) for line in result.stdout.splitlines()] == [
        {"event": {"got": {"tap": "request"}}}
    ]
