"""Ujian akhir pencarian, satu kali saja, dengan indeks dan ambang yang sama seperti server.

Pakai: DATA_DIR=<indeks> uv run --env-file .env python -m eval.exam <latihan|ujian>
"latihan" untuk geladi bersih. Soal yang sudah dijawab tersimpan dan tidak pernah diulang.
Lulus kalau recall@5 minimal 0,90 (semua dan Indonesia→Inggris), dan paling banyak 1 soal tanpa
jawaban yang disajikan chat sebagai isi dokumen.
"""

import json
import os
import sys
import time
from pathlib import Path

from eval.chat import QUESTIONS, TRANSLATION, ask
from eval.run import TOP, rank, score
from rag import chat, search


def find(question: dict) -> dict:
    """Peringkat halaman yang benar, dari potongan yang lolos ambang."""
    hits = search.search(question["topic"], question["question"], limit=30)
    limit = chat.MAX_DISTANCE[search.topic_model(question["topic"]).name]
    hits = [h for h in hits if h["file"] != TRANSLATION.get(question["type"]) and h["distance"] <= limit]
    return {"rank": rank(question, hits), "top": [(h["file"], h["location"], round(h["distance"], 3)) for h in hits[:8]]}


def passed(results: list[dict]) -> tuple[dict, int, bool]:
    skills = score([(r["type"], r["rank"]) for r in results if r["type"] != "none"])
    wrong = sum(bool(r["sources"]) for r in results if r["type"] == "none")
    return skills, wrong, wrong <= 1 and all(skills[kind]["recall"] >= 0.9 for kind in ("semua", "id-en"))


def main() -> None:
    split = sys.argv[1]
    questions = [q for q in map(json.loads, QUESTIONS.open()) if q["split"] == split]
    assert len(questions) == 25, f"{len(questions)} soal"
    saved = Path(os.environ["DATA_DIR"], "eval", f"exam-{split}.jsonl")
    results = [json.loads(line) for line in saved.open()] if saved.exists() else []
    done = {result["id"] for result in results}
    with saved.open("a") as output:
        for question in questions:
            if question["id"] in done:
                continue
            answer = ask(question) if question["type"] == "none" else find(question)
            results.append({"id": question["id"], "type": question["type"], "question": question["question"]} | answer)
            output.write(json.dumps(results[-1], ensure_ascii=False) + "\n")
            output.flush()
            if question["type"] == "none":
                time.sleep(8)  # batas gratis 20 permintaan per menit

    skills, wrong, good = passed(results)
    for kind, s in skills.items():
        print(f"  {kind:<6} {TOP} teratas {s['found']}/{s['total']}  8 teratas {s['read']}/{s['total']}  MRR {s['mrr']:.3f}")
    for r in results:
        if r["type"] == "none":
            shown = "ISI DOKUMEN" if r["sources"] else "berlabel" if r["outside"] else "ditolak"
            print(f"  {r['id']}: {shown}")
        elif not r["rank"] or r["rank"] > TOP:
            print(f"  {r['id']} meleset, urutan {r['rank']}: {r['question']}")
    print(f"  tanpa jawaban yang disajikan sebagai isi dokumen: {wrong}")
    print("LULUS" if good else "BELUM LULUS")


if __name__ == "__main__":
    main()
