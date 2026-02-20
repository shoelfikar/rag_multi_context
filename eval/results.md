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
