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
    for name in ("Embedder", "PocketTtsEngine", "VisionModelFiles"):
        monkeypatch.setattr(model_fetcher, name, type(name, (Recorder,), {}))
    return calls


def test_the_default_set_leaves_vision_out():
    assert MODEL_NAMES == ["parakeet", "smart-turn", "embedder", "pocket-tts", "speaker"]


def test_fetches_every_model_into_models_dir(config: JarvisConfig, calls: list[tuple]):
    models = config.paths.models_dir
    ModelFetcher(config).fetch([*MODEL_NAMES, "vision"])
    assert calls == [
        (
            "snapshot_download",
            "mlx-community/parakeet-tdt-0.6b-v3",
            {"local_dir": models / "parakeet-tdt-0.6b-v3"},
        ),
        (
            "snapshot_download",
            "pipecat-ai/smart-turn-v3",
            {"allow_patterns": ["smart-turn-v3.2-cpu.onnx"], "local_dir": models},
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
        ("VisionModelFiles", models),
        ("ensure",),
    ]


def test_fetches_only_the_named_models(config: JarvisConfig, calls: list[tuple]):
    ModelFetcher(config).fetch(["vision"])
    assert calls == [("VisionModelFiles", config.paths.models_dir), ("ensure",)]
