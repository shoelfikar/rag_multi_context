"""Pencarian di satu topik. Tidak memakai Docling, supaya image server tetap ringan."""

import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta, timezone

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
    provider: str = ""  # slug penyedia di OpenRouter; kosong berarti Gemini langsung

    @property
    def key(self) -> str:
        return "/".join(filter(None, [self.provider, self.name, str(self.dimensions)]))

    @property
    def service(self) -> str:
        return "OpenRouter" if self.provider else "Gemini"


OPENROUTER = "https://openrouter.ai/api/v1/embeddings"
WIB = timezone(timedelta(hours=7))
VERTEX = "google-vertex"
SHORT_WAIT = 90  # detik; batas per menit terbuka sebelum ini, batas per hari biasanya tidak

free_again = 0.0  # jam kuota embedding gratis Gemini terbuka lagi, menurut Google
GEMINI = Model(
    "gemini-embedding-2", 768, "task: search result | query: {text}", "title: {title} | text: {text}"
)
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
    "gemini": GEMINI,
}


class UnknownTopic(ValueError):
    pass


class ServiceError(RuntimeError):
    """Isi error hanya untuk log. `message` untuk pengguna, `service` untuk antrean."""

    service = ""
    message = "Layanan AI memberi jawaban yang tidak lengkap. Coba lagi."


class MustWait(ServiceError):
    """Bukan salah dokumennya: upload menunggu dengan status `waiting`, bukan gagal."""

    waiting = ""
    seconds = 15 * 60.0  # sampai dicoba lagi


class GeminiError(ServiceError):
    service = "Gemini"
    message = "Gemini tidak bisa menjawab saat ini. Coba lagi sebentar lagi."


class QuotaExceeded(GeminiError, MustWait):
    message = "Kuota Gemini gratis sedang habis, jadi pertanyaan ini belum terjawab. Coba lagi nanti."
    waiting = "Kuota Gemini habis, menunggu dicoba lagi"

    def __init__(self, detail: str, seconds: float = 60):
        super().__init__(detail)
        self.seconds = seconds


class OpenRouterError(ServiceError):
    service = "OpenRouter"
    message = "OpenRouter menolak model topik ini. Penyebabnya ada di log server."
    reason = "OpenRouter menolak permintaan"


class KeyMissing(OpenRouterError):
    reason = "key OpenRouter belum diisi"


class CreditExhausted(OpenRouterError, MustWait):
    message = "Saldo OpenRouter habis, jadi pertanyaan ini belum terjawab. Isi saldonya, lalu coba lagi."
    waiting = "Saldo OpenRouter habis, menunggu diisi"
    reason = "saldo OpenRouter habis"


class RateLimited(OpenRouterError, MustWait):
    message = "OpenRouter sedang membatasi permintaan. Coba lagi sebentar lagi."
    waiting = "Permintaan dibatasi OpenRouter, menunggu dicoba lagi"
    reason = "OpenRouter sedang membatasi permintaan"


class OpenRouterDown(OpenRouterError, MustWait):
    message = "OpenRouter tidak bisa dihubungi. Coba lagi sebentar lagi."
    waiting = "OpenRouter tidak bisa dihubungi, menunggu dicoba lagi"
    reason = "OpenRouter tidak bisa dihubungi"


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


def topic_model(topic: str) -> Model:
    return model_of(connect().open_table(topic)) if topic in list_topics() else GEMINI


def list_topics() -> list[str]:
    return sorted(connect().list_tables())


def indexed_files(topic: str) -> set[str]:
    if topic not in list_topics():
        return set()
    rows = connect().open_table(topic).search().select(["file"]).limit(None).to_list()
    return {row["file"] for row in rows}


@contextmanager
def gemini(attempts: int, **retries):
    """Klien Gemini, dengan error yang bisa dibaca pengguna."""
    if not os.environ.get("GEMINI_API_KEY"):
        raise GeminiError("GEMINI_API_KEY kosong. Jalankan dengan `uv run --env-file .env`.")
    retry = types.HttpRetryOptions(attempts=attempts, initial_delay=5, max_delay=60, **retries)
    try:
        # Tanpa batas waktu (milidetik), satu permintaan pernah menggantung 20 menit.
        yield genai.Client(http_options=types.HttpOptions(retry_options=retry, timeout=60_000))
    except errors.APIError as error:
        if error.code == 429:
            raise QuotaExceeded(f"Kuota Gemini habis: {error.message}", retry_delay(error)) from error
        raise GeminiError(f"Gemini menolak permintaan ({error.code}): {error.message}") from error
    except httpx2.HTTPError as error:
        raise GeminiError(f"Gemini tidak bisa dihubungi: {error}") from error


def retry_delay(error: errors.APIError) -> float:
    """Detik sampai kuota terbuka lagi, dari RetryInfo di jawaban Google."""
    details = error.details.get("error", {}).get("details", []) if isinstance(error.details, dict) else []
    delays = [item["retryDelay"] for item in details if "retryDelay" in item]
    return float(delays[0].rstrip("s")) if delays else 60


def embed(texts: list[str], model: Model, attempts: int = 6) -> list[list[float]]:
    """Satu embedding per teks. Teks harus sudah memakai awalan tugasnya."""
    if not model.provider:
        vectors = free_or_paid(texts, model, attempts)
    elif model.provider == VERTEX:
        vectors = vertex(texts, model, attempts)
    else:
        vectors = openrouter(texts, model, attempts)
    if [len(vector) for vector in vectors] != [model.dimensions] * len(texts):
        sizes = sorted({len(vector) for vector in vectors})
        raise ServiceError(f"{model.key}: {len(vectors)} embedding berukuran {sizes} untuk {len(texts)} teks")
    return vectors


def paying(model: Model) -> bool:
    """Apakah embedding Gemini langsung sedang dilanjutkan lewat jalur berbayar."""
    return not model.provider and time.time() < free_again


def free_or_paid(texts: list[str], model: Model, attempts: int) -> list[list[float]]:
    """Gemini gratis, atau model yang sama lewat OpenRouter selama kuotanya habis.

    Vektor kedua jalur sama persis, jadi catatan model dan cache tidak berubah.
    """
    global free_again
    waits = attempts - 2  # pertanyaan (2 percobaan) tidak menunggu batas per menit
    while not paying(model):
        try:
            return gemini_vectors(texts, model, attempts)
        except QuotaExceeded as full:
            if full.seconds > SHORT_WAIT or waits <= 0:
                print(full, flush=True)
                free_again = time.time() + full.seconds
                break
            waits -= 1
            time.sleep(full.seconds)
    try:
        return vertex(texts, replace(model, name=f"google/{model.name}", provider=VERTEX), attempts)
    except OpenRouterError as closed:
        until = f"sampai pukul {datetime.fromtimestamp(free_again, WIB):%H.%M} WIB, dan {closed.reason}"
        both = QuotaExceeded(f"Kuota Gemini habis {until}: {closed}", free_again - time.time())
        both.waiting = f"Kuota Gemini habis {until}"
        both.message = f"Kuota Gemini gratis habis {until}, jadi pertanyaan ini belum terjawab."
        raise both from closed


def vertex(texts: list[str], model: Model, attempts: int) -> list[list[float]]:
    # Vertex hanya menerima satu teks; lebih dari itu dijawab 404 "No allowed providers".
    with ThreadPoolExecutor(16) as pool:
        return [v for [v] in pool.map(lambda text: openrouter([text], model, attempts), texts)]


def gemini_vectors(texts: list[str], model: Model, attempts: int) -> list[list[float]]:
    # Tanpa 429: kuota habis diurus free_or_paid, dan mengulangnya di sini membuang 2,5 menit.
    with gemini(attempts, http_status_codes=[408, 500, 502, 503, 504]) as client:
        response = client.models.embed_content(
            model=model.name,
            # List string digabung diam-diam menjadi satu embedding, jadi pakai Content.
            contents=[types.Content(parts=[types.Part(text=text)]) for text in texts],
            config=types.EmbedContentConfig(output_dimensionality=model.dimensions),
        )
    return [embedding.values for embedding in response.embeddings]


def openrouter(texts: list[str], model: Model, attempts: int) -> list[list[float]]:
    if not os.environ.get("OPENROUTER_API_KEY"):
        raise KeyMissing("OPENROUTER_API_KEY kosong di .env")
    request = {
        "model": model.name,
        "input": texts,
        "dimensions": model.dimensions,
        # Satu penyedia yang tidak menyimpan data. Penyedia lain bisa memakai presisi berbeda.
        "provider": {"only": [model.provider], "allow_fallbacks": False, "zdr": True},
    }
    headers = {"Authorization": f"Bearer {os.environ['OPENROUTER_API_KEY']}"}
    for attempt in range(attempts):
        if attempt:
            time.sleep(min(5 * 2 ** (attempt - 1), 60))
        try:
            response = httpx2.post(OPENROUTER, json=request, headers=headers, timeout=60)
            answer = response.json()
        except httpx2.HTTPError as problem:
            error = OpenRouterDown(f"OpenRouter tidak bisa dihubungi: {problem}")
            continue
        except ValueError:
            error = OpenRouterDown(f"OpenRouter menjawab {response.status_code} tanpa JSON")
            continue
        if "data" in answer:
            return [item["embedding"] for item in sorted(answer["data"], key=lambda item: item["index"])]
        problem = answer.get("error") or {}
        code = problem.get("code") or response.status_code
        source = (problem.get("metadata") or {}).get("limit_source", "")
        detail = f"OpenRouter ({code}): {problem.get('message')}"
        # Batas kredit pada key memakai 403, bukan 402.
        if code == 402 and source != "openrouter_in_flight_budget" or code == 403 and source:
            raise CreditExhausted(detail)
        if code in (402, 429):
            error = RateLimited(detail)
        elif code == 408 or code >= 500:
            error = OpenRouterDown(detail)
        else:
            raise OpenRouterError(detail)
    raise error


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
