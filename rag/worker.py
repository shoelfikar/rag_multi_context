"""Proses antrean upload, satu file per satu waktu.

Pakai: uv run --env-file .env python -m rag.worker
"""

import time

from rag import ingest, library, search

QUOTA_WAIT = 15 * 60


def run_next() -> bool:
    """Proses satu file. False kalau antrean kosong."""
    job = library.claim()
    if job is None:
        return False
    number = job["id"]

    def progress(stage: str, done: int, total: int) -> None:
        library.update(number, detail=stage, done=done, total=total)

    try:
        count = ingest.ingest_file(job["topic"], job["file"], progress)
    except search.QuotaExceeded:
        library.update(number, state="queued", detail="Kuota Gemini habis, menunggu dicoba lagi", attempts=0)
        raise
    except Exception as error:  # satu file rusak tidak boleh menghentikan file berikutnya
        library.update(number, state="failed", detail=ingest.reason(error))
    else:
        library.update(number, state="done", detail=f"{count} potongan")
    return True


def main() -> None:
    library.recover()
    while True:
        try:
            busy = run_next()
        except search.QuotaExceeded as error:
            print(error, flush=True)
            time.sleep(QUOTA_WAIT)
            continue
        if not busy:
            time.sleep(2)


if __name__ == "__main__":
    main()
