import hashlib
import urllib.request

from huggingface_hub import snapshot_download
from loguru import logger

from jarvis.audio.speech_input import PARAKEET_DIR
from jarvis.config import JarvisConfig
from jarvis.memory.embedder import Embedder
from jarvis.people.speaker_embedder import MODEL_FILE as SPEAKER_FILE
from jarvis.people.speaker_embedder import MODEL_URL as SPEAKER_URL
from jarvis.people.speaker_embedder import SPEAKER_SHA256
from jarvis.speech.pocket_tts_engine import PocketTtsEngine
from jarvis.vision.model_files import VisionModelFiles

DEFAULT_MODELS = ["parakeet", "embedder", "pocket-tts", "speaker"]
MODEL_NAMES = [*DEFAULT_MODELS, "qwen", "vision"]
PARAKEET_REPO = "mlx-community/parakeet-tdt-0.6b-v3"
PARAKEET_REVISION = "ed2b7e8c15f9aaa0b5772e2efb986255eaef7e15"
QWEN = {
    "small": (
        "mlx-community/Qwen3-TTS-12Hz-0.6B-Base-8bit",
        "50f45ef0047cde7e84c2ef04326acb8ada2436a7",
    ),
    "large": (
        "mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit",
        "e7dd0585652209fa0d7783659aad4e8a324de11c",
    ),
}


class ModelFetcher:
    """Downloads the local model weights by name.

    `parakeet` lands in `models_dir/parakeet-tdt-0.6b-v3/` through `snapshot_download`; `embedder`
    fills the fastembed cache under `models_dir`; `pocket-tts` loads the Pocket TTS model and
    voice, which fills the Hugging Face cache; `speaker` downloads the CAM++ voiceprint model to
    `models_dir/3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx`; `qwen` downloads the
    Qwen3-TTS snapshot of the size `tts.qwen_size` names into the Hugging Face cache under
    `models_dir`, at the path `tts.qwen_model` names; `vision` downloads the three vision model
    files into `models_dir`. `DEFAULT_MODELS` is the set the default config uses; `qwen` and
    `vision` are optional and download by name. Files already present are kept. Hugging Face
    downloads take the pinned revisions; direct downloads must match their SHA-256.
    """

    def __init__(self, config: JarvisConfig) -> None:
        self._config = config

    def fetch(self, names: list[str]) -> None:
        """Downloads the weights of each name in `names`, a subset of `MODEL_NAMES`.

        Raises:
            ValueError: A name lies outside `MODEL_NAMES`; nothing downloads.
        """
        unknown = [name for name in names if name not in MODEL_NAMES]
        if unknown:
            raise ValueError(f"Unknown model names {unknown}")
        models_dir = self._config.paths.models_dir
        for name in names:
            logger.info("Fetching {}", name)
            match name:
                case "parakeet":
                    snapshot_download(
                        PARAKEET_REPO,
                        revision=PARAKEET_REVISION,
                        local_dir=models_dir / PARAKEET_DIR,
                    )
                case "embedder":
                    Embedder(self._config.memory.embed_model, models_dir).load()
                case "pocket-tts":
                    PocketTtsEngine(
                        self._config.tts.voice, self._config.tts.frames_after_eos
                    ).load()
                case "speaker":
                    target = models_dir / SPEAKER_FILE
                    if not target.exists():
                        models_dir.mkdir(parents=True, exist_ok=True)
                        part = target.with_name(SPEAKER_FILE + ".part")
                        urllib.request.urlretrieve(SPEAKER_URL, part)
                        digest = hashlib.sha256(part.read_bytes()).hexdigest()
                        if digest != SPEAKER_SHA256:
                            part.unlink()
                            raise RuntimeError(
                                f"Download of {SPEAKER_FILE} from {SPEAKER_URL} has SHA-256 "
                                f"{digest}; expected {SPEAKER_SHA256}"
                            )
                        part.replace(target)
                case "qwen":
                    repo, revision = QWEN[self._config.tts.qwen_size]
                    snapshot_download(repo, revision=revision, cache_dir=models_dir)
                case "vision":
                    VisionModelFiles(models_dir).ensure()
