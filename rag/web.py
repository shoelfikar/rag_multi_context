"""Backend web: login, topik, upload, status, dan chat.

Pakai:
  uv run python -m rag.web password        # buat hash password untuk .env
  uv run --env-file .env python -m rag.web
"""

import getpass
import hashlib
import hmac
import json
import os
import secrets
import sys
import time
import unicodedata
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn
from sse_starlette import EventSourceResponse
from starlette.applications import Starlette
from starlette.concurrency import iterate_in_threadpool, run_in_threadpool
from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware import Middleware
from starlette.requests import Request, cookie_parser
from starlette.responses import JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from rag import chat, library, search

COOKIE = "__Host-session"
SESSION_SECONDS = 7 * 24 * 3600
LOGIN_FAILURES, LOGIN_WINDOW = 5, 15 * 60
MAX_UPLOAD = 100 * 1024 * 1024
MAX_JSON = 100 * 1024
SIGNATURES = {".pdf": b"%PDF-", ".docx": b"PK\3\4", ".xlsx": b"PK\3\4", ".pptx": b"PK\3\4"}
STATIC = Path(__file__).parent.parent / "web" / "dist"
HEADERS = {
    "content-security-policy": (
        "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    ),
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
}


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    return f"{salt.hex()}:{hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1).hex()}"


def failure(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status)


class Guard:
    """Batas untuk semua permintaan: Host, Origin, ukuran, dan sesi."""

    def __init__(self, app, origin: str, sessions: dict[str, float]):
        self.app, self.origin, self.sessions = app, origin, sessions

    def refuse(self, scope) -> Response | None:
        headers, path = Headers(scope=scope), scope["path"]
        if headers.get("host") != urlsplit(self.origin).netloc:
            return failure(400, "Alamat tidak dikenal")
        if scope["method"] not in ("GET", "HEAD"):
            if headers.get("origin") != self.origin:
                return failure(403, "Permintaan dari situs lain ditolak")
            length = headers.get("content-length", "")
            if not length.isdigit():
                return failure(411, "Ukuran permintaan tidak diketahui")
            if int(length) > (MAX_UPLOAD if path.endswith("/documents") else MAX_JSON):
                return failure(413, f"File terlalu besar. Maksimal {MAX_UPLOAD // 1024**2} MB")
        if path.startswith("/api/") and path != "/api/login":
            token = cookie_parser(headers.get("cookie", "")).get(COOKIE, "")
            if self.sessions.get(token, 0) < time.time():
                return failure(401, "Silakan masuk dulu")
        return None

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message).update(HEADERS)
            await send(message)

        await (self.refuse(scope) or self.app)(scope, receive, send_with_headers)


async def login(request: Request) -> Response:
    state, client = request.app.state, request.client.host
    recent = [t for t in state.failures[client] if t > time.time() - LOGIN_WINDOW]
    if len(recent) >= LOGIN_FAILURES:
        return failure(429, "Terlalu banyak percobaan. Coba lagi 15 menit lagi")
    # Dicatat sebelum hash dihitung, supaya percobaan serentak tetap terhitung.
    state.failures[client] = [*recent, time.time()]
    password = str((await body(request)).get("password", ""))
    salt = bytes.fromhex(state.password_hash.split(":")[0])
    attempt = await run_in_threadpool(hash_password, password, salt)
    if not hmac.compare_digest(attempt, state.password_hash):
        return failure(401, "Password salah")
    state.failures.pop(client, None)
    token = secrets.token_urlsafe(32)
    now = time.time()
    for old in [t for t, expires in state.sessions.items() if expires < now]:
        del state.sessions[old]
    state.sessions[token] = now + SESSION_SECONDS
    response = JSONResponse({})
    response.set_cookie(
        COOKIE, token, max_age=SESSION_SECONDS, secure=True, httponly=True, samesite="strict"
    )
    return response


async def body(request: Request) -> dict:
    try:
        data = await request.json()
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise ValueError("Isi permintaan tidak bisa dibaca")
    return data


def list_topics(request: Request) -> Response:
    topics = []
    for name in library.topics():
        if library.TOPIC_NAME.fullmatch(name):
            used = search.topic_model(name)
            same = (key for key, m in search.MODELS.items() if (m.name, m.service) == (used.name, used.service))
            topics.append(
                {"name": name, "model": next(same, used.name), "documents": library.documents(name)}
            )
    return JSONResponse({"topics": topics})


async def create_topic(request: Request) -> Response:
    data = await body(request)
    name, model = data.get("name"), data.get("model")
    if not isinstance(model, str) or model not in search.MODELS:
        raise ValueError(f"Pilih model embedding: {', '.join(search.MODELS)}")
    if search.MODELS[model].provider and not os.environ.get("OPENROUTER_API_KEY"):
        raise ValueError("Model ini belum bisa dipakai: OPENROUTER_API_KEY belum diisi di server")
    library.create_topic(name if isinstance(name, str) else "", search.MODELS[model])
    return JSONResponse({"name": name}, 201)


def check_filename(name: str) -> str:
    name = unicodedata.normalize("NFC", name)
    hidden = name.startswith((".", "~$"))
    if not name or hidden or len(name.encode()) > 200 or any(c in "/\\" or ord(c) < 32 for c in name):
        raise ValueError("Nama file tidak bisa dipakai")
    if Path(name).suffix.lower() not in library.SUFFIXES:
        raise ValueError(f"Jenis file tidak didukung. Pakai {', '.join(sorted(library.SUFFIXES))}")
    return name


async def upload(request: Request) -> Response:
    topic = request.path_params["topic"]
    folder = library.topic_folder(topic)
    async with request.form(max_files=1, max_fields=0) as form:
        file = form.get("file")
        if file is None or isinstance(file, str):
            raise ValueError("Tidak ada file yang dikirim")
        name = check_filename(file.filename or "")
        signature = SIGNATURES.get(Path(name).suffix.lower(), b"")
        if await file.read(len(signature)) != signature:
            raise ValueError("Isi file tidak sesuai dengan jenisnya")
        await file.seek(0)
        known = {doc["file"]: doc["state"] for doc in library.documents(topic)}
        if known.get(name, "failed") != "failed":
            raise FileExistsError(f"{name} sudah ada di topik ini")
        partial = folder / f".upload-{secrets.token_hex(8)}"
        try:
            with partial.open("wb") as target:
                while block := await file.read(1024 * 1024):
                    await run_in_threadpool(target.write, block)
            partial.replace(folder / name)
        finally:
            partial.unlink(missing_ok=True)
    library.enqueue(topic, name)
    return JSONResponse({"file": name}, 202)


async def ask(request: Request) -> Response:
    data = await body(request)
    topic, question, history = data.get("topic"), data.get("question"), data.get("history", [])
    if not isinstance(question, str) or not 0 < len(question.strip()) <= 2000:
        raise ValueError("Pertanyaan harus berisi 1 sampai 2.000 karakter")
    if not search.indexed_files(topic):
        raise search.UnknownTopic("Topik ini belum punya dokumen yang selesai diproses")
    try:
        turns = [(str(turn["question"])[:2000], str(turn["answer"])[:8000]) for turn in history[-3:]]
    except (TypeError, KeyError):
        raise ValueError("Riwayat percakapan tidak bisa dibaca") from None

    def events():
        try:
            for event in chat.answer(topic, question.strip(), turns, data.get("paid") is True):
                yield {"data": json.dumps(event, ensure_ascii=False)}
            yield {"data": json.dumps({"type": "done"})}
        except search.ServiceError as error:
            print(error, file=sys.stderr, flush=True)
            event = {"type": "error", "message": error.message}
            if isinstance(error, chat.ChatQuota) and os.environ.get("OPENROUTER_API_KEY"):
                event["offer"] = {"model": chat.PAID.label, "seconds": error.seconds}
            yield {"data": json.dumps(event)}

    return EventSourceResponse(iterate_in_threadpool(events()))


def handle(status: int):
    return lambda request, error: failure(status, str(error))


def create_app() -> Starlette:
    origin, password_hash = os.environ.get("WEB_ORIGIN"), os.environ.get("WEB_PASSWORD_HASH")
    if not origin or not password_hash:
        raise SystemExit("WEB_ORIGIN dan WEB_PASSWORD_HASH harus diisi di .env")
    sessions: dict[str, float] = {}
    routes = [
        Route("/api/login", login, methods=["POST"]),
        Route("/api/topics", list_topics),
        Route("/api/topics", create_topic, methods=["POST"]),
        Route("/api/topics/{topic}/documents", upload, methods=["POST"]),
        Route("/api/chat", ask, methods=["POST"]),
    ]
    if STATIC.is_dir():
        routes.append(Mount("/", StaticFiles(directory=STATIC, html=True)))
    app = Starlette(
        routes=routes,
        middleware=[Middleware(Guard, origin=origin, sessions=sessions)],
        exception_handlers={
            search.UnknownTopic: handle(404),
            ValueError: handle(400),
            FileExistsError: handle(409),
        },
    )
    app.state.sessions, app.state.password_hash = sessions, password_hash
    app.state.failures = defaultdict(list)
    return app


def main() -> None:
    if sys.argv[1:] == ["password"]:
        password = getpass.getpass("Password baru: ")
        if len(password) < 12 or password != getpass.getpass("Ulangi: "):
            raise SystemExit("Password minimal 12 karakter dan keduanya harus sama")
        print(f"WEB_PASSWORD_HASH={hash_password(password)}")
        return
    uvicorn.run(
        create_app(),
        host=os.environ.get("WEB_HOST", "127.0.0.1"),
        port=int(os.environ.get("WEB_PORT", "8443")),
        ssl_certfile=os.environ.get("WEB_CERT") or None,
        ssl_keyfile=os.environ.get("WEB_KEY") or None,
        proxy_headers=False,
        server_header=False,
    )


if __name__ == "__main__":
    main()
