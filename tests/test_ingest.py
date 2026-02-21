import shutil

import docx
import openpyxl
import pptx
import pytest
from PIL import Image, ImageDraw, ImageFont

from rag import ingest, search


def rows(topic):
    return search.connect().open_table(topic).search().limit(None).to_list()


def test_locations_per_format(documents):
    folder = documents / "campur"
    folder.mkdir()
    document = docx.Document()
    document.add_heading("Bab Satu", 1)
    document.add_paragraph("Isi bab satu.")
    document.save(folder / "a.docx")
    workbook = openpyxl.Workbook()
    workbook.active.title = "Tarif"
    workbook.active.append(["Jenis", "Tarif"])
    workbook.active.append(["PKB", "6%"])
    workbook.save(folder / "b.xlsx")
    deck = pptx.Presentation()
    for number in (1, 2):
        slide = deck.slides.add_slide(deck.slide_layouts[1])
        slide.shapes.title.text = f"Judul {number}"
        slide.placeholders[1].text = f"Isi slide {number}"
    deck.save(folder / "c.pptx")
    (folder / "d.md").write_text("# Satu\n\n## Dua\n\nTeks dua.\n")
    (folder / "e.html").write_text("<h1>Depan</h1><p>Teks html.</p>")

    report = ingest.ingest("campur")

    assert report["failed"] == {} and len(report["indexed"]) == 5
    assert {(row["file"], row["location"]) for row in rows("campur")} == {
        ("a.docx", "bagian Bab Satu"),
        ("b.xlsx", "sheet Tarif"),
        ("c.pptx", "slide 1"),
        ("c.pptx", "slide 2"),
        ("d.md", "bagian Satu > Dua"),
        ("e.html", "bagian Depan"),
    }


@pytest.mark.skipif(not shutil.which("tesseract"), reason="butuh Tesseract")
def test_scanned_pdf_is_ocred_with_page_numbers(documents):
    (documents / "scan").mkdir()
    font = ImageFont.load_default(size=48)
    pages = []
    for text in ("Tarif pajak kendaraan 6%", "Jangka waktu sepuluh tahun"):
        page = Image.new("RGB", (1240, 1754), "white")
        ImageDraw.Draw(page).text((150, 300), text, fill="black", font=font)
        pages.append(page)
    pages[0].save(documents / "scan/s.pdf", save_all=True, append_images=pages[1:], resolution=150)

    ingest.ingest("scan")

    found = {page: row["text"] for row in rows("scan") for page in row["pages"]}
    assert "6%" in found[1] and "sepuluh tahun" in found[2]


def test_only_the_named_topic_is_filled(write):
    write("satu/a.md", "# A\n\nIsi a.")
    write("dua/b.md", "# B\n\nIsi b.")
    ingest.ingest("satu")
    assert search.list_topics() == ["satu"]


def test_rerun_unchanged(write):
    write("t/a.md", "# A\n\nIsi a.")
    ingest.ingest("t")
    before = rows("t")
    report = ingest.ingest("t")
    assert report["unchanged"] == ["a.md"] and report["indexed"] == {}
    assert rows("t") == before


def test_rerun_changed_replaces_every_old_chunk(write):
    write("t/a.md", "# Satu\n\nLama satu.\n\n# Dua\n\nLama dua.\n")
    write("t/b'c.md", "# B\n\nTetap ada.")
    ingest.ingest("t")
    write("t/a.md", "# Satu\n\nBaru.\n")
    report = ingest.ingest("t")
    assert report["indexed"] == {"a.md": 1} and report["unchanged"] == ["b'c.md"]
    assert sorted(row["text"] for row in rows("t")) == ["B\nTetap ada.", "Satu\nBaru."]


def test_rerun_deleted(write):
    write("t/a.md", "# A\n\nIsi a.")
    gone = write("t/b'c.md", "# B\n\nIsi b.")
    ingest.ingest("t")
    gone.unlink()
    assert ingest.ingest("t")["removed"] == ["b'c.md"]
    assert {row["file"] for row in rows("t")} == {"a.md"}


def test_empty_folder_is_refused_and_index_kept(write):
    only = write("t/a.md", "# A\n\nIsi a.")
    ingest.ingest("t")
    only.unlink()
    with pytest.raises(ValueError, match="Indeks tidak diubah"):
        ingest.ingest("t")
    assert len(rows("t")) == 1


@pytest.mark.parametrize("topic", ["tidakada", "", ".", "../lain"])
def test_missing_folder_is_refused(write, topic):
    write("t/a.md", "# A\n\nIsi a.")
    with pytest.raises(search.UnknownTopic, match="t"):
        ingest.ingest(topic)
    assert search.list_topics() == []


def test_broken_file_is_reported_and_others_continue(write):
    write("t/a-rusak.pdf", "bukan pdf")
    write("t/b.md", "# B\n\nIsi b.")
    report = ingest.ingest("t")
    assert list(report["failed"]) == ["a-rusak.pdf"] and report["failed"]["a-rusak.pdf"]
    assert report["indexed"] == {"b.md": 1}


def test_resumes_after_quota_runs_out(write, monkeypatch):
    write("t/a.md", "\n\n".join(f"# Bab {i}\n\nIsi {i}." for i in range(5)))
    monkeypatch.setattr(ingest, "BATCH", 2)
    real, sent = search.embed, []

    def limited(texts, model):
        if len(sent) >= 4:
            raise search.GeminiError("Kuota Gemini habis (429)")
        sent.extend(texts)
        return real(texts, model)

    monkeypatch.setattr(search, "embed", limited)
    with pytest.raises(search.GeminiError):
        ingest.ingest("t")
    assert rows("t") == []

    later = []
    monkeypatch.setattr(search, "embed", lambda texts, model: later.extend(texts) or real(texts, model))
    assert ingest.ingest("t")["indexed"] == {"a.md": 5}
    assert len(later) == 1 and len(rows("t")) == 5


def test_changed_reader_does_not_spend_quota_on_the_same_text(write, monkeypatch):
    write("t/a.md", "# A\n\nIsi a.")
    ingest.ingest("t")
    monkeypatch.setattr(ingest, "READER", "baru")
    monkeypatch.setattr(search, "embed", lambda *_: pytest.fail("embedding lama tidak dipakai"))
    assert ingest.ingest("t")["indexed"] == {"a.md": 1}
