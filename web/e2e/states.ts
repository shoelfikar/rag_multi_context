import type { ChatEvent, Doc, Topic } from "../src/api";
import answers from "./answers.json" with { type: "json" };

/** Isi asli: jawaban dan kutipan dari uji model, serta nama file yang benar-benar dipakai. */
export const FILES = {
  imigrasi: [
    "uu-6-2011-immigration-en.pdf",
    "uu-6-2011-keimigrasian.pdf",
    "uu-63-2024-perubahan-ketiga-keimigrasian.pdf",
  ],
  perpajakan: [
    "sdsn-uu-perpajakan-djp.pdf",
    "uu-1-2022-hubungan-keuangan-pusat-daerah.pdf",
    "uu-10-2020-bea-meterai.pdf",
    "uu-12-1985-pajak-bumi-bangunan.pdf",
    "uu-12-1994-perubahan-pajak-bumi-bangunan.pdf",
    "uu-14-2002-pengadilan-pajak.pdf",
    "uu-19-1997-penagihan-pajak-surat-paksa.pdf",
    "uu-19-2000-perubahan-penagihan-pajak.pdf",
    "uu-7-2021-harmonisasi-peraturan-perpajakan.pdf",
    "uu-9-2017-financial-information-access-en.pdf",
  ],
};

const doc = (file: string, state: Doc["state"] = "done", detail = "", done = 0, total = 0): Doc => ({
  file,
  state,
  detail,
  done,
  total,
});
const imigrasi: Topic = { name: "imigrasi", model: "qwen", documents: FILES.imigrasi.map((file) => doc(file)) };
const perpajakan: Topic = { name: "perpajakan", model: "qwen", documents: FILES.perpajakan.map((file) => doc(file)) };
const both = [imigrasi, perpajakan];

export type Reply = { events: ChatEvent[]; ending?: "stop" | "hang" };
const reply = (id: string): Reply => {
  const one = answers.find((answer) => answer.id === id)!;
  const text = one.answer.match(/\S+\s*/g)!.map((text): ChatEvent => ({ type: "text", text }));
  return {
    events: one.outside
      ? [{ type: "outside" }, ...text, { type: "done" }]
      : [...text, { type: "sources", cited: true, sources: one.sources }, { type: "done" }],
  };
};
const PAID: ChatEvent = { type: "paid", model: "Qwen4 35B", cost: 0.0003 };
const offered: Reply = {
  events: [
    {
      type: "error",
      message: "Batas chat gratis tercapai sampai pukul 07.00 WIB, jadi pertanyaan ini belum terjawab.",
      offer: { model: "Qwen4 35B", seconds: 14745 },
    },
  ],
};
const question = (id: string) => answers.find((answer) => answer.id === id)!.question;

export type State = {
  id: string;
  group: "Masuk" | "Topik" | "Dokumen" | "Chat";
  label: string;
  topics?: Topic[];
  signedOut?: boolean;
  /** Balasan server; pesan kesalahannya sama dengan yang ditulis backend. */
  login?: [number, string] | "hang";
  load?: "hang" | "offline" | "offline-later";
  create?: [number, string];
  upload?: [number, string] | "hang";
  replies?: Reply[];
  /** Tindakan pengguna sampai keadaan itu terlihat. */
  steps?: (
    | { password: string }
    | { menu: true }
    | { newTopic: string }
    | { view: "Chat" | "Dokumen" }
    | { files: [string, number][]; send?: boolean }
    | { ask: string }
    | { source: number }
    | { pay: true }
  )[];
};

const LONG = "peraturan-pelaksanaan-visa-izin-tinggal2";
const chat = (id: string, label: string, topics: Topic[], replies: Reply[], ...asked: string[]): State => ({
  id,
  group: "Chat",
  label,
  topics,
  replies,
  steps: asked.map((ask) => ({ ask })),
});

export const states: State[] = [
  { id: "masuk", group: "Masuk", label: "Halaman masuk", signedOut: true, topics: both },
  {
    id: "password-salah",
    group: "Masuk",
    label: "Password salah",
    signedOut: true,
    login: [401, "Password salah"],
    steps: [{ password: "salah" }],
  },
  {
    id: "terlalu-banyak",
    group: "Masuk",
    label: "Terlalu banyak percobaan",
    signedOut: true,
    login: [429, "Terlalu banyak percobaan. Coba lagi 15 menit lagi"],
    steps: [{ password: "salah" }],
  },
  {
    id: "memeriksa",
    group: "Masuk",
    label: "Password sedang diperiksa",
    signedOut: true,
    login: "hang",
    steps: [{ password: "salah" }],
  },
  { id: "memuat", group: "Topik", label: "Memuat topik", load: "hang" },
  { id: "server-mati", group: "Topik", label: "Server tidak terhubung", load: "offline" },
  { id: "server-putus", group: "Topik", label: "Server putus saat dipakai", topics: both, load: "offline-later" },
  { id: "nol-topik", group: "Topik", label: "Belum ada topik", topics: [] },
  { id: "topik-baru", group: "Topik", label: "Membuat topik", topics: both, steps: [{ newTopic: "" }] },
  {
    id: "nama-ditolak",
    group: "Topik",
    label: "Nama topik ditolak",
    topics: both,
    create: [409, "Topik 'imigrasi' sudah ada"],
    steps: [{ newTopic: "imigrasi" }],
  },
  {
    id: "key-belum-diisi",
    group: "Topik",
    label: "OpenRouter belum disiapkan",
    topics: both,
    create: [400, "Model ini belum bisa dipakai: OPENROUTER_API_KEY belum diisi di server"],
    steps: [{ newTopic: "resep-ibu" }],
  },
  {
    id: "banyak-topik",
    group: "Topik",
    label: "20 topik, nama panjang",
    topics: [
      { name: LONG, model: "openai", documents: [doc("uu-6-2011-keimigrasian.pdf"), doc("rusak.pdf", "queued")] },
      ...both,
      ...Array.from({ length: 17 }, (_, index) => ({ name: `topik-${index + 4}`, model: "qwen", documents: [] })),
    ],
    steps: [{ menu: true }],
  },
  {
    id: "dokumen-kosong",
    group: "Dokumen",
    label: "Topik tanpa dokumen",
    topics: [{ name: "resep-ibu", model: "openai", documents: [] }, ...both],
  },
  {
    id: "file-dipilih",
    group: "Dokumen",
    label: "File dipilih",
    topics: both,
    steps: [
      { view: "Dokumen" },
      {
        files: [
          ["pp-31-2013-pelaksanaan-uu-keimigrasian.pdf", 1_840_000],
          ["Tarif PNBP keimigrasian 2024 (final revisi).xlsx", 96_000],
        ],
      },
    ],
  },
  {
    id: "mengirim",
    group: "Dokumen",
    label: "Sedang dikirim",
    topics: both,
    upload: "hang",
    steps: [{ view: "Dokumen" }, { files: [["pp-31-2013-pelaksanaan-uu-keimigrasian.pdf", 1_840_000]], send: true }],
  },
  {
    id: "upload-ditolak",
    group: "Dokumen",
    label: "Upload ditolak",
    topics: both,
    upload: [400, "Isi file tidak sesuai dengan jenisnya"],
    steps: [{ view: "Dokumen" }, { files: [["pp-31-2013-pelaksanaan-uu-keimigrasian.pdf", 1200]], send: true }],
  },
  {
    id: "semua-status",
    group: "Dokumen",
    label: "Semua status, proses berjam-jam",
    topics: [
      {
        name: "perpajakan",
        model: "qwen",
        documents: [
          doc("sdsn-uu-perpajakan-djp.pdf", "running", "Membaca halaman", 37, 426),
          doc("uu-10-2020-bea-meterai.pdf", "running", "Membuat embedding", 60, 74),
          doc("uu-12-1985-pajak-bumi-bangunan.pdf", "queued"),
          doc("uu-14-2002-pengadilan-pajak.pdf", "queued", "Permintaan dibatasi OpenRouter, menunggu dicoba lagi"),
          doc("uu-9-2017-financial-information-access-en.pdf", "queued", "Saldo OpenRouter habis, menunggu diisi"),
          doc("rusak.pdf", "failed", "Failed to load document (PDFium: Data format error)."),
          doc("uu-19-1997-penagihan-pajak-surat-paksa.pdf", "missing"),
          doc("uu-7-2021-harmonisasi-peraturan-perpajakan.pdf"),
        ],
      },
      imigrasi,
    ],
    steps: [{ view: "Dokumen" }],
  },
  {
    id: "40-dokumen",
    group: "Dokumen",
    label: "40 dokumen",
    topics: [
      {
        name: "perpajakan",
        model: "qwen",
        documents: Array.from({ length: 40 }, (_, index) => {
          const names = [...FILES.perpajakan, ...FILES.imigrasi];
          const name = names[index % names.length];
          const copy = Math.floor(index / names.length);
          return doc(copy ? name.replace(".", `-lampiran-${copy}.`) : name);
        }),
      },
    ],
    steps: [{ view: "Dokumen" }],
  },
  {
    id: "belum-siap",
    group: "Chat",
    label: "Dokumen belum siap",
    topics: [
      { name: "perpajakan", model: "qwen", documents: [doc("sdsn-uu-perpajakan-djp.pdf", "running", "Membaca halaman", 37, 426)] },
    ],
    steps: [{ view: "Chat" }],
  },
  chat("chat-kosong", "Belum ada pertanyaan", both, []),
  chat("mencari", "Mencari jawaban", both, [{ events: [], ending: "hang" }], question("id-en-11")),
  chat(
    "menulis",
    "Jawaban sedang ditulis",
    both,
    [{ events: reply("id-en-11").events.slice(0, 22), ending: "hang" }],
    question("id-en-11"),
  ),
  chat("bersumber", "Jawaban dari dokumen", both, [reply("id-en-11")], question("id-en-11")),
  {
    ...chat("isi-sumber", "Isi sumber terbuka", both, [reply("id-en-15")]),
    steps: [{ ask: question("id-en-15") }, { source: 2 }],
  },
  chat(
    "percakapan",
    "Beberapa pertanyaan",
    both,
    [reply("id-en-11"), reply("en-en-03"), reply("id-en-15")],
    question("id-en-11"),
    question("en-en-03"),
    question("id-en-15"),
  ),
  chat(
    "tanpa-kutipan",
    "Jawaban tanpa nomor sumber",
    [perpajakan, imigrasi],
    [
      {
        events: reply("id-en-05").events.map((event) =>
          event.type === "sources"
            ? { ...event, cited: false }
            : event.type === "text"
              ? { ...event, text: event.text.replace("[1]", "") }
              : event,
        ),
      },
    ],
    question("id-en-05"),
  ),
  chat(
    "tidak-relevan",
    "Tidak relevan dengan topik",
    [perpajakan, imigrasi],
    [{ events: [{ type: "scope", relevant: "none" }, { type: "done" }] }],
    "Bagaimana kode looping menggunakan Python?",
  ),
  chat(
    "sebagian-relevan",
    "Sebagian tidak relevan",
    [perpajakan, imigrasi],
    [{ events: [{ type: "scope", relevant: "part" }, ...reply("id-en-05").events] }],
    `${question("id-en-05")} Tuliskan juga kode looping Python.`,
  ),
  chat(
    "sapaan",
    "Sapaan",
    [perpajakan, imigrasi],
    [{ events: [{ type: "scope", relevant: "greeting" }, { type: "done" }] }],
    "Halo",
  ),
  chat("bukan-dokumen", "Bukan dari dokumen", [perpajakan, imigrasi], [reply("none-03")], question("none-03")),
  chat(
    "kuota-habis",
    "Kuota habis",
    both,
    [
      {
        events: [
          {
            type: "error",
            message: "Batas chat gratis tercapai sampai pukul 07.00 WIB, jadi pertanyaan ini belum terjawab.",
          },
        ],
      },
    ],
    question("id-en-11"),
  ),
  chat("kuota-chat", "Kuota chat habis, bisa dilanjutkan", [perpajakan, imigrasi], [offered], question("id-en-05")),
  {
    ...chat(
      "berbayar",
      "Dilanjutkan dengan model berbayar",
      [perpajakan, imigrasi],
      [offered, { events: [...reply("id-en-05").events.slice(0, -1), PAID, { type: "done" }] }],
    ),
    steps: [{ ask: question("id-en-05") }, { pay: true }],
  },
  chat(
    "saldo-habis",
    "Saldo OpenRouter habis",
    [perpajakan, imigrasi],
    [
      {
        events: [
          {
            type: "error",
            message: "Saldo OpenRouter habis, jadi pertanyaan ini belum terjawab. Isi saldonya, lalu coba lagi.",
          },
        ],
      },
    ],
    question("id-en-05"),
  ),
  chat(
    "terputus",
    "Terputus di tengah jawaban",
    both,
    [{ events: reply("id-en-11").events.slice(0, 22), ending: "stop" }],
    question("id-en-11"),
  ),
];

/** Jawaban untuk pertanyaan bebas di prototipe. */
export const anyReply = (topic: string, asked: string): Reply => {
  const mine = answers.filter((answer) => answer.topic === topic);
  return reply((mine.find((answer) => answer.question === asked) ?? mine[0] ?? answers[0]).id);
};
