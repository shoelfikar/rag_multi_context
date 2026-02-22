import json
import socket
import threading
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import pytest

from rag import ingest, library, search

SECRETS = {
    "perpajakan": "Kucing ungu membayar pajak di bulan purnama.",
    "imigrasi": "Naga hijau menyimpan paspor di dalam lemari es.",
    "resep": "Robot perak menggoreng tempe memakai cahaya bintang.",
}


@pytest.fixture
def topics(write):
    for topic, secret in SECRETS.items():
        write(f"{topic}/a.md", f"# Rahasia\n\n{secret}\n\n# Lain\n\nIsi umum tentang dokumen.")
        ingest.ingest(topic)


@pytest.mark.parametrize("topic", ["", "tidakada", "../imigrasi", "Imigrasi", "imigrasi ", "imigrasi.lance", None])
def test_unknown_topic_is_refused_with_the_list(topics, topic, monkeypatch):
    monkeypatch.setattr(search, "embed", lambda *_: pytest.fail("tidak boleh memanggil Gemini"))
    with pytest.raises(search.UnknownTopic, match="imigrasi, perpajakan, resep"):
        search.search(topic, "paspor")


def test_empty_query_is_refused(topics):
    with pytest.raises(ValueError, match="kosong"):
        search.search("imigrasi", "  ")


@pytest.mark.parametrize("home", SECRETS)
def test_topics_never_leak(topics, home):
    for topic in SECRETS:
        found = [hit["text"] for hit in search.search(topic, SECRETS[home], limit=100)]
        assert any(SECRETS[home] in text for text in found) == (topic == home)


def test_each_topic_is_searched_with_the_model_that_indexed_it(write):
    """Dimensinya sama, jadi model yang tertukar tidak menimbulkan error, hanya hasil yang ngawur."""
    other = search.Model("model-lain", search.GEMINI.dimensions, "tanya: {text}", "isi: {title} {text}")
    library.create_topic("lama")
    library.create_topic("baru", other)
    for topic in ("lama", "baru"):
        for name, secret in SECRETS.items():
            write(f"{topic}/{name}.md", f"# {name}\n\n{secret}")
        ingest.ingest(topic)
        for name, secret in SECRETS.items():
            hit = search.search(topic, secret)[0]
            assert hit["file"] == f"{name}.md" and hit["distance"] < 0.5
    assert search.model_of(search.connect().open_table("baru")) == other


def test_table_without_a_record_belongs_to_gemini(topics):
    table = search.connect().open_table("resep")
    search.connect().create_table("sebelumnya", table.to_arrow().replace_schema_metadata(None))
    assert search.model_of(search.connect().open_table("sebelumnya")) == search.GEMINI
    assert SECRETS["resep"] in search.search("sebelumnya", SECRETS["resep"])[0]["text"]


def test_leftover_index_blocks_a_new_topic_with_that_name(topics, documents):
    (documents / "resep/a.md").unlink()
    (documents / "resep").rmdir()
    with pytest.raises(FileExistsError):
        library.create_topic("resep")


def test_result_has_text_file_and_location(topics):
    hit = search.search("imigrasi", SECRETS["imigrasi"])[0]
    assert SECRETS["imigrasi"] in hit["text"]
    assert (hit["file"], hit["location"]) == ("a.md", "bagian Rahasia")
    assert set(hit) == {"text", "file", "location", "pages", "distance"}


def fake_client(monkeypatch, vectors_for):
    calls = []

    def embed_content(**kwargs):
        calls.append(kwargs)
        vectors = vectors_for(kwargs["contents"])
        return SimpleNamespace(embeddings=[SimpleNamespace(values=v) for v in vectors])

    monkeypatch.setenv("GEMINI_API_KEY", "tes")
    monkeypatch.setattr(
        search.genai, "Client", lambda **_: SimpleNamespace(models=SimpleNamespace(embed_content=embed_content))
    )
    return calls


def test_embed_sends_each_text_as_its_own_content(monkeypatch):
    calls = fake_client(monkeypatch, lambda contents: [[1.0] * 768] * len(contents))
    assert len(search.embed(["a", "b", "c"], search.GEMINI)) == 3
    assert [content.parts[0].text for content in calls[0]["contents"]] == ["a", "b", "c"]


def test_embed_refuses_a_merged_embedding(monkeypatch):
    fake_client(monkeypatch, lambda contents: [[1.0] * 768])
    with pytest.raises(search.ServiceError, match=r"1 embedding berukuran \[768\] untuk 2 teks"):
        search.embed(["a", "b"], search.GEMINI)


def test_silent_gemini_is_given_up(monkeypatch):
    """Server yang menerima sambungan tetapi tidak pernah menjawab."""
    with socket.create_server(("127.0.0.1", 0)) as server:
        monkeypatch.setenv("GEMINI_API_KEY", "palsu")
        monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", f"http://127.0.0.1:{server.getsockname()[1]}")
        real = search.types.HttpOptions
        monkeypatch.setattr(
            search.types, "HttpOptions", lambda **options: real(**options | {"timeout": options["timeout"] // 200})
        )
        with pytest.raises(search.GeminiError, match="tidak bisa dihubungi"):
            search.embed(["a"], search.GEMINI, attempts=1)


ROUTED = search.Model("pabrik/model", 2, "{text}", "{title} {text}", "penyedia/bf16")


@pytest.fixture
def openrouter(monkeypatch):
    """Server palsu: isi `replies` dengan (status, isi), lalu periksa `requests`."""
    replies, requests = [], []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            requests.append((dict(self.headers), body))
            status, reply = replies.pop(0)
            self.send_response(status)
            self.end_headers()
            self.wfile.write(reply if isinstance(reply, bytes) else json.dumps(reply).encode())

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    monkeypatch.setattr(search, "OPENROUTER", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setattr(search.time, "sleep", lambda seconds: None)
    monkeypatch.setenv("OPENROUTER_API_KEY", "rahasia-tes")
    yield SimpleNamespace(replies=replies, requests=requests)
    server.shutdown()
    server.server_close()


def vectors(*pairs):
    return 200, {"data": [{"index": index, "embedding": vector} for index, vector in pairs]}


def error(code, **metadata):
    return code, {"error": {"code": code, "message": "rincian", "metadata": metadata}}


def test_openrouter_request_is_pinned_to_one_provider_without_retention(openrouter):
    openrouter.replies.append(vectors((1, [0.0, 1.0]), (0, [1.0, 0.0])))
    assert search.embed(["a", "b"], ROUTED) == [[1.0, 0.0], [0.0, 1.0]]
    [(headers, body)] = openrouter.requests
    assert headers["Authorization"] == "Bearer rahasia-tes"
    assert body == {
        "model": "pabrik/model",
        "input": ["a", "b"],
        "dimensions": 2,
        "provider": {"only": ["penyedia/bf16"], "allow_fallbacks": False, "zdr": True},
    }


def test_vertex_gets_one_text_per_request(openrouter):
    openrouter.replies += [vectors((0, [1.0, 0.0]))] * 3
    assert len(search.embed(["a", "b", "c"], replace(ROUTED, provider="google-vertex"))) == 3
    assert sorted(body["input"] for _, body in openrouter.requests) == [["a"], ["b"], ["c"]]


@pytest.mark.parametrize("reply", [vectors((0, [1.0, 0.0])), vectors((0, [1.0]), (1, [1.0])), (200, {"data": []})])
def test_wrong_number_or_size_of_vectors_is_refused(openrouter, reply):
    openrouter.replies.append(reply)
    with pytest.raises(search.ServiceError, match="untuk 2 teks"):
        search.embed(["a", "b"], ROUTED)


@pytest.mark.parametrize(
    ("reply", "expected", "tries"),
    [
        (error(402), search.CreditExhausted, 1),
        (error(403, limit_source="openrouter_key_limit"), search.CreditExhausted, 1),
        (error(402, limit_source="openrouter_in_flight_budget"), search.RateLimited, 2),
        (error(429), search.RateLimited, 2),
        (error(503), search.OpenRouterDown, 2),
        ((502, b"<html>"), search.OpenRouterDown, 2),
        (error(403), search.OpenRouterError, 1),
        (error(404), search.OpenRouterError, 1),
        ((200, {}), search.OpenRouterError, 1),
    ],
)
def test_each_openrouter_failure_has_its_own_error(openrouter, reply, expected, tries):
    openrouter.replies += [reply] * 2
    with pytest.raises(search.OpenRouterError) as caught:
        search.embed(["a"], ROUTED, attempts=2)
    assert type(caught.value) is expected and len(openrouter.requests) == tries
    assert "rahasia-tes" not in str(caught.value)


def test_openrouter_recovers_after_a_short_failure(openrouter):
    openrouter.replies += [error(429), vectors((0, [1.0, 0.0]))]
    assert search.embed(["a"], ROUTED) == [[1.0, 0.0]]


def test_unreachable_openrouter_and_missing_key(monkeypatch):
    monkeypatch.setattr(search, "OPENROUTER", "http://127.0.0.1:1")
    monkeypatch.setenv("OPENROUTER_API_KEY", "rahasia-tes")
    with pytest.raises(search.OpenRouterDown):
        search.embed(["a"], ROUTED, attempts=1)
    monkeypatch.delenv("OPENROUTER_API_KEY")
    with pytest.raises(search.OpenRouterError, match="kosong"):
        search.embed(["a"], ROUTED)


def test_saved_embeddings_are_kept_apart():
    base = ingest.embedding_key("teks", ROUTED)
    for change in ({"name": "x"}, {"dimensions": 3}, {"provider": "lain"}):
        assert ingest.embedding_key("teks", replace(ROUTED, **change)) != base


# --- Kuota gratis Gemini habis ---


def quota_error(delay):
    """Jawaban asli Google saat batas harian habis, direkam 24 Desember 2026. Hanya waktu tunggunya diganti."""
    detail = {
        "error": {
            "code": 429,
            "message": "You exceeded your current quota, please check your plan and billing details.",
            "status": "RESOURCE_EXHAUSTED",
            "details": [
                {"@type": "type.googleapis.com/google.rpc.Help", "links": []},
                {
                    "@type": "type.googleapis.com/google.rpc.QuotaFailure",
                    "violations": [
                        {
                            "quotaMetric": "generativelanguage.googleapis.com/embed_content_free_tier_requests",
                            "quotaId": "EmbedContentRequestsPerDayPerProjectPerModel-FreeTier",
                            "quotaValue": "1000",
                        }
                    ],
                },
                {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": delay},
            ],
        }
    }
    return search.errors.ClientError(429, detail)


@pytest.fixture
def clock(monkeypatch):
    """Jam tiruan, mulai pukul 09.41.59 WIB saat error di atas direkam."""
    now = SimpleNamespace(time=1_798_080_119.0, slept=[])

    def sleep(seconds):
        now.slept.append(seconds)
        now.time += seconds

    monkeypatch.setattr(search.time, "time", lambda: now.time)
    monkeypatch.setattr(search.time, "sleep", sleep)
    return now


@pytest.fixture
def gemini(monkeypatch):
    """Gemini langsung yang menjawab dari `replies`; kalau kosong, selalu berhasil."""
    replies = []

    def answer(contents):
        if replies:
            raise replies.pop(0)
        return [[1.0] * 768] * len(contents)

    return SimpleNamespace(replies=replies, calls=fake_client(monkeypatch, answer))


def paid_reply():
    return vectors((0, [2.0] * 768))


def test_daily_quota_continues_through_openrouter_until_it_reopens(gemini, openrouter, clock):
    gemini.replies.append(quota_error("19081s"))
    openrouter.replies += [paid_reply(), paid_reply()]
    assert search.embed(["a"], search.GEMINI) == [[2.0] * 768]
    assert search.paying(search.GEMINI) and not search.paying(ROUTED)
    # Sesudah itu Gemini tidak ditanya lagi, dan modelnya tetap sama.
    assert search.embed(["b"], search.GEMINI, attempts=2) == [[2.0] * 768]
    assert len(gemini.calls) == 1 and clock.slept == []
    for _, request in openrouter.requests:
        assert request["model"] == "google/gemini-embedding-2" and request["dimensions"] == 768
        assert request["provider"] == {"only": ["google-vertex"], "allow_fallbacks": False, "zdr": True}

    clock.time += 19081
    assert search.embed(["c"], search.GEMINI) == [[1.0] * 768]
    assert not search.paying(search.GEMINI) and len(openrouter.requests) == 2


def test_short_limit_is_waited_out_by_uploads_but_not_by_questions(gemini, openrouter, clock):
    gemini.replies.append(quota_error("37s"))
    assert search.embed(["a"], search.GEMINI) == [[1.0] * 768]
    assert clock.slept == [37] and openrouter.requests == []

    gemini.replies.append(quota_error("37s"))
    openrouter.replies.append(paid_reply())
    assert search.embed(["a"], search.GEMINI, attempts=2) == [[2.0] * 768]
    assert clock.slept == [37]


@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        (error(402), "saldo OpenRouter habis"),
        (None, "key OpenRouter belum diisi"),
    ],
)
def test_both_paths_closed_says_why_and_until_when(gemini, openrouter, clock, monkeypatch, reply, reason):
    gemini.replies.append(quota_error("19081s"))
    if reply:
        openrouter.replies.append(reply)
    else:
        monkeypatch.delenv("OPENROUTER_API_KEY")
    with pytest.raises(search.QuotaExceeded) as closed:
        search.embed(["a"], search.GEMINI)
    assert closed.value.waiting == f"Kuota Gemini habis sampai pukul 15.00 WIB, dan {reason}"
    assert reason in closed.value.message and closed.value.seconds == 19081
