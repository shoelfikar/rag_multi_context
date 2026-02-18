"""Pastikan setiap kutipan di questions.jsonl benar-benar ada di halaman yang dicatat.

Sengaja memakai pypdf, bukan Docling, supaya kunci jawaban tidak bergantung pada
sistem yang dinilai. Halaman scan diperiksa terhadap transkrip manual.
"""

import json
from collections import Counter
from functools import cache
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).parent
DOCUMENTS = ROOT.parent / "documents"
EXPECTED = {"id-en": 10, "en-en": 5, "id-id": 5, "none": 5}


@cache
def reader(path: Path) -> PdfReader:
    return PdfReader(path)


def page_text(topic: str, file: str, page: int) -> str:
    transcript = ROOT / "transcripts" / f"{Path(file).stem}-p{page}.txt"
    if transcript.exists():
        text = transcript.read_text()
    else:
        text = reader(DOCUMENTS / topic / file).pages[page - 1].extract_text()
    return " ".join(text.split())


def main() -> None:
    questions = [json.loads(line) for line in (ROOT / "questions.jsonl").open()]
    errors = []
    for split in ("latihan", "ujian"):
        counts = Counter(q["type"] for q in questions if q["split"] == split)
        if counts != EXPECTED:
            errors.append(f"jumlah soal {split}: {dict(counts)}")
    for q in questions:
        if bool(q["sources"]) == (q["type"] == "none"):
            errors.append(f"{q['id']}: sumber tidak sesuai jenis soal")
        for s in q["sources"]:
            if s["quote"] not in page_text(q["topic"], s["file"], s["page"]):
                errors.append(f"{q['id']}: kutipan tidak ada di {s['file']} hal. {s['page']}")
    if errors:
        raise SystemExit("\n".join(errors))
    print(f"OK: {len(questions)} soal, {sum(len(q['sources']) for q in questions)} kutipan")


if __name__ == "__main__":
    main()
