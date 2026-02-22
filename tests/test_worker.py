import pytest

from rag import ingest, library, search, worker


def state(topic="t"):
    return {doc["file"]: (doc["state"], doc["detail"]) for doc in library.documents(topic)}


def rows(topic="t"):
    return search.connect().open_table(topic).search().limit(None).to_list()


def upload(write, name, content):
    write(f"t/{name}", content)
    library.enqueue("t", name)


def test_files_are_processed_in_order_and_a_broken_one_is_skipped(write):
    upload(write, "a.pdf", "bukan pdf")
    upload(write, "b.md", "# B\n\nIsi b.")
    assert state() == {"a.pdf": ("queued", ""), "b.md": ("queued", "")}
    assert worker.run_next({}) and state()["a.pdf"][0] == "failed" and state()["a.pdf"][1]
    assert worker.run_next({}) and state()["b.md"] == ("done", "1 potongan")
    assert not worker.run_next({})


def test_interrupted_file_is_redone_without_duplicates(write, monkeypatch):
    upload(write, "a.md", "# A\n\nIsi a.\n\n# B\n\nIsi b.")
    real = ingest.index_file

    def killed_after_saving(*args):
        real(*args)
        raise KeyboardInterrupt

    monkeypatch.setattr(ingest, "index_file", killed_after_saving)
    with pytest.raises(KeyboardInterrupt):
        worker.run_next({})
    assert state()["a.md"][0] == "running"

    monkeypatch.setattr(ingest, "index_file", real)
    library.recover()
    assert worker.run_next({}) and state()["a.md"][0] == "done"
    assert len(rows()) == 2


def test_file_that_keeps_killing_the_worker_is_given_up(write):
    upload(write, "a.md", "# A\n\nIsi a.")
    for _ in range(library.MAX_ATTEMPTS):
        assert library.claim()
        library.recover()
    assert state()["a.md"][0] == "failed" and library.claim() is None


def test_quota_keeps_the_file_queued(write, monkeypatch):
    upload(write, "a.md", "# A\n\nIsi a.")
    working = search.embed

    def exhausted(texts, model):
        raise search.QuotaExceeded("habis")

    monkeypatch.setattr(search, "embed", exhausted)
    paused = {}
    assert worker.run_next(paused) and not worker.run_next(paused)
    assert state()["a.md"] == ("queued", "Kuota Gemini habis, menunggu dicoba lagi")
    monkeypatch.setattr(search, "embed", working)
    assert worker.run_next({}) and state()["a.md"][0] == "done"


def test_paid_part_of_an_upload_is_shown_and_nothing_is_sent_twice(write, monkeypatch):
    upload(write, "a.md", "\n\n".join(f"# Bab {i}\n\nIsi {i}." for i in range(5)))
    monkeypatch.setattr(ingest, "BATCH", 2)
    real, sent, shown = search.embed, [], []

    def quota_ends_after_one_batch(texts, model):
        if sent:
            monkeypatch.setattr(search, "free_again", float("inf"))
        sent.extend(texts)
        return real(texts, model)

    save = library.update
    monkeypatch.setattr(search, "embed", quota_ends_after_one_batch)
    monkeypatch.setattr(
        library, "update", lambda job, **new: shown.append((new["detail"], new.get("done"))) or save(job, **new)
    )
    assert worker.run_next({})
    assert state()["a.md"] == ("done", "5 potongan, dilanjutkan lewat OpenRouter (berbayar)")
    assert ("Membuat embedding", 2) in shown and (ingest.PAID, 4) in shown and (ingest.PAID, 5) in shown
    assert len(sent) == len(set(sent)) == len(rows()) == 5


def test_waiting_for_one_service_does_not_stop_the_other(write, monkeypatch):
    other = search.Model("model-lain", 8, "{text}", "{title} {text}", "penyedia")
    library.create_topic("mahal", other)
    write("mahal/x.md", "# X\n\nIsi x.")
    library.enqueue("mahal", "x.md")
    upload(write, "a.md", "# A\n\nIsi a.")
    working = search.embed

    def out_of_credit(texts, model):
        if model == other:
            raise search.CreditExhausted("rincian")
        return working(texts, model)

    monkeypatch.setattr(search, "embed", out_of_credit)
    paused = {}
    assert worker.run_next(paused) and worker.run_next(paused) and not worker.run_next(paused)
    assert state()["a.md"][0] == "done"
    [waiting] = library.documents("mahal")
    assert (waiting["state"], waiting["detail"]) == ("queued", "Saldo OpenRouter habis, menunggu diisi")


def test_uploading_one_file_leaves_the_others_alone(write):
    write("t/lama.md", "# Lama\n\nTetap ada.")
    ingest.ingest("t")
    upload(write, "baru.md", "# Baru\n\nIsi baru.")
    worker.run_next({})
    assert {row["file"] for row in rows()} == {"lama.md", "baru.md"}
    assert state()["lama.md"][0] == "done"


def test_topic_names():
    for bad in ("", "Pajak", "../lain", "a/b", ".x", "a b", "x" * 41):
        with pytest.raises(ValueError):
            library.check_name(bad)
    library.check_name("pajak-2024_a")
