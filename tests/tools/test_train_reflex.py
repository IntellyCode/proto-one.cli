import json
import zlib
from pathlib import Path

import numpy as np
import pytest
import torch

from jarvis.memory.embedder import CLASSIFICATION
from jarvis.reflex.reflex_features import DIMENSIONS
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
WORDS = ["hello", "there", "are", "you", "remind", "me", "um", "so", "okay", "good", "morning"]


def fake_embed(texts: list[str]) -> np.ndarray:
    """A deterministic vector per text: the counts of its words in 768 hashed buckets."""
    vectors = np.zeros((len(texts), 768), dtype=np.float32)
    for row, text in enumerate(texts):
        for word in text.removeprefix(CLASSIFICATION).split():
            vectors[row, zlib.crc32(word.encode()) % 768] += 1.0
    return vectors


def row(
    number: int, user: str, label: str, source: str, group: str, prev: str | None = None
) -> dict:
    return {
        "id": f"{source}-{number}",
        "source": source,
        "group": group,
        "prev": prev,
        "user": user,
        "label": label,
    }


def write_rows(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(item) + "\n" for item in rows))


@pytest.fixture
def data(tmp_path: Path) -> Path:
    folder = tmp_path / "data" / "reflex" / "v31"
    folder.mkdir(parents=True)
    spoken = {
        "greeting": ["hello there", "good morning", "hello you"],
        "presence_check": ["you there", "are you there"],
        "reminder": ["remind me so", "remind me okay"],
        "silence_unfinished": ["um so", "okay um", "so um"],
    }
    synthetic = [
        row(number, text, label, "synth", f"g-{number}", "Hello, sir." if number % 2 else None)
        for number, (label, text) in enumerate(
            (label, text) for label, texts in spoken.items() for text in texts for _ in range(3)
        )
    ]
    write_rows(folder / "synth_sharp.jsonl", synthetic[:-6])
    write_rows(folder / "synth_cut.jsonl", synthetic[-6:-4])
    write_rows(folder / "synth_twins.jsonl", synthetic[-4:-2])
    write_rows(folder / "synth_long.jsonl", synthetic[-2:])
    real = []
    for number in range(5):
        group = f"C-{number}"
        for position, (text, label) in enumerate(
            [
                ("hello there remind me. good morning", "greeting"),
                ("you there", "presence_check"),
                ("remind me so", "reminder"),
                ("um so", "silence_unfinished"),
                ("okay um", "silence_unfinished"),
            ]
        ):
            real.append(row(number * 5 + position, text, label, "real", group, "Yes, sir."))
    write_rows(folder / "real_sharp.jsonl", real)
    (tmp_path / "preset.yaml").write_text(PRESET)
    return tmp_path


def test_the_run_writes_both_heads_that_the_reflex_reads(data, tmp_path):
    out = tmp_path / "out"
    trained = train_reflex.run(data / "data", out, fake_embed, preset=data / "preset.yaml")
    gate = ReflexHead(out / "reflex_gate.npz")
    head = ReflexHead(out / "reflex_head.npz")
    assert gate.labels == ["silence", "speak"]
    assert head.labels == ["greeting", "presence_check", "reminder", "silence_unfinished"]
    assert head.probabilities(np.zeros(DIMENSIONS, dtype=np.float32)).shape == (4,)
    assert trained.gate == out / "reflex_gate.npz"
    assert trained.head == out / "reflex_head.npz"


def test_the_gate_threshold_is_read_from_the_real_rows_out_of_fold(data, tmp_path):
    trained = train_reflex.run(data / "data", tmp_path / "out", fake_embed, data / "preset.yaml")
    assert 0.0 < trained.chosen.threshold <= 1.0
    assert trained.chosen.false_openers <= train_reflex.FALSE_OPENER_LIMIT
    thresholds = [item.threshold for item in trained.table]
    assert thresholds == sorted(thresholds)
    for item in trained.table:
        assert 0.0 <= item.false_openers <= 1.0
        if item.coverage > 0:
            assert item.family + item.wrong == pytest.approx(1.0)


def test_each_fold_trains_on_every_synthetic_row_and_four_real_fifths(data, tmp_path, monkeypatch):
    sizes: list[int] = []
    fit = train_reflex.fit

    def recording(features, *args):
        sizes.append(len(features))
        return fit(features, *args)

    monkeypatch.setattr(train_reflex, "fit", recording)
    train_reflex.run(data / "data", tmp_path / "out", fake_embed, data / "preset.yaml")
    synthetic = 30
    assert sizes[: train_reflex.FOLDS] == [synthetic + 20] * train_reflex.FOLDS
    assert sizes[train_reflex.FOLDS :] == [synthetic + 25]


def test_the_gate_file_gives_the_sigmoid_of_the_nets_gate_and_the_head_file_its_class_softmax(
    data, tmp_path
):
    out = tmp_path / "out"
    train_reflex.run(data / "data", out, fake_embed, data / "preset.yaml")
    gate = ReflexHead(out / "reflex_gate.npz")
    head = ReflexHead(out / "reflex_head.npz")
    net = train_reflex.TwoHeads(DIMENSIONS, 4)
    weights = np.load(out / "reflex_head.npz")
    net.hidden.weight.data = torch.from_numpy(weights["w1"])
    net.hidden.bias.data = torch.from_numpy(weights["b1"])
    net.classes.weight.data = torch.from_numpy(weights["coef"])
    net.classes.bias.data = torch.from_numpy(weights["intercept"])
    gate_weights = np.load(out / "reflex_gate.npz")
    net.gate.weight.data = torch.from_numpy(gate_weights["coef"][1:])
    net.gate.bias.data = torch.from_numpy(gate_weights["intercept"][1:])
    net.eval()
    vector = np.random.default_rng(0).normal(size=DIMENSIONS).astype(np.float32)
    speak, probabilities = train_reflex.predict(net, vector[None])
    assert gate.probabilities(vector)[1] == pytest.approx(speak[0], abs=1e-5)
    assert head.probabilities(vector) == pytest.approx(probabilities[0], abs=1e-5)


def test_the_false_opener_limit_is_five_percent():
    assert train_reflex.FALSE_OPENER_LIMIT == 0.05


def test_the_threshold_leaves_five_percent_of_the_silence_rows_above_it():
    speak = np.concatenate([np.linspace(0.01, 0.99, 100), np.full(10, 0.99)])
    silent = np.concatenate([np.ones(100, dtype=bool), np.zeros(10, dtype=bool)])
    threshold = train_reflex.pick_threshold(speak, silent)
    assert (speak[silent] >= threshold).sum() <= 5
    assert (speak[silent] >= threshold - 0.001).sum() > 5


def test_the_real_rows_carry_their_share_of_the_weight_and_the_classes_balance():
    targets = np.array([0, 0, 0, 1, 0, 1, 1, 1])
    is_real = np.array([False] * 4 + [True] * 4)
    weights = train_reflex.real_share_weights(targets, is_real, 0.5, 2)
    assert weights.sum() == pytest.approx(8.0)
    assert weights[is_real].sum() == pytest.approx(4.0)
    real_zero = weights[(targets == 0) & is_real].sum()
    assert real_zero == pytest.approx(weights[(targets == 1) & is_real].sum())
    assert weights[(targets == 0) & ~is_real].sum() == pytest.approx(
        weights[(targets == 1) & ~is_real].sum()
    )


def test_a_confident_class_plays_its_family_and_an_unsure_one_the_leading_family():
    probabilities = np.array([[0.9, 0.05, 0.05, 0.0], [0.35, 0.3, 0.35, 0.0]])
    top, played = train_reflex.played_families(probabilities, [0, 1, 2], ["wait", "done", "done"])
    assert top.tolist() == [0, 0]
    assert played.tolist() == ["wait", "done"]


def test_the_embeddings_are_cached_and_the_cache_is_reused(data, tmp_path):
    calls: list[list[str]] = []

    def counting(texts: list[str]) -> np.ndarray:
        calls.append(texts)
        return fake_embed(texts)

    train_reflex.run(data / "data", tmp_path / "first", counting, data / "preset.yaml")
    assert (data / "data" / "reflex" / "v31" / "train_emb.npz").exists()
    first = len(calls)
    train_reflex.run(data / "data", tmp_path / "second", counting, data / "preset.yaml")
    assert len(calls) == first


def test_every_distinct_text_is_embedded_once_in_batches(tmp_path):
    seen: list[str] = []

    def recording(texts: list[str]) -> np.ndarray:
        assert len(texts) <= train_reflex.BATCH
        seen.extend(texts)
        return fake_embed(texts)

    texts = [f"{CLASSIFICATION}w{number % 40}" for number in range(100)]
    vectors = train_reflex.embed_texts(texts, tmp_path / "cache.npz", recording)
    assert sorted(seen) == sorted(set(texts))
    assert set(vectors) == set(texts)


def test_a_label_unknown_to_the_preset_stops_the_run(data, tmp_path):
    path = data / "data" / "reflex" / "v31" / "real_sharp.jsonl"
    path.write_text(path.read_text() + json.dumps(row(99, "x", "nonsense", "real", "C-9")) + "\n")
    with pytest.raises(SystemExit, match="nonsense"):
        train_reflex.run(data / "data", tmp_path / "out", fake_embed, data / "preset.yaml")
