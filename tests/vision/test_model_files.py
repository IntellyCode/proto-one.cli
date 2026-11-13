import hashlib

import pytest

from jarvis.vision import model_files
from jarvis.vision.model_files import MODEL_URLS, VisionModelFiles


@pytest.fixture(autouse=True)
def pinned(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(
        model_files,
        "MODEL_SHA256",
        {name: hashlib.sha256(b"w").hexdigest() for name in MODEL_URLS},
    )


def fake_download(content: bytes, calls: list[str]):
    def retrieve(url, path):
        calls.append(url)
        path.write_bytes(content)

    return retrieve


def test_downloads_absent_files_once(tmp_path, monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(model_files.urllib.request, "urlretrieve", fake_download(b"w", calls))
    files = VisionModelFiles(tmp_path / "models")
    paths = files.ensure()
    assert sorted(calls) == sorted(MODEL_URLS.values())
    assert paths == {name: tmp_path / "models" / name for name in MODEL_URLS}
    assert all(p.read_bytes() == b"w" for p in paths.values())
    assert files.ensure() == paths
    assert len(calls) == 3
    assert sorted(p.name for p in (tmp_path / "models").iterdir()) == sorted(MODEL_URLS)


def test_replaces_only_empty_files(tmp_path, monkeypatch):
    calls: list[str] = []
    monkeypatch.setattr(model_files.urllib.request, "urlretrieve", fake_download(b"w", calls))
    names = list(MODEL_URLS)
    (tmp_path / names[0]).write_bytes(b"kept")
    (tmp_path / names[1]).write_bytes(b"")
    paths = VisionModelFiles(tmp_path).ensure()
    assert calls == [MODEL_URLS[names[1]], MODEL_URLS[names[2]]]
    assert paths[names[0]].read_bytes() == b"kept"


def test_empty_download_raises(tmp_path, monkeypatch):
    monkeypatch.setattr(model_files.urllib.request, "urlretrieve", fake_download(b"", []))
    with pytest.raises(RuntimeError):
        VisionModelFiles(tmp_path).ensure()


def test_a_download_with_another_digest_is_refused_and_removed(tmp_path, monkeypatch):
    name = next(iter(MODEL_URLS))
    monkeypatch.setitem(
        model_files.MODEL_SHA256, name, hashlib.sha256(b"y").hexdigest()
    )
    monkeypatch.setattr(model_files.urllib.request, "urlretrieve", fake_download(b"w", []))
    with pytest.raises(RuntimeError):
        VisionModelFiles(tmp_path / "models").ensure()
    assert not (tmp_path / "models" / name).exists()
    assert not list((tmp_path / "models").glob("*.part"))


def test_a_download_with_the_pinned_digest_lands(tmp_path, monkeypatch):
    monkeypatch.setattr(model_files.urllib.request, "urlretrieve", fake_download(b"w", []))
    paths = VisionModelFiles(tmp_path / "models").ensure()
    assert all(path.read_bytes() == b"w" for path in paths.values())
