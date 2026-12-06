import pytest

from jarvis.app import model_fetcher
from jarvis.app.model_fetcher import MODEL_NAMES, ModelFetcher
from jarvis.config import JarvisConfig


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple]:
    calls: list[tuple] = []

    class Recorder:
        def __init__(self, *args):
            calls.append((type(self).__name__, *args))

        def load(self):
            calls.append(("load",))

        def ensure(self):
            calls.append(("ensure",))

    def snapshot_download(repo_id, **kwargs):
        calls.append(("snapshot_download", repo_id, kwargs))

    monkeypatch.setattr(model_fetcher, "snapshot_download", snapshot_download)
    monkeypatch.setattr(model_fetcher, "PocketTtsEngine", type("PocketTtsEngine", (Recorder,), {}))
    return calls


def test_fetches_every_model_into_models_dir(config: JarvisConfig, calls: list[tuple]):
    models = config.paths.models_dir
    ModelFetcher(config).fetch(MODEL_NAMES)
    assert calls == [
        (
            "snapshot_download",
            "mlx-community/parakeet-tdt-0.6b-v3",
            {
                "revision": model_fetcher.PARAKEET_REVISION,
                "local_dir": models / "parakeet-tdt-0.6b-v3",
            },
        ),
        (
            "snapshot_download",
            "mlx-community/embeddinggemma-300m-bf16",
            {"revision": model_fetcher.EMBED_REVISION, "cache_dir": models},
        ),
        ("PocketTtsEngine", "stuart_bell", 2),
        ("load",),
        (
            "snapshot_download",
            "mlx-community/Qwen3-TTS-12Hz-0.6B-Base-8bit",
            {
                "revision": model_fetcher.QWEN["small"][1],
                "cache_dir": models,
            },
        ),
    ]


def test_qwen_size_large_fetches_the_larger_snapshot(base_config: JarvisConfig, calls: list[tuple]):
    config = base_config.model_copy(
        update={"tts": base_config.tts.model_copy(update={"qwen_size": "large"})}
    )
    ModelFetcher(config).fetch(["qwen"])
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


def test_fetches_only_the_named_models(config: JarvisConfig, calls: list[tuple]):
    ModelFetcher(config).fetch(["embedder"])
    assert calls == [
        (
            "snapshot_download",
            "mlx-community/embeddinggemma-300m-bf16",
            {"revision": model_fetcher.EMBED_REVISION, "cache_dir": config.paths.models_dir},
        ),
    ]


def test_an_unknown_name_raises_before_any_download(config: JarvisConfig, calls: list[tuple]):
    with pytest.raises(ValueError, match="Unknown model names"):
        ModelFetcher(config).fetch(["parakeet", "whisper"])
    assert calls == []


def test_snapshot_downloads_pass_the_pinned_revisions(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch
):
    downloads = []

    def snapshot_download(repo_id, **kwargs):
        downloads.append((repo_id, kwargs["revision"]))

    monkeypatch.setattr(model_fetcher, "snapshot_download", snapshot_download)
    ModelFetcher(config).fetch(["parakeet"])
    assert downloads == [(model_fetcher.PARAKEET_REPO, model_fetcher.PARAKEET_REVISION)]


def test_present_and_listing_read_the_folders_the_downloads_fill(
    config: JarvisConfig, monkeypatch: pytest.MonkeyPatch, tmp_path
):
    monkeypatch.setattr(model_fetcher.constants, "HF_HUB_CACHE", str(tmp_path / "hub"))
    models = config.paths.models_dir
    tts = config.tts.model_copy(update={"qwen_small_model": models / "qwen-small"})
    config = config.model_copy(update={"tts": tts})
    fetcher = ModelFetcher(config)
    assert fetcher.required() == model_fetcher.DEFAULT_MODELS
    assert [fetcher.present(name) for name in MODEL_NAMES] == [False] * 4
    (models / "parakeet-tdt-0.6b-v3").mkdir(parents=True)
    assert fetcher.present("parakeet")
    assert fetcher.listing(["parakeet", "qwen"]) == [
        f"parakeet: present, {models / 'parakeet-tdt-0.6b-v3'}, from {model_fetcher.PARAKEET_REPO}",
        f"qwen: missing, {config.tts.qwen_model}, from {model_fetcher.QWEN['small'][0]}",
    ]


def test_qwen_is_required_while_the_engine_is_qwen(config: JarvisConfig):
    qwen = config.model_copy(update={"tts": config.tts.model_copy(update={"engine": "qwen"})})
    assert ModelFetcher(qwen).required() == [*model_fetcher.DEFAULT_MODELS, "qwen"]
