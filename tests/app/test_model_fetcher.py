import huggingface_hub
import pytest

from jarvis.app import model_fetcher
from jarvis.app.model_fetcher import MODEL_NAMES, ModelFetcher
from jarvis.audio import streaming_transcriber
from jarvis.config import JarvisConfig
from jarvis.machine.machine import Machine
from jarvis.memory import embedder
from jarvis.speech import qwen_tts_engine
from jarvis.speech.pocket_tts_engine import PocketTtsEngine
from tests.rig.computer import computer


def fetcher(config: JarvisConfig) -> ModelFetcher:
    real = embedder.Embedder(config.memory.embed_model, config.paths.models_dir)
    return ModelFetcher(config, computer(config, embedder=real))


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple]:
    calls: list[tuple] = []

    def snapshot_download(repo_id, **kwargs):
        calls.append(("snapshot_download", repo_id, kwargs))

    monkeypatch.setattr(model_fetcher, "snapshot_download", snapshot_download)
    monkeypatch.setattr(
        PocketTtsEngine, "load", lambda self: calls.append(("load", "pocket", self._voice))
    )
    return calls


def test_fetches_every_model_into_models_dir(config: JarvisConfig, calls: list[tuple]):
    models = config.paths.models_dir
    fetcher(config).fetch(MODEL_NAMES)
    assert calls == [
        (
            "snapshot_download",
            "mlx-community/parakeet-tdt-0.6b-v3",
            {
                "revision": streaming_transcriber.PARAKEET_REVISION,
                "local_dir": models / "parakeet-tdt-0.6b-v3",
            },
        ),
        (
            "snapshot_download",
            "mlx-community/embeddinggemma-300m-bf16",
            {"revision": embedder.EMBED_REVISION, "cache_dir": models},
        ),
        ("load", "pocket", "stuart_bell"),
        (
            "snapshot_download",
            "mlx-community/Qwen3-TTS-12Hz-0.6B-Base-8bit",
            {"revision": qwen_tts_engine.QWEN["small"][1], "cache_dir": models},
        ),
    ]


def test_qwen_size_large_fetches_the_larger_snapshot(base_config: JarvisConfig, calls: list[tuple]):
    config = base_config.model_copy(
        update={"tts": base_config.tts.model_copy(update={"qwen_size": "large"})}
    )
    fetcher(config).fetch(["qwen"])
    assert calls == [
        (
            "snapshot_download",
            "mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit",
            {
                "revision": "e7dd0585652209fa0d7783659aad4e8a324de11c",
                "cache_dir": config.paths.models_dir,
            },
        )
    ]


def test_an_unknown_name_raises_before_any_download(config: JarvisConfig, calls: list[tuple]):
    with pytest.raises(ValueError, match="Unknown model names"):
        fetcher(config).fetch(["parakeet", "whisper"])
    assert calls == []


def test_present_and_listing_read_the_folders_the_downloads_fill(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch, tmp_path
):
    monkeypatch.setattr(huggingface_hub.constants, "HF_HUB_CACHE", str(tmp_path / "hub"))
    models = config.paths.models_dir
    tts = config.tts.model_copy(update={"qwen_small_model": models / "qwen-small"})
    config = config.model_copy(update={"tts": tts})
    listed = fetcher(config)
    assert listed.required() == ["parakeet", "embedder", "pocket-tts"]
    assert [listed.present(name) for name in MODEL_NAMES] == [False] * 4
    (models / "parakeet-tdt-0.6b-v3").mkdir(parents=True)
    assert listed.present("parakeet")
    assert listed.listing(["parakeet", "qwen"]) == [
        f"parakeet: present, {models / 'parakeet-tdt-0.6b-v3'}, "
        f"from {streaming_transcriber.PARAKEET_REPO}",
        f"qwen: missing, {tts.qwen_model}, from {qwen_tts_engine.QWEN['small'][0]}",
    ]


def test_qwen_is_required_while_the_engine_is_qwen(config: JarvisConfig):
    qwen = config.model_copy(update={"tts": config.tts.model_copy(update={"engine": "qwen"})})
    assert fetcher(qwen).required() == MODEL_NAMES


def test_an_empty_machine_needs_the_voice_alone(config: JarvisConfig):
    assert ModelFetcher(config, Machine()).required() == ["pocket-tts"]
