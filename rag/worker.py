"""Proses antrean upload, satu file per satu waktu.

Pakai: uv run --env-file .env python -m rag.worker
"""

import time

from rag import ingest, library, search


def run_next() -> float:
    """Proses satu file. Hasilnya detik sampai antrean diperiksa lagi."""
    job = library.claim()
    if job is None:
        return 2
    number = job["id"]

    def progress(stage: str, done: int, total: int) -> None:
        library.update(number, detail=stage, done=done, total=total)

    try:
        count = ingest.ingest_file(job["topic"], job["file"], progress)
    except search.MustWait as error:
        print(error, flush=True)
        library.update(number, state="queued", detail=error.waiting, attempts=0)
        return error.seconds  # semua topik memakai OpenRouter, jadi file lain juga akan tertahan
    except Exception as error:  # satu file rusak tidak boleh menghentikan file berikutnya
        library.update(number, state="failed", detail=ingest.reason(error))
    else:
        library.update(number, state="done", detail=f"{count} potongan")
    return 0


def main() -> None:
    library.recover()
    while True:
        time.sleep(run_next())


if __name__ == "__main__":
    main()
