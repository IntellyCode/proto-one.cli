import hashlib
from pathlib import Path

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

    def urlretrieve(url, path):
        calls.append(("urlretrieve", url, path.name))
        path.write_bytes(b"onnx")

    monkeypatch.setattr(model_fetcher, "snapshot_download", snapshot_download)
    monkeypatch.setattr(model_fetcher.urllib.request, "urlretrieve", urlretrieve)
    monkeypatch.setattr(
        model_fetcher, "SPEAKER_SHA256", hashlib.sha256(b"onnx").hexdigest()
    )
    for name in ("Embedder", "PocketTtsEngine", "VisionModelFiles"):
        monkeypatch.setattr(model_fetcher, name, type(name, (Recorder,), {}))
    return calls


def test_the_default_set_leaves_vision_out():
    assert MODEL_NAMES == ["parakeet", "smart-turn", "embedder", "pocket-tts", "speaker", "qwen"]


def test_fetches_every_model_into_models_dir(config: JarvisConfig, calls: list[tuple]):
    models = config.paths.models_dir
    ModelFetcher(config).fetch([*MODEL_NAMES, "vision"])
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
            "pipecat-ai/smart-turn-v3",
            {
                "revision": model_fetcher.SMART_TURN_REVISION,
                "allow_patterns": ["smart-turn-v3.2-cpu.onnx"],
                "local_dir": models,
            },
        ),
        ("Embedder", "nomic-ai/nomic-embed-text-v1.5", models),
        ("load",),
        ("PocketTtsEngine", "stuart_bell", 2),
        ("load",),
        (
            "urlretrieve",
            "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/"
            "3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx",
            "3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx.part",
        ),
        (
            "snapshot_download",
            "mlx-community/Qwen3-TTS-12Hz-0.6B-Base-8bit",
            {
                "revision": model_fetcher.QWEN_REVISION,
                "cache_dir": models,
            },
        ),
        ("VisionModelFiles", models),
        ("ensure",),
    ]


def test_fetches_only_the_named_models(config: JarvisConfig, calls: list[tuple]):
    ModelFetcher(config).fetch(["vision"])
    assert calls == [("VisionModelFiles", config.paths.models_dir), ("ensure",)]


def test_an_unknown_name_raises_before_any_download(
    config: JarvisConfig, calls: list[tuple]
):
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
    ModelFetcher(config).fetch(["parakeet", "smart-turn"])
    assert downloads == [
        (model_fetcher.PARAKEET_REPO, model_fetcher.PARAKEET_REVISION),
        (model_fetcher.SMART_TURN_REPO, model_fetcher.SMART_TURN_REVISION),
    ]


@pytest.mark.parametrize("engine", ["pocket", "qwen"])
def test_the_qwen_download_lands_the_snapshot_at_the_configured_path(
    base_config: JarvisConfig, calls: list[tuple], engine: str
):
    tts = base_config.tts.model_copy(update={"engine": engine})
    model_config = base_config.model_copy(update={"tts": tts})
    ModelFetcher(model_config).fetch(["qwen"])
    models = model_config.paths.models_dir
    assert calls == [
        (
            "snapshot_download",
            model_fetcher.QWEN_REPO,
            {"revision": model_fetcher.QWEN_REVISION, "cache_dir": models},
        )
    ]
    layout = Path("models--mlx-community--Qwen3-TTS-12Hz-0.6B-Base-8bit")
    assert (
        models / layout / "snapshots" / model_fetcher.QWEN_REVISION
        == model_config.tts.qwen_model
    )


@pytest.mark.parametrize("engine", ["pocket", "qwen"])
def test_a_bare_fetch_downloads_qwen_under_either_engine(
    config: JarvisConfig, calls: list[tuple], engine: str
):
    tts = config.tts.model_copy(update={"engine": engine})
    ModelFetcher(config.model_copy(update={"tts": tts})).fetch(MODEL_NAMES)
    assert (
        "snapshot_download",
        model_fetcher.QWEN_REPO,
        {"revision": model_fetcher.QWEN_REVISION, "cache_dir": config.paths.models_dir},
    ) in calls


def at_models(base_config: JarvisConfig, models_dir) -> JarvisConfig:
    return base_config.model_copy(
        update={"paths": base_config.paths.model_copy(update={"models_dir": models_dir})}
    )


def test_a_speaker_download_with_another_digest_is_refused_and_removed(
    base_config: JarvisConfig, tmp_path, monkeypatch: pytest.MonkeyPatch
):
    def urlretrieve(url, path):
        path.write_bytes(b"x")

    monkeypatch.setattr(model_fetcher.urllib.request, "urlretrieve", urlretrieve)
    monkeypatch.setattr(
        model_fetcher, "SPEAKER_SHA256", hashlib.sha256(b"y").hexdigest()
    )
    models = tmp_path / "models"
    with pytest.raises(RuntimeError):
        ModelFetcher(at_models(base_config, models)).fetch(["speaker"])
    assert not (models / model_fetcher.SPEAKER_FILE).exists()
    assert not list(models.glob("*.part"))


def test_a_speaker_download_with_the_pinned_digest_lands(
    base_config: JarvisConfig, tmp_path, monkeypatch: pytest.MonkeyPatch
):
    def urlretrieve(url, path):
        path.write_bytes(b"x")

    monkeypatch.setattr(model_fetcher.urllib.request, "urlretrieve", urlretrieve)
    monkeypatch.setattr(
        model_fetcher, "SPEAKER_SHA256", hashlib.sha256(b"x").hexdigest()
    )
    models = tmp_path / "models"
    ModelFetcher(at_models(base_config, models)).fetch(["speaker"])
    assert (models / model_fetcher.SPEAKER_FILE).read_bytes() == b"x"
