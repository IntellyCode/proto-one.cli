import urllib.request
from pathlib import Path

from loguru import logger

FACE_MODEL = "face_landmarker.task"
POSE_MODEL = "pose_landmarker_lite.task"
AFFECT_MODEL = "enet_b0_8_va_mtl.onnx"
MODEL_URLS = {
    FACE_MODEL: "https://storage.googleapis.com/mediapipe-models/face_landmarker/"
    "face_landmarker/float16/latest/face_landmarker.task",
    POSE_MODEL: "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
    "pose_landmarker_lite/float16/latest/pose_landmarker_lite.task",
    AFFECT_MODEL: "https://github.com/sb-ai-lab/EmotiEffLib/raw/main/models/"
    "affectnet_emotions/onnx/enet_b0_8_va_mtl.onnx",
}


class VisionModelFiles:
    """The three vision model files under `models_dir`, downloaded when absent or empty."""

    def __init__(self, models_dir: Path):
        self._models_dir = models_dir

    def ensure(self) -> dict[str, Path]:
        """Downloads each absent or empty model file and returns every file name with its path.

        A download lands under a `.part` name and is renamed once complete.

        Raises:
            RuntimeError: A download finishes empty.
        """
        self._models_dir.mkdir(parents=True, exist_ok=True)
        paths = {}
        for name, url in MODEL_URLS.items():
            path = self._models_dir / name
            if not path.exists() or path.stat().st_size == 0:
                logger.info("Downloading {} from {}", name, url)
                part = path.with_name(name + ".part")
                urllib.request.urlretrieve(url, part)
                if part.stat().st_size == 0:
                    raise RuntimeError(f"Download of {name} from {url} is empty")
                part.replace(path)
            paths[name] = path
        return paths
