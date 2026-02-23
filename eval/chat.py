"""Uji jawaban chat pada soal latihan, dengan pencarian dan model asli.

Pakai: uv run --env-file .env python -m eval.chat <model> [<model> ...]
Model berbayar (`chat.PAID`) disebut dengan nama OpenRouter-nya, dan tidak memakai kuota Gemini.
Rincian jawaban ditulis ke data/eval/chat-<model>.jsonl. Kalau terhenti, jalankan lagi untuk
melanjutkan; hapus filenya untuk mengulang dari awal.
"""

import functools
import json
import os
import sys
import time
from pathlib import Path

from rag import chat, search

QUESTIONS = Path(__file__).parent / "questions.jsonl"
# Tanpa versi Indonesianya, soal id-en benar-benar menguji pencarian lintas bahasa.
TRANSLATION = {"id-en": "uu-6-2011-keimigrasian.pdf"}


def right_page(question: dict, results: list[dict]) -> bool:
    answers = {(source["file"], source["page"]) for source in question["sources"]}
    return any((result["file"], page) in answers for result in results for page in result["pages"])


def ask(question: dict, paid: bool = False) -> dict:
    """Satu pertanyaan lewat jalur yang sama dengan web."""
    found = []

    def search_without_translation(topic, query, limit=8):
        hits = original(topic, query, limit=30)
        found[:] = [hit for hit in hits if hit["file"] != TRANSLATION.get(question["type"])][:limit]
        return found

    original, search.search = search.search, search_without_translation
    started, first, text, sources, outside, cited, cost = time.time(), None, "", [], False, False, 0
    try:
        for event in chat.answer(question["topic"], question["question"], [], paid):
            first = first or time.time() - started
            if event["type"] == "outside":
                outside = True
            elif event["type"] == "text":
                text += event["text"]
            elif event["type"] == "sources":
                sources, cited = event["sources"], event["cited"]
            elif event["type"] == "paid":
                cost = event["cost"]
    finally:
        search.search = original
    places = [(hit["file"], hit["location"]) for hit in found]
    return {
        "id": question["id"],
        "type": question["type"],
        "found": right_page(question, found),
        "outside": outside,
        "cited": cited,
        "right_citation": cited and right_page(question, sources),
        "foreign": sum((source["file"], source["location"]) not in places for source in sources),
        "distance": round(found[0]["distance"], 3) if found else None,
        "first": round(first or 0, 1),
        "seconds": round(time.time() - started, 1),
        "cost": cost,
        "question": question["question"],
        "expected": question["answer"],
        "answer": text,
        "sources": [(source["file"], source["location"]) for source in sources],
    }


def main() -> None:
    questions = [json.loads(line) for line in QUESTIONS.open()]
    questions = [question for question in questions if question["split"] == "latihan"]
    embed = functools.cache(lambda text, model: search_embed([text], model)[0])
    search_embed, search.embed = search.embed, lambda texts, model, attempts=1: [embed(text, model) for text in texts]

    folder = Path(os.environ.get("DATA_DIR", "data")) / "eval"
    folder.mkdir(exist_ok=True)
    for model in sys.argv[1:]:
        saved = folder / f"chat-{model.replace('/', '-')}.jsonl"
        results = [json.loads(line) for line in saved.open()] if saved.exists() else []
        answered = {result["id"] for result in results}
        paid, stopped = model == chat.PAID.name, ""
        if paid:
            chat.reopens = time.time() + 86400
        else:
            chat.MODEL = model
        with saved.open("a") as output:
            for question in [question for question in questions if question["id"] not in answered]:
                try:
                    results.append(ask(question, paid))
                except search.ServiceError as error:
                    stopped = next((l for l in str(error).splitlines() if "limit:" in l), str(error))
                    break
                output.write(json.dumps(results[-1], ensure_ascii=False) + "\n")
                if not paid:
                    time.sleep(8)  # batas gratis 15 permintaan per menit, dipakai bersama server
        findable = [result for result in results if result["found"]]
        none = [result for result in results if result["type"] == "none"]
        times = sorted(result["seconds"] for result in results) or [0]
        print(f"\n{model}: {len(results)} dari {len(questions)} soal")
        print(f"  halaman benar ada di 8 teratas : {len(findable)}")
        print(f"  dari itu, dikutip dengan benar : {sum(r['right_citation'] for r in findable)}")
        # Tiga dari lima soal ini ditanyakan di topik yang salah, jadi seharusnya ditolak.
        labelled, refused = sum(r["outside"] for r in none), sum(not r["answer"] for r in none)
        print(f"  tanpa jawaban                  : {labelled} diberi label, {refused} ditolak, dari {len(none)}")
        print(f"  kutipan di luar hasil pencarian: {sum(r['foreign'] for r in results)}")
        print(f"  waktu jawab median / terlama   : {times[len(times) // 2]} / {times[-1]} detik")
        if paid and results:
            print(f"  biaya per 1.000 pertanyaan      : ${sum(r['cost'] for r in results) / len(results) * 1000:.2f}")
        if stopped:
            print(f"  berhenti: {stopped[:300]}")


if __name__ == "__main__":
    main()
