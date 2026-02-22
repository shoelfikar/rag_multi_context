import hashlib
import math
import re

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


@pytest.fixture(autouse=True)
def quota_open(monkeypatch):
    monkeypatch.setattr(search, "free_again", 0.0, raising=False)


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
