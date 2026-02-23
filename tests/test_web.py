import json

import pytest
from starlette.testclient import TestClient

from rag import chat, ingest, library, search, web

ORIGIN = "https://rag.test:8443"
PASSWORD = "sandi-khusus-tes"


@pytest.fixture
def client(documents, monkeypatch):
    monkeypatch.setenv("WEB_ORIGIN", ORIGIN)
    monkeypatch.setenv("WEB_PASSWORD_HASH", web.hash_password(PASSWORD))
    return TestClient(web.create_app(), base_url=ORIGIN, headers={"origin": ORIGIN})


@pytest.fixture
def user(client):
    assert client.post("/api/login", json={"password": PASSWORD}).status_code == 200
    return client


def everything(documents):
    return sorted(str(path.relative_to(documents)) for path in documents.rglob("*"))


def send(client, name="a.md", content=b"# A\n\nIsi a.", topic="pajak", **options):
    return client.post(f"/api/topics/{topic}/documents", files={"file": (name, content)}, **options)


@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", "/api/topics"), ("POST", "/api/topics"), ("POST", "/api/topics/pajak/documents"),
     ("POST", "/api/chat"), ("GET", "/api/tidakada")],
)
def test_everything_needs_a_session(client, documents, method, path):
    (documents / "pajak").mkdir()
    before = everything(documents)
    for cookie in ({}, {"cookie": f"{web.COOKIE}=palsu"}, {"cookie": f"{web.COOKIE}="}):
        assert client.request(method, path, json={"name": "x"}, headers=cookie).status_code == 401
    assert send(client).status_code == 401
    assert everything(documents) == before


def test_session_cookie_is_protected_and_expires(client, monkeypatch):
    cookie = client.post("/api/login", json={"password": PASSWORD}).headers["set-cookie"].lower()
    assert all(flag in cookie for flag in ("httponly", "secure", "samesite=strict"))
    assert client.get("/api/topics").status_code == 200
    now = web.time.time()
    monkeypatch.setattr(web.time, "time", lambda: now + web.SESSION_SECONDS + 1)
    assert client.get("/api/topics").status_code == 401


def test_login_attempts_are_limited(client):
    codes = [client.post("/api/login", json={"password": "salah"}).status_code for _ in range(6)]
    assert codes == [401] * 5 + [429]
    assert client.post("/api/login", json={"password": PASSWORD}).status_code == 429


@pytest.mark.parametrize("origin", ["https://jahat.test", "null", "http://rag.test:8443", ""])
def test_foreign_origin_is_refused(user, documents, origin):
    assert user.post("/api/topics", json={"name": "baru", "model": "gemini"}, headers={"origin": origin}).status_code == 403
    assert everything(documents) == []


def test_foreign_host_is_refused(user):
    assert user.get("/api/topics", headers={"host": "jahat.test"}).status_code == 400


def test_topic_keeps_the_chosen_model(user, monkeypatch, documents):
    monkeypatch.setenv("OPENROUTER_API_KEY", "tes")
    assert user.post("/api/topics", json={"name": "a", "model": "qwen"}).status_code == 201
    (documents / "lama").mkdir()  # topik dari sebelum model bisa dipilih
    assert {t["name"]: t["model"] for t in user.get("/api/topics").json()["topics"]} == {"a": "qwen", "lama": "gemini"}
    assert search.topic_model("a") == search.MODELS["qwen"]


@pytest.mark.parametrize("model", [None, "", "text-embedding-3-large", ["qwen"]])
def test_unknown_model_is_refused(user, documents, model):
    assert user.post("/api/topics", json={"name": "a", "model": model}).status_code == 400
    assert everything(documents) == [] and search.list_topics() == []


def test_openrouter_model_needs_its_key(user, documents, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    response = user.post("/api/topics", json={"name": "a", "model": "openai"})
    assert response.status_code == 400 and "OPENROUTER_API_KEY" in response.json()["error"]
    assert everything(documents) == []


def test_topic_then_upload_then_status(user, documents):
    assert user.post("/api/topics", json={"name": "pajak", "model": "gemini"}).status_code == 201
    assert user.post("/api/topics", json={"name": "pajak", "model": "gemini"}).status_code == 409
    assert send(user).status_code == 202
    [topic] = user.get("/api/topics").json()["topics"]
    assert topic["name"] == "pajak" and topic["documents"][0]["state"] == "queued"
    assert everything(documents) == ["pajak", "pajak/a.md"]


@pytest.mark.parametrize("name", ["../lain", "A B", "", None, 5, "x" * 41])
def test_bad_topic_names_are_refused(user, documents, name):
    assert user.post("/api/topics", json={"name": name, "model": "gemini"}).status_code == 400
    assert everything(documents) == []


@pytest.mark.parametrize(
    ("name", "content"),
    [("../../x.pdf", b"%PDF-1"), ("..\\x.pdf", b"%PDF-1"), (".env.md", b"x"), ("x.exe", b"MZ"), ("x", b"x"),
     ("x.pdf", b"MZ bukan pdf"), ("x.docx", b"bukan zip"), ("n" * 200 + ".md", b"x")],
)
def test_bad_files_are_refused_and_never_written(user, documents, name, content):
    (documents / "pajak").mkdir()
    assert send(user, name, content).status_code == 400
    assert everything(documents) == ["pajak"] and library.claim() is None


@pytest.mark.parametrize("topic", ["tidakada", "..", "%2e%2e%2flain", ".."])
def test_upload_to_an_unknown_topic_is_refused(user, documents, topic):
    assert send(user, topic=topic).status_code in (404, 405)
    assert everything(documents) == []


def test_large_or_unsized_uploads_are_refused(user, documents, monkeypatch):
    (documents / "pajak").mkdir()
    monkeypatch.setattr(web, "MAX_UPLOAD", 1000)
    assert send(user, content=b"x" * 2000).status_code == 413
    unsized = user.post("/api/topics/pajak/documents", content=iter([b"x" * 2000]))
    assert unsized.status_code == 411
    assert everything(documents) == ["pajak"]


def test_existing_file_is_kept_unless_it_failed(user, documents):
    (documents / "pajak").mkdir()
    send(user)
    assert send(user, content=b"# Lain").status_code == 409
    assert (documents / "pajak/a.md").read_bytes() == b"# A\n\nIsi a."
    library.update(library.claim()["id"], state="failed")
    assert send(user, content=b"# Lain").status_code == 202


def events(response):
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


@pytest.fixture
def ready(user, write):
    write("pajak/a.md", "# A\n\nTarif 7%.")
    ingest.ingest("pajak")
    return user


def test_chat_streams_events(ready, monkeypatch):
    monkeypatch.setattr(chat, "answer", lambda *args: iter([{"type": "text", "text": f"{args}"}]))
    history = [{"question": str(n), "answer": "j"} for n in range(5)]
    response = ready.post("/api/chat", json={"topic": "pajak", "question": " apa? ", "history": history})
    [text, done] = events(response)
    assert text["text"] == "('pajak', 'apa?', [('2', 'j'), ('3', 'j'), ('4', 'j')], False)" and done == {"type": "done"}


@pytest.mark.parametrize(
    ("error", "words"),
    [
        (search.QuotaExceeded, "Kuota Gemini"),
        (search.CreditExhausted, "Saldo OpenRouter habis"),
        (search.RateLimited, "membatasi"),
        (search.OpenRouterDown, "tidak bisa dihubungi"),
    ],
)
def test_each_failing_service_is_explained(ready, monkeypatch, error, words):
    def failing(*args):
        raise error("rahasia internal")
        yield

    monkeypatch.setattr(chat, "answer", failing)
    [event] = events(ready.post("/api/chat", json={"topic": "pajak", "question": "apa?"}))
    assert event["type"] == "error" and words in event["message"] and "internal" not in event["message"]


def test_only_exhausted_chat_quota_offers_to_continue(ready, monkeypatch):
    """Kuota embedding tidak bisa dilanjutkan, jadi tombolnya tidak boleh muncul."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "palsu")
    offers = []
    for error in (chat.ChatQuota("penuh", 14745), search.QuotaExceeded("penuh", 14745)):
        monkeypatch.setattr(chat, "answer", lambda *_, error=error: (_ for _ in ()).throw(error))
        [event] = events(ready.post("/api/chat", json={"topic": "pajak", "question": "apa?"}))
        offers.append(event.get("offer"))
    assert offers == [{"model": chat.PAID.label, "seconds": 14745}, None]


@pytest.mark.parametrize("sent", [True, "true", 1, None])
def test_only_true_counts_as_consent(ready, monkeypatch, sent):
    monkeypatch.setattr(chat, "answer", lambda *args: iter([{"type": "text", "text": str(args[3])}]))
    [text, _] = events(ready.post("/api/chat", json={"topic": "pajak", "question": "apa?", "paid": sent}))
    assert text["text"] == str(sent is True)


@pytest.mark.parametrize(
    ("data", "status"),
    [({"topic": "../lain", "question": "a"}, 404), ({"question": "a"}, 404), ({"topic": "pajak", "question": " "}, 400),
     ({"topic": "pajak", "question": "a" * 2001}, 400), ({"topic": "pajak", "question": "a", "history": [1]}, 400), ([], 400)],
)
def test_bad_questions_are_refused(ready, data, status):
    assert ready.post("/api/chat", json=data).status_code == status
