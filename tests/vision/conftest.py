from pathlib import Path

import pytest

from jarvis.vision.model_files import VisionModelFiles

MODELS_DIR = Path(__file__).resolve().parents[2] / "models"


@pytest.fixture(scope="session")
def vision_models_dir() -> Path:
    """Returns `models/`, holding the three vision model files, downloaded on first use."""
    VisionModelFiles(MODELS_DIR).ensure()
    return MODELS_DIR
