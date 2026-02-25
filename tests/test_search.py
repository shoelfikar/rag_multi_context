import json
from dataclasses import replace

import pytest

from rag import ingest, library, search

real_embed = search.embed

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
    monkeypatch.setattr(search, "embed", lambda *_: pytest.fail("tidak boleh memanggil OpenRouter"))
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
    first, other = (search.Model(name, 1024, "tanya: {text}", "isi: {title} {text}") for name in ("satu", "dua"))
    library.create_topic("lama", first)
    library.create_topic("baru", other)
    for topic in ("lama", "baru"):
        for name, secret in SECRETS.items():
            write(f"{topic}/{name}.md", f"# {name}\n\n{secret}")
        ingest.ingest(topic)
        for name, secret in SECRETS.items():
            hit = search.search(topic, secret)[0]
            assert hit["file"] == f"{name}.md" and hit["distance"] < 0.5
    assert search.model_of(search.connect().open_table("baru")) == other


def test_topic_indexed_with_a_retired_model_says_so(topics, monkeypatch, openrouter):
    monkeypatch.setattr(search, "embed", real_embed)
    table = search.connect().open_table("resep")
    search.connect().create_table("sebelumnya", table.to_arrow().replace_schema_metadata(None))
    with pytest.raises(search.RetiredModel) as retired:
        search.search("sebelumnya", SECRETS["resep"])
    assert "Buat topik baru" in retired.value.message and openrouter.requests == []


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


ROUTED = search.Model("pabrik/model", 2, "{text}", "{title} {text}", "penyedia/bf16")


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


def test_only_the_two_chosen_models_are_offered():
    assert {model.name for model in search.MODELS.values()} == {
        "qwen/qwen3-embedding-8b",
        "openai/text-embedding-3-small",
    }
