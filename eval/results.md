# Hasil evaluasi

## Model chat (23 Desember 2026)

25 soal latihan, dijalankan dengan `python -m eval.chat <model>`. Potongan 512 token, embedding
`gemini-embedding-2` 768 dimensi, ambang jarak 0,30. Indeks: semua dokumen `imigrasi`, dan 6 dari 10
dokumen `perpajakan`. Untuk soal Indonesia ke Inggris, UU 6/2011 versi Indonesia dikeluarkan.

| | gemini-3.1-flash-lite | gemini-3.5-flash-lite | gemini-3.8-flash |
|---|---:|---:|---:|
| Soal terjawab | 25 dari 25 | 25 dari 25 | 0 (error 503 di dua percobaan) |
| Halaman benar ada di 5 teratas | 19 dari 20 | 19 dari 20 | – |
| Dari itu, halaman benar dikutip | 19 dari 19 | 19 dari 19 | – |
| Soal tanpa jawaban diberi label | 5 dari 5 | 5 dari 5 | – |
| Kutipan di luar hasil pencarian | 0 | 0 | – |
| Soal Inggris dijawab dalam bahasa Inggris | 5 dari 5 | 3 dari 5 | – |
| Waktu jawab, median | 1,2 detik | 3,0 detik | – |

**Dipilih: `gemini-3.1-flash-lite`.** Ketelitiannya sama, tetapi lebih cepat dan bahasanya konsisten.
Google menjadwalkan penghentiannya pada 7 Mei 2027; penggantinya diatur lewat `CHAT_MODEL` di `.env`.

- Satu soal yang halamannya tidak ditemukan (`id-id-03`) memang jawabannya hanya ada di SDSN, yang
  belum diindeks. Kedua model memberinya label "bukan dari dokumen".
- Satu permintaan ke 3.1 menggantung 20 menit karena klien belum punya batas waktu. Sekarang 60 detik.
- Batas harian model chat tidak diumumkan dan tidak tersentuh oleh uji ini. Embedding: 1.000 per hari.
- Ini soal latihan, bukan ujian. Angka resminya dari Phase 4.

## Mesin OCR (23 Desember 2026)

Dua ukuran, dengan Docling yang sama untuk setiap mesin:

- **Angka:** undang-undang menulis tarif dan nominal dua kali, misalnya "0,5% (nol koma lima persen)".
  Angkanya dicocokkan dengan ejaannya di semua 102 halaman scan yang memuatnya (`eval.ocr angka`).
- **Kata:** dibandingkan dengan transkrip manual lima halaman (`eval.ocr`).

| | Teks bawaan PDF | Tesseract `ind+eng` | Tesseract `eng` | RapidOCR `latin` |
|---|---:|---:|---:|---:|
| Tarif benar | – | 207 dari 218 | **216 dari 216** | 216 dari 218 |
| Nominal rupiah benar | – | 95 dari 95 | 86 dari 90 | 94 dari 95 |
| Kata cocok dengan transkrip | 93,2% | 96,8% | 97,2% | 98,3% |
| Waktu per halaman di Mac | 0,7 detik | 2,7 detik | 2,5 detik | 2,5 detik |
| Waktu per halaman di Pi 4 (2 core) | – | 35,9 detik | 34,5 detik | 51,8 detik |
| Memori puncak di Pi 4 | – | 1.153 MB | 997 MB | 1.502 MB |

**Dipilih: Tesseract `eng`**, menggantikan `ind+eng`.

- Model `ind` tidak mengenal tanda "%", sehingga 0,5% terbaca "0,546" dan 12% terbaca "124". Kesalahan
  ini terlihat seperti angka yang wajar.
- Kesalahan `eng` mudah dikenali: tiga kali "Rp5..." terbaca "Rps...", dan sekali "Rp0,0O". Ejaannya
  tetap benar. Jumlah angkanya lebih sedikit (306, bukan 313) karena tujuh ejaan tidak terbaca utuh.
- RapidOCR setara (3 salah), tetapi 44% lebih lambat di Pi dan menambah dependensi. Satu salahnya
  mengubah 11% menjadi 1%.
- Teks bawaan PDF gugur: beberapa tarif di halaman yang ditranskrip salah atau hilang.

## Ukuran embedding dan cara memotong (belum selesai)

20 soal latihan yang punya jawaban, 9 dokumen (SDSN, UU 1/2022, UU 7/2021, dan UU 12/1985 belum ikut).
Dijalankan dengan `python -m eval.run`. Embedding 768 dimensi sama persis dengan 768 angka pertama
embedding 3072 dimensi yang dinormalkan (diuji pada 5 potongan), jadi keduanya cukup sekali diminta.

| Potongan | Dimensi | Soal | recall@5 | MRR | Indonesia→Inggris |
|---|---:|---|---:|---:|---:|
| struktur | 3072 | imigrasi | 10/10 | 0,950 | 6/6 |
| struktur | 768 | imigrasi | 10/10 | 0,950 | 6/6 |
| struktur | 768 | semua | 19/20 | 0,925 | 10/10 |

- Satu soal yang gagal (`id-id-03`) jawabannya hanya ada di SDSN, yang belum diindeks.
- Satu potongan pendek (judul) di UU 12/1994 belum punya embedding dan dilewati di baris ketiga.
- Soal latihannya hampir semua sudah terjawab, jadi selisih antarpilihan akan kecil. Kalau seri, yang
  lebih murah dan lebih sederhana yang dipilih.

## Reranker (23 Desember 2026)

`cross-encoder/mmarco-mMiniLMv2-L12-H384-v1`, reranker multibahasa kecil, di Raspberry Pi 4 dengan 2 core.
Menilai 20 potongan untuk satu pertanyaan makan 11,0 detik (150 token) sampai 25,1 detik (340 token), dengan
memori puncak 1.267 MB. Batasnya 5 detik, dan container web hanya punya 512 MB. **Dicoret.**

## Model embedding dari OpenRouter (24 Desember 2026)

Dijalankan dengan `python -m eval.bench`. Semua model memakai 1.024 dimensi dan satu penyedia yang tidak
menyimpan data. Selisih dengan Gemini adalah rentang 95% per soal (paired bootstrap, dikoreksi untuk dua
model). Aturan menangnya ditulis sebelum pengujian. Biaya seluruh uji sekitar $0,45.

| nDCG@10 pada soal umum | Gemini Embedding 2 | Qwen3 Embedding 8B | OpenAI 3 small |
|---|---:|---:|---:|
| Belebele Indonesia→Inggris, 900 soal | 0,965 | **0,988** (+0,014 sampai +0,034) | 0,858 (−0,127 sampai −0,088) |
| Belebele Indonesia→Indonesia, 900 soal | 0,968 | **0,989** (+0,013 sampai +0,031) | 0,894 (−0,090 sampai −0,058) |
| MIRACL Indonesia, 960 soal, 7.601 dokumen | 0,786 | **0,798** (+0,001 sampai +0,023) | 0,718 (−0,083 sampai −0,053) |

| 20 soal latihan dari dokumen sendiri | Gemini Embedding 2 | Qwen3 Embedding 8B | OpenAI 3 small |
|---|---:|---:|---:|
| Ditemukan di 5 teratas | **19** | 17 | 17 |
| MRR | **0,925** | 0,842 | 0,704 |
| Indonesia→Inggris | 10 dari 10 | 9 dari 10 | 9 dari 10 |

**Tidak ada model yang terbukti lebih akurat dari Gemini.** Syaratnya unggul di soal umum dan tidak
menurun di dokumen sendiri. Qwen memenuhi yang pertama, tetapi menemukan dua soal lebih sedikit.

- Kedua soal yang meleset dari Qwen (`id-en-15`, `id-id-05`) ada di peringkat 6. Dengan 20 soal, selisih
  dua bisa saja kebetulan. Belebele dan MIRACL mungkin juga pernah dilihat model saat dilatih.
- `id-id-03` meleset di semua model karena jawabannya ada di SDSN, yang belum ikut diuji.
- `gemini-embedding-2` lewat Vertex sama persis dengan Gemini langsung (20 potongan; 768, 1.024, dan
  3.072 dimensi), tetapi hanya menerima satu teks per permintaan.
- Pencarian 1.024 dimensi di Pi 4 butuh 80 ms pada 10.000 potongan (768: 65 ms), indeksnya 41 MB.

Ambang "tidak ditemukan", dari 19 soal yang jawabannya ada di indeks dan 5 soal tanpa jawaban:

| | Gemini (0,30) | Qwen (0,42) | OpenAI (0,55) |
|---|---:|---:|---:|
| Jarak terjauh, soal berjawaban | 0,265 | 0,361 | 0,539 |
| Jarak terdekat, soal tanpa jawaban | 0,323 | 0,490 | 0,510 |
| Salah tolak | 0 dari 19 | 0 dari 19 | 0 dari 19 |
| Salah temu | 0 dari 5 | 0 dari 5 | 1 dari 5 |

Ambang ini sementara: diukur di soal yang sama dengan yang dipakai memilihnya, dan jumlahnya sedikit.
