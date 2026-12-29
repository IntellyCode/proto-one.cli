"""The voice detection's library records no usage."""

import subprocess
import sys

CHECK = """
import os, subprocess
import jarvis.audio.vad_model
files = subprocess.run(["lsof", "-p", str(os.getpid())], capture_output=True, text=True).stdout
print("onnxruntime.db" in files)
"""


def test_loading_the_voice_detection_opens_no_telemetry_store():
    done = subprocess.run([sys.executable, "-c", CHECK], capture_output=True, text=True, timeout=25)
    assert done.stdout == "False\n", done.stderr
