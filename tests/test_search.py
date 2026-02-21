import socket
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
    calls = fake_client(monkeypatch, lambda contents: [[1.0]] * len(contents))
    assert len(search.embed(["a", "b", "c"], search.GEMINI)) == 3
    assert [content.parts[0].text for content in calls[0]["contents"]] == ["a", "b", "c"]


def test_embed_refuses_a_merged_embedding(monkeypatch):
    fake_client(monkeypatch, lambda contents: [[1.0]])
    with pytest.raises(search.GeminiError, match="1 embedding untuk 2 teks"):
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
