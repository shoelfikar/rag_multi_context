import hashlib
import json
import math
import re
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import pytest

from rag import search


def fake_embed(texts, model, attempts=1):
    """Vektor dari kata-katanya: teks yang berbagi kata berada berdekatan, kalau modelnya sama."""
    vectors = []
    for text in texts:
        vector = [0.0] * model.dimensions
        for word in re.findall(r"\w+", text.lower()):
            vector[int(hashlib.md5(f"{model.name}{word}".encode()).hexdigest(), 16) % model.dimensions] += 1
        norm = math.sqrt(sum(x * x for x in vector)) or 1
        vectors.append([x / norm for x in vector])
    return vectors


@pytest.fixture
def documents(tmp_path, monkeypatch):
    """Folder dokumen dan indeks kosong, tanpa memanggil Gemini."""
    root = tmp_path / "documents"
    root.mkdir()
    monkeypatch.setenv("DOCUMENTS_DIR", str(root))
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(search, "embed", fake_embed)
    return root


@pytest.fixture
def write(documents):
    def _write(name, content):
        path = documents / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
        return path

    return _write


def quota_error(delay, metric="embed_content", quota="EmbedContentRequestsPerDayPerProjectPerModel", value="1000"):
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
                            "quotaMetric": f"generativelanguage.googleapis.com/{metric}_free_tier_requests",
                            "quotaId": f"{quota}-FreeTier",
                            "quotaValue": value,
                        }
                    ],
                },
                {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": delay},
            ],
        }
    }
    return search.errors.ClientError(429, detail)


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
