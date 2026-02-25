"""Skor pencarian pada soal latihan: recall@5 dan MRR per pasangan bahasa.

Tiap cara memotong diukur dengan vektor 4.096 dan 1.024 dimensi, lalu dengan hybrid (vektor + kata kunci).

Pakai: uv run --env-file .env python -m eval.run <kuota> <potongan> [<potongan> ...]
<kuota> adalah jumlah embedding baru yang boleh diminta. Nol berarti hanya menghitungnya.
"""

import json
import sqlite3
import sys
import tempfile
from dataclasses import replace
from functools import cache

import lancedb
import numpy as np
import pyarrow as pa
from lancedb.query import MatchQuery
from lancedb.rerankers import RRFReranker

from eval.chat import QUESTIONS, TRANSLATION, right_page
from rag import ingest, library, search

TOP = 5
READ = 8  # potongan yang dibaca chat
DEPTH = 10  # MRR dihitung sampai peringkat ini
FULL = replace(search.DEFAULT, dimensions=4096)  # ukuran yang lebih kecil adalah potongan depannya
SMALL = 128  # potongan di bawah ini digabung dengan sesudahnya


# --- Skor ---


def rank(question: dict, hits: list[dict]) -> int | None:
    """Peringkat potongan pertama yang memuat halaman jawaban, mulai dari 1."""
    return next((i for i, hit in enumerate(hits[:DEPTH], 1) if right_page(question, [hit])), None)


def score(ranks: list[tuple[str, int | None]]) -> dict[str, dict]:
    """Skor keseluruhan ("semua") dan per jenis soal, dari pasangan (jenis, peringkat)."""
    groups = {"semua": [place for _, place in ranks]}
    for kind, place in ranks:
        groups.setdefault(kind, []).append(place)
    return {
        kind: {
            "found": sum(place is not None and place <= TOP for place in places),
            "total": len(places),
            "read": sum(place is not None and place <= READ for place in places),
            "recall": sum(place is not None and place <= TOP for place in places) / len(places),
            "mrr": sum(1 / place for place in places if place) / len(places),
        }
        for kind, places in groups.items()
        if places
    }


# --- Cara memotong ---


def tokens(text: str) -> int:
    return ingest.chunker().tokenizer.count_tokens(text)


def structured(path) -> list[dict]:
    """Cara yang dipakai sekarang: mengikuti pasal dan judul."""
    return ingest.split(path, ingest.digest(path), lambda *_: None)


def merged(path) -> list[dict]:
    """Mengikuti struktur, tetapi potongan yang sangat pendek digabung dengan sesudahnya."""
    result = []
    for chunk in structured(path):
        last = result[-1] if result else None
        if last and last["size"] < SMALL and last["size"] + tokens(chunk["text"]) <= ingest.MAX_TOKENS:
            last["text"] += "\n" + chunk["text"]
            last["pages"] = sorted({*last["pages"], *chunk["pages"]})
        else:
            result.append(last := {"text": chunk["text"], "pages": chunk["pages"]})
        last["size"] = tokens(last["text"])
    return result


def fixed(path) -> list[dict]:
    """Ukuran tetap: 512 token, 64 di antaranya mengulang potongan sebelumnya."""
    document = ingest.read(path, ingest.digest(path), lambda *_: None)
    words = []
    for item, _ in document.iterate_items():
        text = item.export_to_markdown(document) if item.label == "table" else getattr(item, "text", "")
        words += [(word, tokens(word), item.prov[0].page_no) for word in text.split()]
    result, start = [], 0
    while start < len(words):
        end, size = start, 0
        while end < len(words) and size + words[end][1] <= ingest.MAX_TOKENS:
            size, end = size + words[end][1], end + 1
        end = max(end, start + 1)
        window = words[start:end]
        result.append({"text": " ".join(w for w, *_ in window), "pages": sorted({p for *_, p in window})})
        if end == len(words):
            break
        overlap = 0
        while end - 1 > start and overlap + words[end - 1][1] <= 64:
            overlap, end = overlap + words[end - 1][1], end - 1
        start = end
    return result


CUTS = {"struktur": structured, "gabung": merged, "tetap": fixed}


# --- Menjalankan ---


def saved(prompts: list[str]) -> np.ndarray:
    return np.array(ingest.embed_saved(prompts, FULL, lambda *_: None), dtype=np.float32)


def unsaved(prompts: list[str]) -> int:
    """Jumlah embedding yang masih harus diminta ke OpenRouter."""
    database = sqlite3.connect(ingest.cache_dir() / "embeddings.sqlite")
    known = {key for (key,) in database.execute("select key from embedding")}
    database.close()
    return len({ingest.embedding_key(text, FULL) for text in prompts} - known)


def shorten(vectors: np.ndarray, size: int) -> np.ndarray:
    cut = vectors[..., :size]
    return cut / np.linalg.norm(cut, axis=-1, keepdims=True)


@cache
def chunks(cut: str, topic: str) -> list[dict]:
    return [
        {"file": name, "title": path.stem} | c
        for name, path in library.files(topic).items()
        for c in CUTS[cut](path)
    ]


def practice_questions(topic: str) -> list[dict]:
    """Soal latihan yang punya jawaban di topik ini. Soal ujian tidak pernah dibuka di sini."""
    questions = [json.loads(line) for line in QUESTIONS.open()]
    return [q for q in questions if q["split"] == "latihan" and q["type"] != "none" and q["topic"] == topic]


def nearest(question: dict, cut: str, vector: np.ndarray, matrix: np.ndarray) -> list[dict]:
    """Potongan terdekat, tanpa terjemahannya, supaya soal lintas bahasa benar-benar lintas bahasa."""
    rows, distances = chunks(cut, question["topic"]), 1 - matrix @ vector
    order = [i for i in np.argsort(distances) if rows[i]["file"] != TRANSLATION.get(question["type"])]
    return [rows[i] | {"distance": float(distances[i])} for i in order[:DEPTH]]


def keyword_table(texts: list[str], matrix: np.ndarray, files: list[str]):
    """Tabel LanceDB sementara dengan indeks kata kunci (BM25), seperti yang akan dipakai server."""
    vectors = pa.FixedSizeListArray.from_arrays(pa.array(matrix.ravel(), pa.float32()), matrix.shape[1])
    rows = pa.table({"row": range(len(texts)), "file": files, "text": texts, "vector": vectors})
    table = lancedb.connect(tempfile.mkdtemp()).create_table("uji", rows)
    # Dokumennya dua bahasa, jadi tanpa pemotongan imbuhan atau daftar kata umum bahasa Inggris.
    table.create_fts_index("text", stem=False, remove_stop_words=False)
    return table


def hybrid(table, question: str, vector: np.ndarray, skip: str | None = None) -> list[int]:
    """Nomor baris dari gabungan peringkat vektor dan kata kunci (RRF)."""
    query = table.search(query_type="hybrid").vector(vector).text(MatchQuery(question, "text"))
    if skip:
        query = query.where(f"file != '{skip}'", prefilter=True)
    found = query.distance_type("cosine").rerank(RRFReranker()).limit(30).to_list()
    return [row["row"] for row in found[:DEPTH]]


def report(title: str, ranks: list[tuple[str, int | None]], questions: list[dict]) -> None:
    print(f"\n{title}")
    for kind, s in score(ranks).items():
        print(f"  {kind:<6} recall@5 {s['found']}/{s['total']} = {s['recall']:.2f}  "
              f"8 teratas {s['read']}/{s['total']}  MRR {s['mrr']:.3f}")
    missed = {q["id"]: place for q, (_, place) in zip(questions, ranks) if not place or place > TOP}
    print(f"  di luar 5 teratas: {missed}")


def main() -> None:
    quota, cuts = int(sys.argv[1]), sys.argv[2:]
    ingest.BATCH = 100
    topics = library.topics()
    questions = [question for topic in topics for question in practice_questions(topic)]
    asked = [FULL.query.format(text=q["question"]) for q in questions]
    prompts = {
        (c, t): [FULL.document.format(title=x["title"], text=x["text"]) for x in chunks(c, t)]
        for c in cuts
        for t in topics
    }
    for cut in cuts:
        sizes = sorted(tokens(x["text"]) for t in topics for x in chunks(cut, t))
        print(f"{cut}: {len(sizes)} potongan, median {sizes[len(sizes) // 2]} token, "
              f"{sum(size < 32 for size in sizes)} di bawah 32 token")
    new = unsaved(asked + [p for group in prompts.values() for p in group])
    print(f"embedding baru yang dibutuhkan: {new}")
    if new > quota:
        raise SystemExit(f"Berhenti: lebih dari kuota yang diizinkan ({quota})")

    try:
        queries = saved(asked)
        matrices = {key: saved(group) for key, group in prompts.items()}
    except search.ServiceError as error:
        raise SystemExit(f"Berhenti, yang sudah jadi tersimpan. {error}") from error
    for cut in cuts:
        for size in (FULL.dimensions, search.DEFAULT.dimensions):
            ranks = []
            for question, query in zip(questions, queries):
                matrix = shorten(matrices[cut, question["topic"]], size)
                hits = nearest(question, cut, shorten(query, size), matrix)
                ranks.append((question["type"], rank(question, hits)))
            report(f"{cut}, vektor {size} dimensi", ranks, questions)
        size, ranks, tables = search.DEFAULT.dimensions, [], {}
        for topic in topics:
            rows = chunks(cut, topic)
            matrix = shorten(matrices[cut, topic], size)
            tables[topic] = keyword_table([r["text"] for r in rows], matrix, [r["file"] for r in rows])
        for question, query in zip(questions, queries):
            table, rows = tables[question["topic"]], chunks(cut, question["topic"])
            order = hybrid(table, question["question"], shorten(query, size), TRANSLATION.get(question["type"]))
            ranks.append((question["type"], rank(question, [rows[i] for i in order])))
        report(f"{cut}, hybrid {size} dimensi", ranks, questions)


if __name__ == "__main__":
    main()
