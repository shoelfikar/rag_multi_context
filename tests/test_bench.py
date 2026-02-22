import numpy as np
import pytest

from eval import bench
from rag import search


def test_ndcg_matches_the_hand_count():
    assert bench.ndcg(["a", "b", "c"], {"a"}) == 1
    assert bench.ndcg(["x", "a"], {"a"}) == pytest.approx(0.6309, abs=1e-4)  # 1 / log2(3)
    # (1 + 1/log2(4)) / (1 + 1/log2(3))
    assert bench.ndcg(["a", "x", "b"], {"a", "b"}) == pytest.approx(1.5 / 1.6309, abs=1e-4)
    assert bench.ndcg([*"0123456789", "a"], {"a"}) == 0


def test_interval_separates_a_real_difference_from_noise():
    noise = np.random.default_rng(1).normal(0, 0.3, 900)
    noise -= noise.mean()
    low, high = bench.interval(noise, 4)
    assert low < 0 < high
    assert bench.interval(noise + 0.1, 4)[0] > 0
    single = bench.interval(noise, 1)
    assert low < single[0] and high > single[1]


def test_each_question_is_scored_against_its_own_documents(documents, monkeypatch):
    task = (
        {"q1": "paspor naga", "q2": "pajak kucing"},
        {"d1": ("", "pajak kucing ungu"), "d2": ("Judul", "paspor naga hijau")},
        {"q1": {"d2"}, "q2": {"d2"}},
    )
    model = search.Model("tes", 512, "{text}", "{title}\n{text}")
    assert bench.prompts(model, task)[1] == ["pajak kucing ungu", "Judul\npaspor naga hijau"]
    assert bench.scores(model, task) == pytest.approx([1, 0.6309], abs=1e-4)
