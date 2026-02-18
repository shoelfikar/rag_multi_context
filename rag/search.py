"""Pencarian di satu topik. Tidak memakai Docling, supaya image server tetap ringan."""

import os
from datetime import timedelta

import httpx
import lancedb
from google import genai
from google.genai import errors, types

MODEL = "gemini-embedding-2"
DIMENSIONS = 768


class UnknownTopic(ValueError):
    pass


class EmbeddingError(RuntimeError):
    pass


class QuotaExceeded(EmbeddingError):
    pass


def connect() -> lancedb.DBConnection:
    # Interval nol: proses yang sudah lama terbuka langsung melihat dokumen baru.
    return lancedb.connect(
        os.environ.get("DATA_DIR", "data"), read_consistency_interval=timedelta(0)
    )


def list_topics() -> list[str]:
    return sorted(connect().list_tables())


def indexed_files(topic: str) -> set[str]:
    if topic not in list_topics():
        return set()
    rows = connect().open_table(topic).search().select(["file"]).limit(None).to_list()
    return {row["file"] for row in rows}


def embed(texts: list[str]) -> list[list[float]]:
    """Satu embedding per teks. Teks harus sudah memakai awalan tugasnya."""
    if not os.environ.get("GEMINI_API_KEY"):
        raise EmbeddingError("GEMINI_API_KEY kosong. Jalankan dengan `uv run --env-file .env`.")
    # 429 dicoba lagi sampai melewati batas per menit; batas per hari tetap gagal.
    retry = types.HttpRetryOptions(attempts=6, initial_delay=5, max_delay=60)
    client = genai.Client(http_options=types.HttpOptions(retry_options=retry))
    try:
        response = client.models.embed_content(
            model=MODEL,
            # List string digabung diam-diam menjadi satu embedding, jadi pakai Content.
            contents=[types.Content(parts=[types.Part(text=text)]) for text in texts],
            config=types.EmbedContentConfig(output_dimensionality=DIMENSIONS),
        )
    except errors.APIError as error:
        if error.code == 429:
            raise QuotaExceeded(f"Kuota Gemini habis: {error.message}") from error
        raise EmbeddingError(f"Gemini menolak permintaan ({error.code}): {error.message}") from error
    except httpx.HTTPError as error:
        raise EmbeddingError(f"Gemini tidak bisa dihubungi: {error}") from error
    vectors = [embedding.values for embedding in response.embeddings]
    if len(vectors) != len(texts):
        raise EmbeddingError(f"Gemini mengembalikan {len(vectors)} embedding untuk {len(texts)} teks")
    return vectors


def search(topic: str, query: str, limit: int = 5) -> list[dict]:
    """Potongan terdekat dari satu topik: text, file, location, pages, distance."""
    topics = list_topics()
    if topic not in topics:
        raise UnknownTopic(f"Topik {topic!r} tidak ada. Topik yang tersedia: {', '.join(topics) or '-'}")
    if not query.strip():
        raise ValueError("Pertanyaan kosong")
    [vector] = embed([f"task: search result | query: {query}"])
    rows = connect().open_table(topic).search(vector).distance_type("cosine").limit(limit).to_list()
    return [
        {key: row[key] for key in ("text", "file", "location", "pages")} | {"distance": row["_distance"]}
        for row in rows
    ]
