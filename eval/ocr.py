"""Bandingkan mesin OCR pada halaman scan yang sudah ditranskrip manual.

Pakai: uv run --with onnxruntime python -m eval.ocr [<awal nama mesin>]

"Huruf salah" ikut naik kalau urutan bacanya berbeda dari transkrip, misalnya di halaman tabel.
"Kata hilang" tidak terpengaruh urutan.
"""

import re
import sys
import time
from collections import Counter
from pathlib import Path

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

ROOT = Path(__file__).parent
ENGINES = {
    "teks bawaan PDF": None,
    "Tesseract ind+eng": TesseractCliOcrOptions(lang=["ind", "eng"], mode=OcrMode.FULL_PAGE),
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


def converter(ocr) -> DocumentConverter:
    options = PdfPipelineOptions(do_ocr=ocr is not None, accelerator_options=AcceleratorOptions(device="cpu"))
    if ocr:
        options.ocr_options = ocr
    options.table_structure_options.mode = TableFormerMode.FAST
    return DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)})


def main() -> None:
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
