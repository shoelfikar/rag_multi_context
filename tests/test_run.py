from types import SimpleNamespace

import pytest

import numpy as np
from eval import run

QUESTION = {"sources": [{"file": "a.pdf", "page": 7}]}


def hit(file, *pages):
    return {"file": file, "pages": list(pages)}


def test_rank_is_the_first_chunk_on_the_right_page():
    hits = [hit("a.pdf", 6), hit("b.pdf", 7), hit("a.pdf", 6, 7), hit("a.pdf", 7)]
    assert run.rank(QUESTION, hits) == 3
    assert run.rank(QUESTION, hits[:2]) is None
    assert run.rank(QUESTION, [hit("b.pdf", 1)] * 10 + hits) is None


def test_score_matches_a_hand_count():
    # id-en: peringkat 1, 4, 6 -> 2 dari 3 di lima teratas, MRR (1 + 1/4 + 1/6) / 3
    # en-en: peringkat 2, tidak ditemukan -> 1 dari 2, MRR (1/2) / 2
    result = run.score([("id-en", 1), ("en-en", 2), ("id-en", 4), ("en-en", None), ("id-en", 6)])
    assert (result["id-en"]["found"], result["id-en"]["total"]) == (2, 3)
    assert result["id-en"]["mrr"] == pytest.approx(0.4722, abs=1e-4)
    assert (result["en-en"]["recall"], result["en-en"]["mrr"]) == (0.5, 0.25)
    assert (result["semua"]["found"], result["semua"]["total"]) == (3, 5)
    assert result["semua"]["recall"] == 0.6
    assert result["semua"]["mrr"] == pytest.approx(0.3833, abs=1e-4)


def test_short_chunks_join_the_next_one(monkeypatch):
    chunks = [("judul", 1), ("bab satu", 1), ("isi " * 200, 2), ("pasal dua " * 100, 3)]
    monkeypatch.setattr(run, "structured", lambda path: [{"text": t, "pages": [p]} for t, p in chunks])
    result = run.merged("a.pdf")
    assert [c["pages"] for c in result] == [[1, 2], [3]]
    assert result[0]["text"].startswith("judul\nbab satu\nisi")
    assert all(c["size"] <= run.ingest.MAX_TOKENS for c in result)


def test_fixed_windows_overlap_and_lose_nothing(monkeypatch, tmp_path):
    words = [f"kata{i}" for i in range(900)]
    items = [
        SimpleNamespace(label="text", text=" ".join(words[i : i + 100]), prov=[SimpleNamespace(page_no=i // 300 + 1)])
        for i in range(0, 900, 100)
    ]
    document = SimpleNamespace(iterate_items=lambda: [(item, 0) for item in items])
    monkeypatch.setattr(run.ingest, "read", lambda *_: document)
    (tmp_path / "a.pdf").write_text("x")
    result = run.fixed(tmp_path / "a.pdf")
    texts = [c["text"].split() for c in result]
    assert dict.fromkeys(w for text in texts for w in text) == dict.fromkeys(words)
    assert all(a[-1] in b and a[0] not in b for a, b in zip(texts, texts[1:]))
    assert (result[0]["pages"][0], result[-1]["pages"][-1]) == (1, 3)
    assert all(run.tokens(c["text"]) <= run.ingest.MAX_TOKENS for c in result)


def test_hybrid_finds_the_exact_word_and_skips_a_file():
    vectors = np.eye(3, dtype=np.float32)
    table = run.keyword_table(["tarif cukai", "izin tinggal", "bea meterai"], vectors, ["a", "b", "c"])
    # Vektornya menunjuk baris 0, kata kuncinya baris 2; keduanya harus mengalahkan baris 1.
    query = np.array([0.9, 0.1, 0.0], dtype=np.float32)
    assert set(run.hybrid(table, "meterai", query)[:2]) == {0, 2}
    assert 2 not in run.hybrid(table, "meterai", query, skip="c")
