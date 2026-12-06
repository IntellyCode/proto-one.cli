from pathlib import Path

from huggingface_hub import constants, snapshot_download
from loguru import logger

from jarvis.audio.speech_input import PARAKEET_DIR
from jarvis.config import JarvisConfig
from jarvis.memory.embedder import EMBED_MODEL, EMBED_REVISION, EMBED_SNAPSHOT
from jarvis.speech.pocket_tts_engine import PocketTtsEngine

DEFAULT_MODELS = ["parakeet", "embedder", "pocket-tts"]
MODEL_NAMES = [*DEFAULT_MODELS, "qwen"]
PARAKEET_REPO = "mlx-community/parakeet-tdt-0.6b-v3"
POCKET_REPO = "kyutai/pocket-tts-without-voice-cloning"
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
    fills the Hugging Face cache under `models_dir`; `pocket-tts` loads the Pocket TTS model and
    voice, which fills the Hugging Face cache; `qwen` downloads the Qwen3-TTS snapshot of the
    size `tts.qwen_size` names into the Hugging Face cache under `models_dir`, at the path
    `tts.qwen_model` names. `DEFAULT_MODELS` is the set the default config uses; `qwen` is
    optional and downloads by name. Files already present are kept. Hugging Face downloads take
    the pinned revisions. `required` names the models the config needs: `DEFAULT_MODELS`, plus
    `qwen` while `tts.engine` is `qwen`. `present` and `listing` read the folders the downloads
    fill and download nothing; the Pocket TTS weights live in the Hugging Face hub cache.
    """

    def __init__(self, config: JarvisConfig) -> None:
        self._config = config

    def required(self) -> list[str]:
        """Returns the model names the configuration needs."""
        qwen = ["qwen"] if self._config.tts.engine == "qwen" else []
        return [*DEFAULT_MODELS, *qwen]

    def present(self, name: str) -> bool:
        """Returns whether the folder that the download of `name` fills exists."""
        return self._target(name)[0].exists()

    def listing(self, names: list[str]) -> list[str]:
        """Returns one line per name: its state, its folder and its source repository."""
        lines = []
        for name in names:
            path, repo = self._target(name)
            state = "present" if path.exists() else "missing"
            lines.append(f"{name}: {state}, {path}, from {repo}")
        return lines

    def _target(self, name: str) -> tuple[Path, str]:
        models_dir = self._config.paths.models_dir
        match name:
            case "parakeet":
                return models_dir / PARAKEET_DIR, PARAKEET_REPO
            case "embedder":
                return models_dir / EMBED_SNAPSHOT, EMBED_MODEL
            case "pocket-tts":
                repo_folder = "models--" + POCKET_REPO.replace("/", "--")
                return Path(constants.HF_HUB_CACHE) / repo_folder, POCKET_REPO
            case "qwen":
                return self._config.tts.qwen_model, QWEN[self._config.tts.qwen_size][0]
        raise ValueError(f"Unknown model name {name!r}")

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
                    snapshot_download(EMBED_MODEL, revision=EMBED_REVISION, cache_dir=models_dir)
                case "pocket-tts":
                    PocketTtsEngine(
                        self._config.tts.voice, self._config.tts.frames_after_eos
                    ).load()
                case "qwen":
                    repo, revision = QWEN[self._config.tts.qwen_size]
                    snapshot_download(repo, revision=revision, cache_dir=models_dir)
