from huggingface_hub import snapshot_download
from loguru import logger

from jarvis.audio.speech_input import PARAKEET_DIR
from jarvis.config import JarvisConfig
from jarvis.memory.embedder import Embedder
from jarvis.speech.pocket_tts_engine import PocketTtsEngine
from jarvis.turns.smart_turn_model import MODEL_FILE
from jarvis.vision.model_files import VisionModelFiles

MODEL_NAMES = ["parakeet", "smart-turn", "embedder", "pocket-tts"]
PARAKEET_REPO = "mlx-community/parakeet-tdt-0.6b-v3"
SMART_TURN_REPO = "pipecat-ai/smart-turn-v3"


class ModelFetcher:
    """Downloads the local model weights by name.

    `parakeet` lands in `models_dir/parakeet-tdt-0.6b-v3/` and `smart-turn` as
    `models_dir/smart-turn-v3.2-cpu.onnx`, both through `snapshot_download`; `embedder` fills the
    fastembed cache under `models_dir`; `pocket-tts` loads the Pocket TTS model and voice, which
    fills the Hugging Face cache; `vision`, outside the default `MODEL_NAMES`, downloads the
    three vision model files into `models_dir`. Files already present are kept.
    """

    def __init__(self, config: JarvisConfig):
        self._config = config

    def fetch(self, names: list[str]):
        """Downloads the weights of each name in `names`, a subset of `MODEL_NAMES` and `vision`."""
        models_dir = self._config.paths.models_dir
        for name in names:
            logger.info("Fetching {}", name)
            match name:
                case "parakeet":
                    snapshot_download(PARAKEET_REPO, local_dir=models_dir / PARAKEET_DIR)
                case "smart-turn":
                    snapshot_download(
                        SMART_TURN_REPO, allow_patterns=[MODEL_FILE], local_dir=models_dir
                    )
                case "embedder":
                    Embedder(self._config.memory.embed_model, models_dir).load()
                case "pocket-tts":
                    PocketTtsEngine(
                        self._config.tts.voice, self._config.tts.frames_after_eos
                    ).load()
                case "vision":
                    VisionModelFiles(models_dir).ensure()
