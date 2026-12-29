import os

os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")
"""Keeps onnxruntime, which runs the voice detection, from recording usage for Microsoft; its
telemetry can also spin forever as the process ends."""

__version__ = "0.1.0"
