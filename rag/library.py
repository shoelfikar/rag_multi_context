"""Folder topik dan antrean upload. Tanpa Docling, supaya backend web tetap ringan."""

import os
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from rag import search

SUFFIXES = {".pdf", ".docx", ".xlsx", ".pptx", ".md", ".html"}
TOPIC_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
MAX_ATTEMPTS = 3


def documents_dir() -> Path:
    return Path(os.environ.get("DOCUMENTS_DIR") or "documents")


def topics() -> list[str]:
    root = documents_dir()
    return sorted(d.name for d in root.iterdir() if d.is_dir()) if root.is_dir() else []


def check_name(topic: str) -> None:
    if not TOPIC_NAME.fullmatch(topic):
        raise ValueError(
            "Nama topik hanya boleh berisi huruf kecil, angka, '-' dan '_', maksimal 40 karakter"
        )


def topic_folder(topic: str) -> Path:
    if topic not in topics():
        available = ", ".join(topics()) or "-"
        raise search.UnknownTopic(
            f"Folder topik {topic!r} tidak ada di {documents_dir()}. Yang ada: {available}"
        )
    check_name(topic)
    return documents_dir() / topic


def create_topic(topic: str, model: search.Model = search.GEMINI) -> None:
    check_name(topic)
    # Indeks yang tertinggal tanpa foldernya mungkin memakai model lain.
    if topic in topics() or topic in search.list_topics():
        raise FileExistsError(f"Topik {topic!r} sudah ada")
    search.create_table(topic, model)
    (documents_dir() / topic).mkdir(parents=True)


def files(topic: str) -> dict[str, Path]:
    """Semua file di folder topik, kecuali file tersembunyi dan file kunci Office."""
    folder = topic_folder(topic)
    found = sorted(p for p in folder.rglob("*") if p.is_file() and not p.name.startswith((".", "~$")))
    return {str(p.relative_to(folder)): p for p in found}


# --- Antrean: satu baris per file, supaya upload ulang mengganti status lama ---


@contextmanager
def database():
    path = Path(os.environ.get("DATA_DIR", "data"))
    path.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path / "jobs.sqlite", timeout=30)
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            connection.execute(
                """create table if not exists job (
                    id integer primary key autoincrement, topic text, file text,
                    state text default 'queued', detail text default '',
                    done integer default 0, total integer default 0,
                    attempts integer default 0, unique (topic, file))"""
            )
            yield connection
    finally:
        connection.close()


def enqueue(topic: str, file: str) -> None:
    with database() as db:
        db.execute("insert or replace into job (topic, file) values (?, ?)", [topic, file])


def claim(skip: list[str] = []) -> dict | None:
    """Ambil file tertua yang menunggu, di luar topik `skip`, dan tandai sedang diproses."""
    with database() as db:
        row = db.execute(
            f"select * from job where state = 'queued' and topic not in ({', '.join('?' * len(skip))})"
            " order by id limit 1",
            skip,
        ).fetchone()
        if row:
            db.execute(
                "update job set state = 'running', detail = '', attempts = attempts + 1 where id = ?",
                [row["id"]],
            )
        return dict(row) if row else None


def update(job: int, **values) -> None:
    assert values.keys() <= {"state", "detail", "done", "total", "attempts"}
    assignments = ", ".join(f"{column} = ?" for column in values)
    with database() as db:
        db.execute(f"update job set {assignments} where id = ?", [*values.values(), job])


def recover() -> None:
    """Dipanggil saat worker mulai: file yang terputus diulang, kecuali terus-menerus gagal."""
    with database() as db:
        db.execute(
            "update job set state = 'failed', detail = ? where state = 'running' and attempts >= ?",
            ["Proses terhenti berulang kali. File mungkin terlalu besar untuk memori server.", MAX_ATTEMPTS],
        )
        db.execute("update job set state = 'queued' where state = 'running'")


def documents(topic: str) -> list[dict]:
    """Status tiap file di topik, termasuk yang diindeks lewat terminal."""
    names = [name for name, path in files(topic).items() if path.suffix.lower() in SUFFIXES]
    with database() as db:
        jobs = {row["file"]: dict(row) for row in db.execute("select * from job where topic = ?", [topic])}
    indexed = search.indexed_files(topic)
    result = []
    for name in names:
        state = "done" if name in indexed else "missing"
        job = jobs.get(name) or {"state": state, "detail": "", "done": 0, "total": 0}
        result.append({"file": name} | {key: job[key] for key in ("state", "detail", "done", "total")})
    return result
