"""Uji jawaban chat pada soal latihan, dengan pencarian dan model asli.

Pakai: uv run --env-file .env python -m eval.chat <model> [<model> ...]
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


def ask(question: dict) -> dict:
    """Satu pertanyaan lewat jalur yang sama dengan web."""
    found = []

    def search_without_translation(topic, query, limit=5):
        hits = original(topic, query, limit=30)
        found[:] = [hit for hit in hits if hit["file"] != TRANSLATION.get(question["type"])][:limit]
        return found

    original, search.search = search.search, search_without_translation
    started, first, text, sources, outside, cited = time.time(), None, "", [], False, False
    try:
        for event in chat.answer(question["topic"], question["question"], []):
            first = first or time.time() - started
            if event["type"] == "outside":
                outside = True
            elif event["type"] == "text":
                text += event["text"]
            else:
                sources, cited = event["sources"], event["cited"]
    finally:
        search.search = original
    places = [(hit["file"], hit["location"]) for hit in found]
    return {
        "id": question["id"],
        "type": question["type"],
        "in_top5": right_page(question, found),
        "outside": outside,
        "cited": cited,
        "right_citation": cited and right_page(question, sources),
        "foreign": sum((source["file"], source["location"]) not in places for source in sources),
        "distance": round(found[0]["distance"], 3) if found else None,
        "first": round(first or 0, 1),
        "seconds": round(time.time() - started, 1),
        "question": question["question"],
        "expected": question["answer"],
        "answer": text,
        "sources": [(source["file"], source["location"]) for source in sources],
    }


def main() -> None:
    search.free_again = time.time() + 86400  # lewat OpenRouter: kuota gratis hanya untuk server
    questions = [json.loads(line) for line in QUESTIONS.open()]
    questions = [question for question in questions if question["split"] == "latihan"]
    embed = functools.cache(lambda text, model: search_embed([text], model)[0])
    search_embed, search.embed = search.embed, lambda texts, model, attempts=1: [embed(text, model) for text in texts]

    folder = Path(os.environ.get("DATA_DIR", "data")) / "eval"
    folder.mkdir(exist_ok=True)
    for model in sys.argv[1:]:
        saved = folder / f"chat-{model}.jsonl"
        results = [json.loads(line) for line in saved.open()] if saved.exists() else []
        answered = {result["id"] for result in results}
        chat.MODEL, stopped = model, ""
        with saved.open("a") as output:
            for question in [question for question in questions if question["id"] not in answered]:
                try:
                    results.append(ask(question))
                except search.ServiceError as error:
                    stopped = next((l for l in str(error).splitlines() if "limit:" in l), str(error))
                    break
                output.write(json.dumps(results[-1], ensure_ascii=False) + "\n")
                time.sleep(4)  # batas gratis per menit
        findable = [result for result in results if result["in_top5"]]
        none = [result for result in results if result["type"] == "none"]
        times = sorted(result["seconds"] for result in results) or [0]
        print(f"\n{model}: {len(results)} dari {len(questions)} soal")
        print(f"  halaman benar ada di 5 teratas : {len(findable)}")
        print(f"  dari itu, dikutip dengan benar : {sum(r['right_citation'] for r in findable)}")
        print(f"  tanpa jawaban, diberi label    : {sum(r['outside'] for r in none)} dari {len(none)}")
        print(f"  kutipan di luar hasil pencarian: {sum(r['foreign'] for r in results)}")
        print(f"  waktu jawab median / terlama   : {times[len(times) // 2]} / {times[-1]} detik")
        if stopped:
            print(f"  berhenti: {stopped[:300]}")


if __name__ == "__main__":
    main()
