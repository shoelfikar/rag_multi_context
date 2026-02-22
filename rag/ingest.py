"""Baca dokumen satu topik, potong, embed, lalu simpan ke tabel topik itu.

Pakai: uv run --env-file .env python -m rag.ingest <topik>
"""

import hashlib
import os
import sqlite3
import sys
from array import array
from collections.abc import Callable
from functools import cache
from itertools import groupby
from pathlib import Path

import pyarrow as pa
import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from docling.chunking import HybridChunker
from docling.datamodel.accelerator_options import AcceleratorOptions
from docling.datamodel.base_models import ConversionStatus, InputFormat
from docling.datamodel.progress import ConversionProgressKind
from docling.datamodel.pipeline_options import (
    OcrMode,
    PdfPipelineOptions,
    TableFormerMode,
    TesseractCliOcrOptions,
)
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling_core.transforms.chunker.tokenizer.huggingface import HuggingFaceTokenizer
from docling_core.types.doc import DoclingDocument

from rag import library, search

# Dipanggil dengan nama tahap, jumlah selesai, dan jumlah seluruhnya.
Progress = Callable[[str, int, int], None]
MAX_TOKENS = 512
# PDF dibaca bertahap: memori terbatas, dan yang terputus lanjut dari tahap terakhir.
PIECE = 50
BATCH = 20
PAID = "Membuat embedding lewat OpenRouter (berbayar)"
READER = "docling-tesseract-eng-fast"


def config(model: search.Model) -> str:
    """Berubahnya salah satu nilai ini membuat semua file diindeks ulang."""
    return f"{READER}/{PIECE}/{MAX_TOKENS}/{model.key}"


def cache_dir() -> Path:
    path = Path(os.environ.get("DATA_DIR", "data"), "cache")
    path.mkdir(parents=True, exist_ok=True)
    return path


# --- Membaca dokumen ---


def is_scan(page: pdfium.PdfPage) -> bool:
    """Gambar menutupi halaman dan tidak ada teks yang terlihat.

    Teks tersembunyi di atas scan adalah hasil OCR bawaan, yang sering salah angka.
    """
    width, height = page.get_size()
    covered = False
    for item in page.get_objects(max_depth=3):
        if item.type == pdfium_c.FPDF_PAGEOBJ_TEXT:
            mode = pdfium_c.FPDFTextObj_GetTextRenderMode(item.raw)
            if mode != pdfium_c.FPDF_TEXTRENDERMODE_INVISIBLE:
                return False
        elif item.type == pdfium_c.FPDF_PAGEOBJ_IMAGE:
            left, bottom, right, top = item.get_bounds()
            covered |= (right - left) * (top - bottom) > 0.6 * width * height
    return covered


@cache
def converter(scan: bool) -> DocumentConverter:
    # Model bahasa Indonesia tidak mengenal "%": 0,5% terbaca 0,546. Lihat eval/results.md.
    ocr = TesseractCliOcrOptions(lang=["eng"], **({"mode": OcrMode.FULL_PAGE} if scan else {}))
    # GPU Mac gagal di macOS 14, dan homelab tidak punya GPU.
    options = PdfPipelineOptions(ocr_options=ocr, accelerator_options=AcceleratorOptions(device="cpu"))
    # Mode ACCURATE memakan 6 menit untuk satu halaman daftar isi di Raspberry Pi.
    options.table_structure_options.mode = TableFormerMode.FAST
    pdf = PdfFormatOption(pipeline_options=options)
    return DocumentConverter(format_options={InputFormat.PDF: pdf})


def read(path: Path, sha: str, progress: Progress) -> DoclingDocument:
    """Isi file. PDF dibaca per rangkaian halaman yang sama-sama scan atau bukan scan."""
    if path.suffix.lower() != ".pdf":
        return convert(path)
    with pdfium.PdfDocument(path) as pdf:
        scans = [is_scan(page) for page in pdf]
    pieces, total = [], len(scans)
    for (scan, _), run in groupby(range(total), key=lambda index: (scans[index], index // PIECE)):
        pages = [index + 1 for index in run]
        first, last = pages[0], pages[-1]
        progress("Membaca halaman", first - 1, total)
        saved = cache_dir() / f"{sha}-{READER}-{first}-{last}.json"
        if not saved.exists():

            def page_done(event) -> None:
                if event.kind == ConversionProgressKind.PAGE_COMPLETED:
                    progress("Membaca halaman", first - 1 + event.completed_pages, total)

            document = convert(path, scan, page_range=(first, last), progress_callback=page_done)
            partial = saved.with_suffix(".tmp")
            document.save_as_json(partial)
            partial.replace(saved)
        pieces.append(DoclingDocument.load_from_json(saved))
    return pieces[0] if len(pieces) == 1 else DoclingDocument.concatenate(pieces)


def convert(path: Path, scan: bool = False, **options) -> DoclingDocument:
    result = converter(scan).convert(path, **options)
    # Docling tidak melempar error kalau hanya sebagian halaman yang terbaca.
    if result.status != ConversionStatus.SUCCESS:
        raise ValueError(f"hanya terbaca sebagian: {'; '.join(e.error_message for e in result.errors)}")
    return result.document


# --- Memotong ---


@cache
def chunker() -> HybridChunker:
    tokenizer = HuggingFaceTokenizer.from_pretrained(
        "sentence-transformers/all-MiniLM-L6-v2", max_tokens=MAX_TOKENS
    )
    # Tanpa opsi ini, judul yang tidak punya isi di bawahnya hilang dari indeks.
    return HybridChunker(tokenizer=tokenizer, always_emit_headings=True)


def split(path: Path, sha: str, progress: Progress) -> list[dict]:
    document = read(path, sha, progress)
    chunks = []
    for chunk in chunker().chunk(document):
        items = chunk.meta.doc_items
        pages = sorted({prov.page_no for item in items for prov in item.prov})
        span = f"{pages[0]}-{pages[-1]}" if len(pages) > 1 else "".join(map(str, pages))
        if path.suffix.lower() == ".xlsx":
            sheets = dict.fromkeys(item.parent.resolve(document).name for item in items)
            location = f"sheet {', '.join(sheets)}"
        elif path.suffix.lower() == ".pptx":
            location = f"slide {span}"
        elif pages:
            location = f"hal. {span}"
        else:
            location = f"bagian {' > '.join(chunk.meta.headings or ['awal dokumen'])}"
        chunks.append({"text": chunker().contextualize(chunk), "pages": pages, "location": location})
    if not chunks:
        raise ValueError("tidak ada teks yang terbaca")
    return chunks


# --- Menyimpan ---


def embedding_key(text: str, model: search.Model) -> str:
    # Tanpa config(): teks yang sama tidak perlu memakai kuota lagi saat cara bacanya berubah.
    return hashlib.sha256(f"{model.key}\0{text}".encode()).hexdigest()


def embed_saved(prompts: list[str], model: search.Model, progress: Progress) -> list[list[float]]:
    """Embed bertahap dan simpan tiap tahap, supaya bisa dilanjutkan besok kalau kuota habis."""
    keys = [embedding_key(text, model) for text in prompts]
    database = sqlite3.connect(cache_dir() / "embeddings.sqlite")
    try:
        database.execute("create table if not exists embedding (key text primary key, vector blob)")
        known = {}
        for key in keys:
            if row := database.execute("select vector from embedding where key = ?", [key]).fetchone():
                known[key] = array("f", row[0]).tolist()
        missing = list({k: p for k, p in zip(keys, prompts) if k not in known}.items())
        for start in range(0, len(missing), BATCH):
            batch = missing[start : start + BATCH]
            progress(PAID if search.paying(model) else "Membuat embedding", len(known), len(keys))
            vectors = search.embed([text for _, text in batch], model)
            for (key, _), vector in zip(batch, vectors, strict=True):
                known[key] = vector
                database.execute("insert into embedding values (?, ?)", [key, array("f", vector).tobytes()])
            database.commit()
            progress(PAID if search.paying(model) else "Membuat embedding", len(known), len(keys))
    finally:
        database.close()
    return [known[key] for key in keys]


def sql(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def open_table(topic: str):
    if topic not in search.list_topics():
        search.create_table(topic, search.GEMINI)
    return search.connect().open_table(topic)


def stored_versions(table) -> dict[str, tuple[str, str]]:
    rows = table.search().select(["file", "sha", "config"]).limit(None).to_list()
    return {row["file"]: (row["sha"], row["config"]) for row in rows}


def index_file(table, name: str, path: Path, sha: str, progress: Progress) -> int:
    """Baca, potong, embed, lalu ganti semua potongan lama file ini."""
    model = search.model_of(table)
    chunks = split(path, sha, progress)
    prompts = [model.document.format(title=path.stem, text=chunk["text"]) for chunk in chunks]
    vectors = embed_saved(prompts, model, progress)
    rows = [
        {"id": f"{name}#{i}", "file": name, "sha": sha, "config": config(model), "vector": vector, **chunk}
        for i, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True))
    ]
    # Satu commit: potongan lama file ini diganti utuh, tidak pernah setengah jadi.
    (
        table.merge_insert("id")
        .when_matched_update_all()
        .when_not_matched_insert_all()
        .when_not_matched_by_source_delete(f"file = {sql(name)}")
        .execute(pa.Table.from_pylist(rows, schema=table.schema))
    )
    return len(rows)


def forget(shas: set[str]) -> None:
    """Isi file yang sudah diganti atau dihapus tidak boleh tertinggal di disk."""
    for sha in shas:
        for saved in cache_dir().glob(f"{sha}-*.json"):
            saved.unlink()


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def reason(error: Exception) -> str:
    return str(error).splitlines()[0] if str(error) else type(error).__name__


def ingest_file(topic: str, name: str, progress: Progress) -> int:
    """Indeks satu file tanpa menyentuh file lain di topik itu."""
    path = library.files(topic)[name]
    table, sha = open_table(topic), digest(path)
    old = stored_versions(table).get(name)
    if old == (sha, config(search.model_of(table))):
        return table.count_rows(f"file = {sql(name)}")
    count = index_file(table, name, path, sha, progress)
    if old:
        forget({old[0]} - {sha})
    return count


def ingest(topic: str) -> dict:
    """Samakan tabel topik dengan isi foldernya. Mengembalikan nasib tiap file."""
    found = library.files(topic)
    files = {name: path for name, path in found.items() if path.suffix.lower() in library.SUFFIXES}
    if not files:
        raise ValueError(f"Tidak ada dokumen yang didukung di topik {topic!r}. Indeks tidak diubah.")

    table = open_table(topic)
    current = config(search.model_of(table))
    indexed = stored_versions(table)
    report = {
        "indexed": {},
        "unchanged": [],
        "removed": sorted(indexed.keys() - files.keys()),
        "failed": {},
        "unsupported": sorted(found.keys() - files.keys()),
    }
    for name in report["removed"]:
        table.delete(f"file = {sql(name)}")

    shas = {name: digest(path) for name, path in files.items()}
    for name, path in files.items():
        if indexed.get(name) == (shas[name], current):
            report["unchanged"].append(name)
            continue
        print(f"Memproses {name} ...", flush=True)
        try:
            report["indexed"][name] = index_file(table, name, path, shas[name], lambda *_: None)
        except search.ServiceError:
            raise
        except Exception as error:  # satu file rusak tidak boleh menghentikan file lain
            report["failed"][name] = reason(error)
    forget({old for old, _ in indexed.values()} - set(shas.values()))
    return report


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Pakai: python -m rag.ingest <topik>")
    try:
        report = ingest(sys.argv[1])
    except (ValueError, search.ServiceError) as error:
        raise SystemExit(f"Berhenti: {error}") from error
    for name, count in report["indexed"].items():
        print(f"  diindeks       {name} ({count} potongan)")
    labels = {"unchanged": "tidak berubah", "removed": "dihapus", "unsupported": "tidak didukung"}
    for key, label in labels.items():
        for name in report[key]:
            print(f"  {label:<14} {name}")
    for name, reason in report["failed"].items():
        print(f"  GAGAL          {name}: {reason}")
    if report["failed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
