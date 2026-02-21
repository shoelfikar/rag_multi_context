"""Bandingkan mesin OCR pada halaman scan yang sudah ditranskrip manual.

Pakai: uv run --with onnxruntime python -m eval.ocr [<awal nama mesin>]
       uv run --with onnxruntime python -m eval.ocr angka <awal nama mesin>

Mode "angka" tidak butuh transkrip: undang-undang menulis tarif dan nominal dua kali, misalnya
"0,5% (nol koma lima persen)", jadi angkanya bisa dicocokkan dengan ejaannya di semua halaman scan.

"Huruf salah" ikut naik kalau urutan bacanya berbeda dari transkrip, misalnya di halaman tabel.
"Kata hilang" tidak terpengaruh urutan.
"""

import re
import sys
import time
from collections import Counter
from pathlib import Path

import pypdfium2 as pdfium
from docling.datamodel.accelerator_options import AcceleratorOptions
from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import (
    OcrMode,
    PdfPipelineOptions,
    RapidOcrOptions,
    TableFormerMode,
    TesseractCliOcrOptions,
)
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling_core.types.doc import ContentLayer

from rag import ingest

ROOT = Path(__file__).parent
ENGINES = {
    "teks bawaan PDF": None,
    "Tesseract ind+eng": TesseractCliOcrOptions(lang=["ind", "eng"], mode=OcrMode.FULL_PAGE),
    "Tesseract eng": TesseractCliOcrOptions(lang=["eng"], mode=OcrMode.FULL_PAGE),
    "RapidOCR latin": RapidOcrOptions(lang=["latin"], mode=OcrMode.FULL_PAGE),
}


def distance(a: str, b: str) -> int:
    """Jumlah huruf yang harus diganti, ditambah, atau dibuang (Levenshtein)."""
    previous = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        row = [i]
        for j, y in enumerate(b, 1):
            row.append(min(previous[j] + 1, row[-1] + 1, previous[j - 1] + (x != y)))
        previous = row
    return previous[-1]


def plain(text: str) -> str:
    return " ".join(text.split())


# --- Angka yang dieja ---

DIGITS = {w: i for i, w in enumerate("nol satu dua tiga empat lima enam tujuh delapan sembilan".split())}
SCALES = {"ribu": 10**3, "juta": 10**6, "miliar": 10**9, "triliun": 10**12}
SPELLED = re.compile(r"(\S+)\s*\(([a-z\s]{3,90}?)\s+(persen|rupiah)\)")


def number(words: list[str]) -> int | None:
    """Nilai angka yang dieja, atau None kalau ada kata yang bukan angka."""
    total = group = digit = 0
    for word in words:
        if word in DIGITS:
            digit = DIGITS[word]
        elif word in ("sepuluh", "sebelas"):
            digit = 10 + (word == "sebelas")
        elif word == "belas":
            digit += 10
        elif word in ("puluh", "ratus"):
            group, digit = group + digit * (10 if word == "puluh" else 100), 0
        elif word == "seratus":
            group += 100
        elif word == "seribu":
            total += 1000
        elif word in SCALES:
            total, group, digit = total + (group + digit) * SCALES[word], 0, 0
        else:
            return None
    return total + group + digit


def spelled_numbers(text: str) -> list[tuple[bool, str]]:
    """Setiap angka yang ejaannya terbaca: apakah cocok, dan teksnya."""
    found = []
    for written, words, unit in SPELLED.findall(text):
        whole, comma, decimals = " ".join(words.split()).partition(" koma ")
        value = number(whole.split())
        if value is None or any(word not in DIGITS for word in decimals.split()):
            continue
        if unit == "persen":
            right = f"{value}{',' if comma else ''}{''.join(str(DIGITS[w]) for w in decimals.split())}%"
        else:
            right = f"Rp{value:,}".replace(",", ".") + ",00"
        found.append((written.strip(";") == right, f"{written} ({words} {unit})"))
    return found


def numbers(prefix: str) -> None:
    [engine] = [name for name in ENGINES if name.startswith(prefix)]
    reader, results = converter(ENGINES[engine]), []
    for path in sorted((ROOT.parent / "documents").glob("*/*.pdf")):
        with pdfium.PdfDocument(path) as pdf:
            # Teks bawaan cukup untuk memilih halaman yang memuat angka dieja.
            pages = [
                index + 1
                for index, page in enumerate(pdf)
                if ingest.is_scan(page) and re.search(r"(persen|rupiah)\s*\)", page.get_textpage().get_text_range())
            ]
        for page in pages:
            document = reader.convert(path, page_range=(page, page)).document
            text = " ".join(item.orig for item in document.texts)
            text += " ".join(cell.text for table in document.tables for cell in table.data.table_cells)
            for right, found in spelled_numbers(text):
                results.append((found.endswith("persen)"), right))
                if not right:
                    print(f"  {path.stem[:20]} hal. {page}: {found}", flush=True)
    for name, percent in (("tarif", True), ("rupiah", False)):
        group = [right for kind, right in results if kind == percent]
        print(f"{engine}: {name} benar {sum(group)} dari {len(group)}", flush=True)


# --- Dibandingkan dengan transkrip ---


def converter(ocr) -> DocumentConverter:
    options = PdfPipelineOptions(do_ocr=ocr is not None, accelerator_options=AcceleratorOptions(device="cpu"))
    if ocr:
        options.ocr_options = ocr
    options.table_structure_options.mode = TableFormerMode.FAST
    return DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)})


def main() -> None:
    if sys.argv[1:2] == ["angka"]:
        return numbers(sys.argv[2])
    pages = []
    for transcript in sorted((ROOT / "transcripts").glob("*.txt")):
        name, page = re.fullmatch(r"(.+)-p(\d+)", transcript.stem).groups()
        [path] = (ROOT.parent / "documents").glob(f"*/{name}.pdf")
        pages.append((path, int(page), plain(transcript.read_text())))
    for engine, ocr in ENGINES.items():
        if not engine.startswith(sys.argv[1] if len(sys.argv) > 1 else ""):
            continue
        reader, wrong, letters, missing, words, seconds = converter(ocr), 0, 0, 0, 0, []
        reader.convert(pages[0][0], page_range=(pages[0][1],) * 2)  # memuat model, tidak ikut dihitung
        for path, page, expected in pages:
            started = time.time()
            document = reader.convert(path, page_range=(page, page)).document
            seconds.append(time.time() - started)
            layers = {ContentLayer.BODY, ContentLayer.FURNITURE}
            items = document.iterate_items(included_content_layers=layers, traverse_pictures=True)
            text = plain(" ".join(
                item.export_to_markdown(document) if item.label == "table" else getattr(item, "orig", "")
                for item, _ in items
            ))
            errors = distance(text, expected)
            gone = (Counter(expected.split()) - Counter(text.split())).elements()
            lost = len(gone := list(gone))
            print(f"  {engine:<18} {path.stem[:28]:<28} hal. {page:<4} huruf salah {errors / len(expected):6.1%}"
                  f"  {seconds[-1]:5.1f} detik  kata hilang {lost}: {' '.join(gone)}", flush=True)
            wrong, letters = wrong + errors, letters + len(expected)
            missing, words = missing + lost, words + len(expected.split())
        print(f"{engine}: huruf salah {wrong / letters:.1%}, kata cocok {1 - missing / words:.1%}, "
              f"rata-rata {sum(seconds) / len(seconds):.1f} detik per halaman", flush=True)


if __name__ == "__main__":
    main()
