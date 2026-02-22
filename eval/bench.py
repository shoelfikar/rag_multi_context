"""Bandingkan model embedding dengan Gemini pada soal dari luar proyek: nDCG@10 per soal.

Pakai: uv run --env-file .env python -m eval.bench <batas dolar> [<model> ...]
Batas 0 hanya menghitung biayanya. Embedding tersimpan di data/bench, jadi bisa dilanjutkan.
"""

import json
import math
import os
import sys

import numpy as np
import pyarrow.parquet as parquet
from huggingface_hub import hf_hub_download

from rag import ingest, search

TOP = 10
# Ukuran yang sama untuk semua model, supaya ukuran indeks dan waktu cari di homelab juga sama.
SIZE = 1024
BASE = "gemini"
QWEN = "Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery:{text}"
PLAIN = ("{text}", "{title}\n{text}")
MODELS = {  # model dan harganya dalam dolar per 1 juta token, 23 Desember 2026
    BASE: (
        search.Model("google/gemini-embedding-2", SIZE, search.GEMINI.query, search.GEMINI.document, "google-vertex"),
        0.20,
    ),
    "qwen": (search.Model("qwen/qwen3-embedding-8b", SIZE, QWEN, PLAIN[1], "nebius/bf16"), 0.01),
    "openai": (search.Model("openai/text-embedding-3-large", SIZE, *PLAIN, "azure"), 0.13),
    "perplexity": (search.Model("perplexity/pplx-embed-v1-4b", SIZE, *PLAIN, "perplexity/int8"), 0.03),
    "bge": (search.Model("baai/bge-m3", SIZE, *PLAIN, "deepinfra/fp32"), 0.01),
}

# Satu set soal: pertanyaan, dokumen (judul, isi), dan dokumen yang benar per pertanyaan.
Task = tuple[dict[str, str], dict[str, tuple[str, str]], dict[str, set[str]]]


# --- Skor ---


def ndcg(ranked: list[str], relevant: set[str]) -> float:
    gain = sum(1 / math.log2(place + 1) for place, doc in enumerate(ranked[:TOP], 1) if doc in relevant)
    return gain / sum(1 / math.log2(place + 1) for place in range(1, min(len(relevant), TOP) + 1))


def interval(differences: np.ndarray, comparisons: int) -> tuple[float, float]:
    """Rentang 95% rata-rata selisih per soal, dikoreksi Bonferroni untuk banyaknya model yang dicoba."""
    picks = np.random.default_rng(0).integers(len(differences), size=(10_000, len(differences)))
    tail = 2.5 / comparisons
    low, high = np.percentile(differences[picks].mean(axis=1), [tail, 100 - tail])
    return float(low), float(high)


# --- Soal ---


def belebele(documents: str, questions: str) -> Task:
    """Sama dengan BelebeleRetrieval di MTEB: satu dokumen per tautan, soal kembar digabung."""

    def rows(language: str) -> list[dict]:
        revision = "979a211276faa22f671e69d096634193567cfd05"
        path = hf_hub_download("mteb/belebele", f"data/{language}.jsonl", repo_type="dataset", revision=revision)
        with open(path) as lines:
            return [json.loads(line) for line in lines]

    corpus, relevant = {}, {}
    for row in rows(documents):
        corpus.setdefault(row["link"], ("", row["flores_passage"]))
    for row in rows(questions):
        relevant.setdefault(row["question"], set()).add(row["link"])
    return {question: question for question in relevant}, corpus, relevant


def miracl() -> Task:
    """Semua soal Indonesia dari MIRACL, dengan dokumen yang sudah dinilai manusia saja."""

    def rows(part: str, **options) -> list[dict]:
        revision = "d7d94fa4b946cec4a27c84653aa0cf6b33f74a3c"
        name = f"id-{part}/dev-00000-of-00001.parquet"
        path = hf_hub_download(
            "mteb/MIRACLRetrievalHardNegatives", name, repo_type="dataset", revision=revision
        )
        return parquet.read_table(path, **options).to_pylist()

    judged, relevant = set(), {}
    for row in rows("qrels"):
        judged.add(row["corpus-id"])
        if row["score"]:
            relevant.setdefault(row["query-id"], set()).add(row["corpus-id"])
    corpus = {row["id"]: (row["title"], row["text"]) for row in rows("corpus", filters=[("id", "in", judged)])}
    return {row["id"]: row["text"] for row in rows("queries") if row["id"] in relevant}, corpus, relevant


TASKS = {
    "Belebele Indonesia→Inggris": lambda: belebele("eng_Latn", "ind_Latn"),
    "Belebele Indonesia→Indonesia": lambda: belebele("ind_Latn", "ind_Latn"),
    "MIRACL Indonesia": miracl,
}


# --- Menjalankan ---


def prompts(model: search.Model, task: Task) -> tuple[list[str], list[str]]:
    questions, corpus, _ = task
    documents = [
        model.document.format(title=title or "none", text=text).removeprefix("none\n")
        for title, text in corpus.values()
    ]
    return [model.query.format(text=text) for text in questions.values()], documents


def scores(model: search.Model, task: Task) -> np.ndarray:
    questions, corpus, relevant = task
    asked, documents = (
        np.array(ingest.embed_saved(texts, model, lambda *_: None), dtype=np.float32)
        for texts in prompts(model, task)
    )
    asked, documents = (m / np.linalg.norm(m, axis=1, keepdims=True) for m in (asked, documents))
    names, order = list(corpus), np.argsort(-asked @ documents.T, axis=1, kind="stable")[:, :TOP]
    return np.array([ndcg([names[i] for i in row], relevant[q]) for q, row in zip(questions, order)])


def main() -> None:
    limit, chosen = float(sys.argv[1]), [BASE, *(name for name in sys.argv[2:] or MODELS if name != BASE)]
    # Terpisah dari indeks asli, supaya tidak ikut tersalin ke server.
    os.environ["DATA_DIR"] = "data/bench"
    ingest.BATCH = 100
    tasks = {name: load() for name, load in TASKS.items()}
    for name, (questions, corpus, relevant) in tasks.items():
        assert questions.keys() == relevant.keys() and set().union(*relevant.values()) <= corpus.keys()
        print(f"{name}: {len(questions)} soal, {len(corpus)} dokumen")

    tokenizer, total = ingest.chunker().tokenizer.get_tokenizer(), 0.0
    for name in chosen:
        model, price = MODELS[name]
        texts = {text for task in tasks.values() for part in prompts(model, task) for text in part}
        # Perkiraan: tiap model menghitung token dengan caranya sendiri.
        tokens = sum(len(ids) for ids in tokenizer(list(texts), truncation=False)["input_ids"])
        total += tokens * price / 1e6
        print(f"  {name:<11} {len(texts)} teks, {tokens / 1e6:.2f} juta token, ${tokens * price / 1e6:.2f}")
    print(f"Perkiraan biaya: ${total:.2f}")
    if total > limit:
        raise SystemExit(f"Berhenti: melewati batas ${limit:.2f}")

    try:
        results = {name: {t: scores(MODELS[name][0], task) for t, task in tasks.items()} for name in chosen}
    except search.ServiceError as error:
        raise SystemExit(f"Berhenti, yang sudah jadi tersimpan. {error}") from error
    for task in tasks:
        print(f"\n{task}\n  {BASE:<11} nDCG@10 {results[BASE][task].mean():.3f}")
        for name in chosen[1:]:
            low, high = interval(results[name][task] - results[BASE][task], len(chosen) - 1)
            print(f"  {name:<11} nDCG@10 {results[name][task].mean():.3f}  selisih {low:+.3f} sampai {high:+.3f}")


if __name__ == "__main__":
    main()
