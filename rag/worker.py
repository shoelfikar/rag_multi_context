"""Proses antrean upload, satu file per satu waktu.

Pakai: uv run --env-file .env python -m rag.worker
"""

import time

from rag import ingest, library, search


def run_next(paused: dict[str, float]) -> bool:
    """Proses satu file. False kalau tidak ada yang bisa diproses sekarang.

    `paused` mencatat sampai kapan sebuah layanan ditunggu, supaya topik dengan layanan lain tetap jalan.
    """
    waiting = {service for service, until in paused.items() if until > time.time()}
    skip = [t for t in search.list_topics() if search.topic_model(t).service in waiting] if waiting else []
    job = library.claim(skip)
    if job is None:
        return False
    number = job["id"]

    paid = False

    def progress(stage: str, done: int, total: int) -> None:
        nonlocal paid
        paid = paid or stage == ingest.PAID
        library.update(number, detail=stage, done=done, total=total)

    try:
        count = ingest.ingest_file(job["topic"], job["file"], progress)
    except search.MustWait as error:
        print(error, flush=True)
        paused[error.service] = time.time() + min(error.seconds, search.MustWait.seconds)
        library.update(number, state="queued", detail=error.waiting, attempts=0)
    except Exception as error:  # satu file rusak tidak boleh menghentikan file berikutnya
        library.update(number, state="failed", detail=ingest.reason(error))
    else:
        note = ", dilanjutkan lewat OpenRouter (berbayar)" if paid else ""
        library.update(number, state="done", detail=f"{count} potongan{note}")
    return True


def main() -> None:
    library.recover()
    paused: dict[str, float] = {}
    while True:
        if not run_next(paused):
            time.sleep(2)


if __name__ == "__main__":
    main()
