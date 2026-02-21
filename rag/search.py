"""Pencarian di satu topik. Tidak memakai Docling, supaya image server tetap ringan."""

import json
import os
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import timedelta

import httpx2
import lancedb
import pyarrow as pa
from google import genai
from google.genai import errors, types


@dataclass(frozen=True)
class Model:
    """Semua yang menentukan sebuah embedding. Dicatat di tabel tiap topik."""

    name: str
    dimensions: int
    query: str  # awalan resmi modelnya, dengan tempat untuk {text}
    document: str  # dengan tempat untuk {title} dan {text}

    @property
    def key(self) -> str:
        return f"{self.name}/{self.dimensions}"


GEMINI = Model(
    "gemini-embedding-2", 768, "task: search result | query: {text}", "title: {title} | text: {text}"
)


class UnknownTopic(ValueError):
    pass


class GeminiError(RuntimeError):
    pass


class QuotaExceeded(GeminiError):
    pass


def connect() -> lancedb.DBConnection:
    # Interval nol: proses yang sudah lama terbuka langsung melihat dokumen baru.
    return lancedb.connect(
        os.environ.get("DATA_DIR", "data"), read_consistency_interval=timedelta(0)
    )


def create_table(topic: str, model: Model) -> None:
    """Tabel kosong yang mencatat modelnya."""
    fields = {
        "id": pa.string(),
        "file": pa.string(),
        "sha": pa.string(),
        "config": pa.string(),
        "pages": pa.list_(pa.int32()),
        "location": pa.string(),
        "text": pa.string(),
        "vector": pa.list_(pa.float32(), model.dimensions),
    }
    connect().create_table(topic, schema=pa.schema(fields, {"embedding": json.dumps(asdict(model))}))


def model_of(table) -> Model:
    """Model yang membuat tabel ini. Model lain memberi hasil ngawur tanpa error."""
    record = (table.schema.metadata or {}).get(b"embedding")
    return Model(**json.loads(record)) if record else GEMINI  # tabel lama selalu memakai Gemini


def list_topics() -> list[str]:
    return sorted(connect().list_tables())


def indexed_files(topic: str) -> set[str]:
    if topic not in list_topics():
        return set()
    rows = connect().open_table(topic).search().select(["file"]).limit(None).to_list()
    return {row["file"] for row in rows}


@contextmanager
def gemini(attempts: int):
    """Klien Gemini, dengan error yang bisa dibaca pengguna."""
    if not os.environ.get("GEMINI_API_KEY"):
        raise GeminiError("GEMINI_API_KEY kosong. Jalankan dengan `uv run --env-file .env`.")
    retry = types.HttpRetryOptions(attempts=attempts, initial_delay=5, max_delay=60)
    try:
        # Tanpa batas waktu (milidetik), satu permintaan pernah menggantung 20 menit.
        yield genai.Client(http_options=types.HttpOptions(retry_options=retry, timeout=60_000))
    except errors.APIError as error:
        if error.code == 429:
            raise QuotaExceeded(f"Kuota Gemini habis: {error.message}") from error
        raise GeminiError(f"Gemini menolak permintaan ({error.code}): {error.message}") from error
    except httpx2.HTTPError as error:
        raise GeminiError(f"Gemini tidak bisa dihubungi: {error}") from error


def embed(texts: list[str], model: Model, attempts: int = 6) -> list[list[float]]:
    """Satu embedding per teks. Teks harus sudah memakai awalan tugasnya.

    Enam percobaan cukup untuk melewati batas per menit; batas per hari tetap gagal.
    """
    with gemini(attempts) as client:
        response = client.models.embed_content(
            model=model.name,
            # List string digabung diam-diam menjadi satu embedding, jadi pakai Content.
            contents=[types.Content(parts=[types.Part(text=text)]) for text in texts],
            config=types.EmbedContentConfig(output_dimensionality=model.dimensions),
        )
    vectors = [embedding.values for embedding in response.embeddings]
    if len(vectors) != len(texts):
        raise GeminiError(f"Gemini mengembalikan {len(vectors)} embedding untuk {len(texts)} teks")
    return vectors


def search(topic: str, query: str, limit: int = 5) -> list[dict]:
    """Potongan terdekat dari satu topik: text, file, location, pages, distance."""
    topics = list_topics()
    if topic not in topics:
        raise UnknownTopic(f"Topik {topic!r} tidak ada. Topik yang tersedia: {', '.join(topics) or '-'}")
    if not query.strip():
        raise ValueError("Pertanyaan kosong")
    table = connect().open_table(topic)
    model = model_of(table)
    [vector] = embed([model.query.format(text=query)], model, attempts=2)
    rows = table.search(vector).distance_type("cosine").limit(limit).to_list()
    return [
        {key: row[key] for key in ("text", "file", "location", "pages")} | {"distance": row["_distance"]}
        for row in rows
    ]
