"""Server untuk Playwright: web, worker, dan Docling asli, dengan model AI palsu.

Pakai: python web/e2e/server.py <folder kosong> (dijalankan oleh playwright.config.ts)
"""

import json
import os
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from conftest import fake_embed  # noqa: E402
from rag import chat, search, web, worker  # noqa: E402

folder = Path(sys.argv[1])
cert, key = folder / "cert.pem", folder / "key.pem"
subprocess.run(
    ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1", "-subj", "/CN=localhost",
     "-keyout", key, "-out", cert],
    check=True, capture_output=True,
)  # fmt: skip


def fake_generate(system, messages, schema=None, bill=None):
    if schema:
        question = messages[-1][1].split("<pertanyaan>\n")[1].split("\n</pertanyaan>")[0]
        if "kuota" in question:
            if bill is None:
                raise chat.ChatQuota("habis", 3600)
            bill.append(0.001)
        related = "Python" not in question
        reply = {"subject": question, "relevant": question if related else "", "other": not related, "greeting": False}
        yield json.dumps(reply)
    elif system == chat.GROUNDED:
        found = "permata zamrud" in messages[-1][1].split("Pertanyaan:")[0]
        yield from ["Kuncinya disimpan ", "di **laci hijau** [", "1]."] if found else [chat.NOT_FOUND]
    elif system == chat.GENERAL:
        yield "Kunci biasanya disimpan di dekat pintu.<img src=x onerror=document.title='xss'>"


search.embed, chat.generate, chat.MAX_DISTANCE = (
    fake_embed,
    fake_generate,
    dict.fromkeys(chat.MAX_DISTANCE, 2),
)
os.environ |= {
    "OPENROUTER_API_KEY": "palsu",
    "DATA_DIR": str(folder / "data"),
    "DOCUMENTS_DIR": str(folder / "documents"),
    "WEB_PASSWORD_HASH": web.hash_password(os.environ["E2E_PASSWORD"]),
    "WEB_ORIGIN": os.environ["E2E_URL"],
    "WEB_PORT": os.environ["E2E_URL"].rsplit(":", 1)[1],
    "WEB_CERT": str(cert),
    "WEB_KEY": str(key),
}
sys.argv = sys.argv[:1]
threading.Thread(target=worker.main, daemon=True).start()
web.main()
