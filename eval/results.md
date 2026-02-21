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

Lima halaman scan yang ditranskrip manual, dijalankan dengan `python -m eval.ocr`. Setiap mesin memakai
Docling yang sama; waktu dan memori di Raspberry Pi 4 diukur pada dua halaman, setelah model dimuat.

| | Teks bawaan PDF | Tesseract `ind+eng` | RapidOCR `latin` |
|---|---:|---:|---:|
| Kata cocok dengan transkrip | 93,2% | 96,8% | 98,3% |
| Huruf salah, tanpa halaman tabel | 1,5–3,9% | 1,1–3,5% | 1,4–3,4% |
| Waktu per halaman di Mac | 0,7 detik | 2,8 detik | 2,5 detik |
| Waktu per halaman di Pi 4 (2 core) | – | 35,9 detik | 51,8 detik |
| Memori puncak di Pi 4 | – | 1.153 MB | 1.502 MB |

**Dipilih: Tesseract.** RapidOCR sedikit lebih teliti, tetapi 44% lebih lambat di Pi, memakai 350 MB lebih
banyak, dan menambah dependensi. Selisihnya sekitar 13 kata dari 900, sebagian besar titik-titik dan nomor
halaman. Lima halaman terlalu sedikit untuk memastikan selisih sekecil itu.

- Teks bawaan PDF gugur: beberapa tarif salah atau hilang, misalnya 1,2%, 6%, dan lapisan tarif 5–35%.
- Di satu halaman tabel, ketiganya punya huruf salah sekitar 76% karena urutan bacanya berbeda dari
  transkrip. Kata cocoknya 1 salah di Tesseract dan 0 di RapidOCR, jadi isinya terbaca.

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
