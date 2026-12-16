import json
import zlib
from pathlib import Path

import numpy as np
import pytest

from jarvis.memory.embedder import CLASSIFICATION
from jarvis.reflex.reflex_head import ReflexHead
from tools import train_reflex

PRESET = """\
fallbacks:
  done: "Very well, sir."
  wait: "One moment, sir."
  now: "Mm, I see, sir."
classes:
  greeting:
    family: done
    phrases:
      - {text: "Hello, sir.", language: en, time: any}
  presence_check:
    family: done
    phrases:
      - {text: "Yes, sir.", language: en, time: any}
  reminder:
    family: wait
    phrases:
      - {text: "Of course, sir.", language: en, time: any}
  silence_unfinished:
    family: silence
    phrases: []
"""
SPEAKING = ["greeting", "presence_check", "reminder"]
WORDS = ["hello", "there", "are", "you", "remind", "me", "um", "so", "okay", "good", "morning"]


def fake_embed(texts: list[str]) -> np.ndarray:
    """A deterministic vector per text: the counts of its words in 16 hashed buckets."""
    vectors = np.zeros((len(texts), 16), dtype=np.float32)
    for row, text in enumerate(texts):
        for word in text.removeprefix(CLASSIFICATION).split():
            vectors[row, zlib.crc32(word.encode()) % 16] += 1.0
    return vectors


def row(text: str, label: str, conversation: str | None = None) -> dict:
    found = {"text": text, "label": label, "words": len(text.split())}
    if conversation is not None:
        found["conversation_id"] = conversation
    return found


def write_rows(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(item) + "\n" for item in rows))


@pytest.fixture
def data(tmp_path: Path) -> Path:
    folder = tmp_path / "data" / "reflex"
    folder.mkdir(parents=True)
    spoken = {
        "greeting": ["hello there", "good morning", "hello you"],
        "presence_check": ["you there", "are you there"],
        "reminder": ["remind me so", "remind me okay"],
        "silence_unfinished": ["um so", "okay um", "so um"],
    }
    write_rows(
        folder / "synthetic.jsonl",
        [row(text, label) for label, texts in spoken.items() for text in texts for _ in range(3)],
    )
    real = []
    for number in range(5):
        conversation = f"C-{number}"
        real += [
            row("hello there remind me", "greeting", conversation),
            row("you there", "vocative", conversation),
            row("remind me so", "reminder", conversation),
            row("um so", "silence_unfinished", conversation),
            row("okay um", "silence_unfinished", conversation),
        ]
    write_rows(folder / "real.jsonl", real)
    (tmp_path / "preset.yaml").write_text(PRESET)
    return tmp_path


def test_the_run_writes_both_heads_that_the_reflex_reads(data, tmp_path):
    out = tmp_path / "out"
    trained = train_reflex.run(data / "data", out, fake_embed, preset=data / "preset.yaml")
    gate = ReflexHead(out / "reflex_gate.npz")
    head = ReflexHead(out / "reflex_head.npz")
    assert gate.labels == ["silence", "speak"]
    assert head.labels == ["greeting", "presence_check", "reminder", "silence_unfinished"]
    assert trained.gate == out / "reflex_gate.npz"
    assert trained.head == out / "reflex_head.npz"


def test_the_gate_threshold_is_read_from_the_real_rows_out_of_fold(data, tmp_path):
    trained = train_reflex.run(data / "data", tmp_path / "out", fake_embed, data / "preset.yaml")
    assert 0.0 < trained.gate_threshold <= 1.0
    rows = [(threshold, openers) for threshold, openers, _ in trained.table]
    assert [threshold for threshold, _ in rows] == sorted(threshold for threshold, _ in rows)
    assert all(0.0 <= openers <= 1.0 for _, openers in rows)


def test_each_fold_trains_on_four_fifths_of_the_real_rows_and_scores_the_held_out_fifth(
    data, tmp_path, monkeypatch
):
    sizes: list[int] = []
    fit = train_reflex.fit

    def recording(features, targets):
        sizes.append(len(features))
        return fit(features, targets)

    monkeypatch.setattr(train_reflex, "fit", recording)
    train_reflex.run(data / "data", tmp_path / "out", fake_embed, data / "preset.yaml")
    assert sizes[: train_reflex.FOLDS] == [30 + 20] * train_reflex.FOLDS
    assert sizes[train_reflex.FOLDS :] == [30 + 25] * 2


def test_the_false_opener_limit_is_five_percent():
    assert train_reflex.FALSE_OPENER_LIMIT == 0.05


def test_the_vocative_rows_are_read_as_presence_check(data, tmp_path):
    rows = train_reflex.read_rows(data / "data" / "reflex" / "real.jsonl")
    assert "vocative" not in {item["label"] for item in rows}
    assert any(item["label"] == "presence_check" for item in rows)


def test_the_embeddings_are_cached_and_the_cache_is_reused(data, tmp_path):
    calls: list[list[str]] = []

    def counting(texts: list[str]) -> np.ndarray:
        calls.append(texts)
        return fake_embed(texts)

    train_reflex.run(data / "data", tmp_path / "first", counting, data / "preset.yaml")
    cache = data / "data" / "reflex" / "emb.npz"
    assert cache.exists()
    first = len(calls)
    train_reflex.run(data / "data", tmp_path / "second", counting, data / "preset.yaml")
    assert len(calls) == first


def test_a_long_text_is_embedded_as_its_first_and_last_175_words(tmp_path):
    words = [f"w{number}" for number in range(400)]
    seen: list[str] = []

    def recording(texts: list[str]) -> np.ndarray:
        seen.extend(texts)
        return fake_embed(texts)

    train_reflex.embed_windows([" ".join(words)], tmp_path / "cache.npz", recording)
    [window] = seen
    assert window == CLASSIFICATION + " ".join(words[:175] + words[-175:])


def test_a_label_unknown_to_the_preset_stops_the_run(data, tmp_path):
    path = data / "data" / "reflex" / "real.jsonl"
    path.write_text(path.read_text() + json.dumps(row("x", "nonsense", "C-9")) + "\n")
    with pytest.raises(SystemExit, match="nonsense"):
        train_reflex.run(data / "data", tmp_path / "out", fake_embed, data / "preset.yaml")
