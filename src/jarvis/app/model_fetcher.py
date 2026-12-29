from huggingface_hub import snapshot_download
from loguru import logger

from jarvis.audio.streaming_transcriber import StreamingTranscriber
from jarvis.config import JarvisConfig
from jarvis.contracts.records.weights import Weights
from jarvis.machine.machine import Machine
from jarvis.memory.embedder import Embedder
from jarvis.speech.pocket_tts_engine import PocketTtsEngine
from jarvis.speech.qwen_tts_engine import QwenTtsEngine

MODEL_NAMES = [
    StreamingTranscriber.NAME,
    Embedder.NAME,
    PocketTtsEngine.NAME,
    QwenTtsEngine.NAME,
]


class ModelFetcher:
    """Downloads the local model weights by name.

    `weights` holds the `Weights` each engine names: the recogniser and the embedder of
    `machine`, where it has them, and both voices. A download fills the engine's folder, its
    Hugging Face cache, or whatever loading the engine fills; files already present are kept, and
    a snapshot takes the pinned revision. `required` names the models the configuration uses.
    `present` and `listing` read the folders and download nothing.
    """

    def __init__(self, config: JarvisConfig, machine: Machine) -> None:
        engines = (machine.recognizer, machine.embedder)
        self.weights: list[Weights] = [
            *(engine.weights for engine in engines if engine is not None),
            PocketTtsEngine.weights(config.tts),
            QwenTtsEngine.weights(config.tts, config.paths.models_dir),
        ]

    def required(self) -> list[str]:
        """Returns the model names the configuration needs."""
        return [weights.name for weights in self.weights if weights.needed]

    def present(self, name: str) -> bool:
        """Returns whether the folder that the download of `name` fills exists."""
        return self._named(name).folder.exists()

    def listing(self, names: list[str]) -> list[str]:
        """Returns one line per name: its state, its folder and its source repository."""
        lines = []
        for weights in map(self._named, names):
            state = "present" if weights.folder.exists() else "missing"
            lines.append(f"{weights.name}: {state}, {weights.folder}, from {weights.repo}")
        return lines

    def fetch(self, names: list[str]) -> None:
        """Downloads the weights of each name in `names`.

        Raises:
            ValueError: A name is no engine of this computer; nothing downloads.
        """
        for weights in [self._named(name) for name in names]:
            logger.info("Fetching {}", weights.name)
            if weights.load is not None:
                weights.load()
            elif weights.cache is not None:
                snapshot_download(weights.repo, revision=weights.revision, cache_dir=weights.cache)
            else:
                snapshot_download(weights.repo, revision=weights.revision, local_dir=weights.folder)

    def _named(self, name: str) -> Weights:
        for weights in self.weights:
            if weights.name == name:
                return weights
        raise ValueError(f"Unknown model names {[name]}")
