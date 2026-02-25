"""Pencarian di satu topik. Tidak memakai Docling, supaya image server tetap ringan."""

import json
import os
import time
from dataclasses import asdict, dataclass
from datetime import timedelta

import httpx2
import lancedb
import pyarrow as pa


@dataclass(frozen=True)
class Model:
    """Semua yang menentukan sebuah embedding. Dicatat di tabel tiap topik."""

    name: str
    dimensions: int
    query: str  # awalan resmi modelnya, dengan tempat untuk {text}
    document: str  # dengan tempat untuk {title} dan {text}
    provider: str = ""  # slug penyedia di OpenRouter

    @property
    def key(self) -> str:
        return "/".join(filter(None, [self.provider, self.name, str(self.dimensions)]))


OPENROUTER = "https://openrouter.ai/api/v1"
# Yang boleh dipilih saat topik dibuat. Ambang jaraknya ada di chat.MAX_DISTANCE.
MODELS = {
    "qwen": Model(
        "qwen/qwen3-embedding-8b",
        1024,
        "Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery:{text}",
        "{title}\n{text}",
        "primeintellect/bf16",
    ),
    "openai": Model("openai/text-embedding-3-small", 1024, "{text}", "{title}\n{text}", "azure"),
}
DEFAULT = MODELS["qwen"]
# Dipakai sampai 25 Desember 2026. Tabelnya tidak bisa dicari lagi, karena vektornya hanya cocok dengan modelnya.
RETIRED = Model("gemini-embedding-2", 768, "{text}", "{text}")


class UnknownTopic(ValueError):
    pass


class ServiceError(RuntimeError):
    """Isi error hanya untuk log. `message` untuk pengguna."""

    message = "Layanan AI memberi jawaban yang tidak lengkap. Coba lagi."


class MustWait(ServiceError):
    """Bukan salah dokumennya: upload menunggu dengan status `waiting`, bukan gagal."""

    waiting = ""
    seconds = 15 * 60.0  # sampai dicoba lagi


class RetiredModel(ServiceError):
    message = "Topik ini diindeks dengan model yang sudah tidak dipakai. Buat topik baru, lalu upload lagi dokumennya."


class OpenRouterError(ServiceError):
    message = "OpenRouter menolak permintaan ini. Penyebabnya ada di log server."


class CreditExhausted(OpenRouterError, MustWait):
    message = "Saldo OpenRouter habis, jadi pertanyaan ini belum terjawab. Isi saldonya, lalu coba lagi."
    waiting = "Saldo OpenRouter habis, menunggu diisi"


class RateLimited(OpenRouterError, MustWait):
    message = "OpenRouter sedang membatasi permintaan. Coba lagi sebentar lagi."
    waiting = "Permintaan dibatasi OpenRouter, menunggu dicoba lagi"


class OpenRouterDown(OpenRouterError, MustWait):
    message = "OpenRouter tidak bisa dihubungi. Coba lagi sebentar lagi."
    waiting = "OpenRouter tidak bisa dihubungi, menunggu dicoba lagi"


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
    return Model(**json.loads(record)) if record else RETIRED  # tabel sebelum ada catatan


def topic_model(topic: str) -> Model:
    return model_of(connect().open_table(topic)) if topic in list_topics() else DEFAULT


def list_topics() -> list[str]:
    return sorted(connect().list_tables())


def indexed_files(topic: str) -> set[str]:
    if topic not in list_topics():
        return set()
    rows = connect().open_table(topic).search().select(["file"]).limit(None).to_list()
    return {row["file"] for row in rows}


def embed(texts: list[str], model: Model, attempts: int = 6) -> list[list[float]]:
    """Satu embedding per teks. Teks harus sudah memakai awalan tugasnya."""
    if not model.provider:
        raise RetiredModel(f"{model.key} sudah tidak dipakai")
    vectors = openrouter(texts, model, attempts)
    if [len(vector) for vector in vectors] != [model.dimensions] * len(texts):
        sizes = sorted({len(vector) for vector in vectors})
        raise ServiceError(f"{model.key}: {len(vectors)} embedding berukuran {sizes} untuk {len(texts)} teks")
    return vectors


def only(provider: str, private: bool = True) -> dict:
    """Satu penyedia, karena penyedia lain bisa memakai presisi berbeda. `private`: tidak menyimpan data."""
    return {"only": [provider], "allow_fallbacks": False} | ({"zdr": True} if private else {})


def openrouter_headers() -> dict:
    if not os.environ.get("OPENROUTER_API_KEY"):
        raise OpenRouterError("OPENROUTER_API_KEY kosong di .env")
    return {"Authorization": f"Bearer {os.environ['OPENROUTER_API_KEY']}"}


def openrouter_error(answer: dict, status: int) -> OpenRouterError:
    problem = answer.get("error") or {}
    code = problem.get("code") or status
    source = (problem.get("metadata") or {}).get("limit_source", "")
    detail = f"OpenRouter ({code}): {problem.get('message')}"
    # Batas kredit pada key memakai 403, bukan 402.
    if code == 402 and source != "openrouter_in_flight_budget" or code == 403 and source:
        return CreditExhausted(detail)
    if code in (402, 429):
        return RateLimited(detail)
    if code == 408 or code >= 500:
        return OpenRouterDown(detail)
    return OpenRouterError(detail)


def openrouter(texts: list[str], model: Model, attempts: int) -> list[list[float]]:
    request = {
        "model": model.name,
        "input": texts,
        "dimensions": model.dimensions,
        "provider": only(model.provider),
    }
    headers = openrouter_headers()
    for attempt in range(attempts):
        if attempt:
            time.sleep(min(5 * 2 ** (attempt - 1), 60))
        try:
            response = httpx2.post(f"{OPENROUTER}/embeddings", json=request, headers=headers, timeout=60)
            answer = response.json()
        except httpx2.HTTPError as problem:
            error = OpenRouterDown(f"OpenRouter tidak bisa dihubungi: {problem}")
            continue
        except ValueError:
            error = OpenRouterDown(f"OpenRouter menjawab {response.status_code} tanpa JSON")
            continue
        if "data" in answer:
            return [item["embedding"] for item in sorted(answer["data"], key=lambda item: item["index"])]
        error = openrouter_error(answer, response.status_code)
        if not isinstance(error, RateLimited | OpenRouterDown):
            raise error
    raise error


def search(topic: str, query: str, limit: int = 8) -> list[dict]:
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
