"""Baca dokumen satu topik, potong, embed, lalu simpan ke tabel topik itu.

Pakai: uv run --env-file .env python -m rag.ingest <topik>
"""

import hashlib
import os
import re
import sqlite3
import sys
from array import array
from functools import cache
from itertools import groupby
from pathlib import Path

import pyarrow as pa
import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from docling.chunking import HybridChunker
from docling.datamodel.accelerator_options import AcceleratorOptions
from docling.datamodel.base_models import ConversionStatus, InputFormat
from docling.datamodel.pipeline_options import OcrMode, PdfPipelineOptions, TesseractCliOcrOptions
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling_core.transforms.chunker.tokenizer.huggingface import HuggingFaceTokenizer
from docling_core.types.doc import DoclingDocument

from rag import search

SUFFIXES = {".pdf", ".docx", ".xlsx", ".pptx", ".md", ".html"}
TOPIC_NAME = re.compile(r"[a-z0-9][a-z0-9_-]*")
MAX_TOKENS = 512
BATCH = 20
READER = "docling-tesseract"
# Berubahnya salah satu nilai ini membuat semua file diindeks ulang.
CONFIG = f"{READER}/{MAX_TOKENS}/{search.MODEL}/{search.DIMENSIONS}"
SCHEMA = pa.schema(
    {
        "id": pa.string(),
        "file": pa.string(),
        "sha": pa.string(),
        "config": pa.string(),
        "pages": pa.list_(pa.int32()),
        "location": pa.string(),
        "text": pa.string(),
        "vector": pa.list_(pa.float32(), search.DIMENSIONS),
    }
)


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
    ocr = TesseractCliOcrOptions(lang=["ind", "eng"], **({"mode": OcrMode.FULL_PAGE} if scan else {}))
    # GPU Mac gagal di macOS 14, dan homelab tidak punya GPU.
    options = PdfPipelineOptions(ocr_options=ocr, accelerator_options=AcceleratorOptions(device="cpu"))
    pdf = PdfFormatOption(pipeline_options=options)
    return DocumentConverter(format_options={InputFormat.PDF: pdf})


def read(path: Path, sha: str) -> list[DoclingDocument]:
    """Isi file. PDF dibaca per rangkaian halaman scan dan bukan scan."""
    if path.suffix.lower() != ".pdf":
        return [convert(path)]
    with pdfium.PdfDocument(path) as pdf:
        scans = [is_scan(page) for page in pdf]
    documents = []
    for scan, run in groupby(range(len(scans)), key=scans.__getitem__):
        pages = [index + 1 for index in run]
        # OCR lama, jadi hasilnya disimpan supaya kuota habis tidak mengulang dari awal.
        saved = cache_dir() / f"{sha}-{READER}-{pages[0]}-{pages[-1]}.json"
        if not saved.exists():
            document = convert(path, scan, (pages[0], pages[-1]))
            partial = saved.with_suffix(".tmp")
            document.save_as_json(partial)
            partial.replace(saved)
        documents.append(DoclingDocument.load_from_json(saved))
    return documents


def convert(path: Path, scan: bool = False, pages: tuple[int, int] | None = None) -> DoclingDocument:
    result = converter(scan).convert(path, **({"page_range": pages} if pages else {}))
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


def split(path: Path, sha: str) -> list[dict]:
    chunks = []
    for document in read(path, sha):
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
            text = chunker().contextualize(chunk)
            chunks.append({"text": text, "pages": pages, "location": location})
    if not chunks:
        raise ValueError("tidak ada teks yang terbaca")
    return chunks


# --- Menyimpan ---


def embed_chunks(title: str, texts: list[str]) -> list[list[float]]:
    """Embed bertahap dan simpan tiap tahap, supaya bisa dilanjutkan besok kalau kuota habis."""
    prompts = [f"title: {title} | text: {text}" for text in texts]
    keys = [hashlib.sha256(f"{CONFIG}\0{prompt}".encode()).hexdigest() for prompt in prompts]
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
            vectors = search.embed([prompt for _, prompt in batch])
            for (key, _), vector in zip(batch, vectors, strict=True):
                known[key] = vector
                database.execute("insert into embedding values (?, ?)", [key, array("f", vector).tobytes()])
            database.commit()
    finally:
        database.close()
    return [known[key] for key in keys]


def sql(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def ingest(topic: str) -> dict:
    """Samakan tabel topik dengan isi foldernya. Mengembalikan nasib tiap file."""
    root = Path(os.environ.get("DOCUMENTS_DIR") or "documents")
    topics = sorted(d.name for d in root.iterdir() if d.is_dir()) if root.is_dir() else []
    if topic not in topics:
        available = ", ".join(topics) or "-"
        raise search.UnknownTopic(f"Folder topik {topic!r} tidak ada di {root}. Yang ada: {available}")
    if not TOPIC_NAME.fullmatch(topic):
        raise ValueError(f"Nama topik {topic!r} hanya boleh berisi huruf kecil, angka, '-' dan '_'")
    folder = root / topic
    found = sorted(p for p in folder.rglob("*") if p.is_file() and not p.name.startswith((".", "~$")))
    files = {str(p.relative_to(folder)): p for p in found if p.suffix.lower() in SUFFIXES}
    if not files:
        raise ValueError(f"Tidak ada dokumen yang didukung di {folder}. Indeks tidak diubah.")

    table = search.connect().create_table(topic, schema=SCHEMA, exist_ok=True)
    stored = table.search().select(["file", "sha", "config"]).limit(None).to_list()
    indexed = {row["file"]: (row["sha"], row["config"]) for row in stored}
    report = {
        "indexed": {},
        "unchanged": [],
        "removed": sorted(indexed.keys() - files.keys()),
        "failed": {},
        "unsupported": [str(p.relative_to(folder)) for p in found if p.suffix.lower() not in SUFFIXES],
    }
    for name in report["removed"]:
        table.delete(f"file = {sql(name)}")

    shas = {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in files.items()}
    for name, path in files.items():
        sha = shas[name]
        if indexed.get(name) == (sha, CONFIG):
            report["unchanged"].append(name)
            continue
        print(f"Memproses {name} ...", flush=True)
        try:
            chunks = split(path, sha)
        except Exception as error:  # satu file rusak tidak boleh menghentikan file lain
            report["failed"][name] = str(error).splitlines()[0] if str(error) else type(error).__name__
            continue
        vectors = embed_chunks(path.stem, [chunk["text"] for chunk in chunks])
        rows = [
            {"id": f"{name}#{i}", "file": name, "sha": sha, "config": CONFIG, "vector": vector, **chunk}
            for i, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True))
        ]
        # Satu commit: potongan lama file ini diganti utuh, tidak pernah setengah jadi.
        (
            table.merge_insert("id")
            .when_matched_update_all()
            .when_not_matched_insert_all()
            .when_not_matched_by_source_delete(f"file = {sql(name)}")
            .execute(pa.Table.from_pylist(rows, schema=SCHEMA))
        )
        report["indexed"][name] = len(rows)

    # Isi file yang sudah diganti atau dihapus tidak boleh tertinggal di disk.
    for sha in {old for old, _ in indexed.values()} - set(shas.values()):
        for saved in cache_dir().glob(f"{sha}-*.json"):
            saved.unlink()
    return report


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("Pakai: python -m rag.ingest <topik>")
    try:
        report = ingest(sys.argv[1])
    except (ValueError, search.EmbeddingError) as error:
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
