export type Doc = {
  file: string;
  state: "queued" | "running" | "done" | "failed" | "missing";
  detail: string;
  done: number;
  total: number;
};
export type Topic = { name: string; model: string; documents: Doc[] };
export type Source = { number: number; file: string; location: string; text: string };
/** Kuota chat gratis habis: bisa dilanjutkan dengan model berbayar, dan terbuka lagi setelah `seconds`. */
export type Offer = { model: string; seconds: number };
export type ChatEvent =
  /** Hasil saringan topik: tidak relevan sama sekali, sebagian, atau hanya sapaan. */
  | { type: "scope"; relevant: "none" | "part" | "greeting" }
  | { type: "outside" }
  | { type: "text"; text: string }
  | { type: "sources"; cited: boolean; sources: Source[] }
  /** Ditulis model berbayar, biayanya dalam dolar. */
  | { type: "paid"; model: string; cost: number }
  | { type: "done" }
  | { type: "error"; message: string; offer?: Offer };

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

async function request(path: string, init?: RequestInit): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(`/api/${path}`, init);
  } catch {
    throw new ApiError(0, "Server tidak bisa dihubungi. Periksa jaringan rumah, lalu coba lagi.");
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(response.status, body?.error ?? `Server gagal menjawab (${response.status}).`);
  }
  return response;
}

const post = (path: string, data: unknown) =>
  request(path, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(data),
  });

export const login = (password: string) => post("login", { password });
export const createTopic = (name: string, model: string) => post("topics", { name, model });
export const getTopics = async (): Promise<Topic[]> => (await (await request("topics")).json()).topics;

export function upload(topic: string, file: File) {
  const body = new FormData();
  body.append("file", file);
  return request(`topics/${encodeURIComponent(topic)}/documents`, { method: "POST", body });
}

export async function* ask(
  topic: string,
  question: string,
  history: { question: string; answer: string }[],
  paid: boolean,
): AsyncGenerator<ChatEvent> {
  const response = await post("chat", { topic, question, history, paid });
  const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader();
  let pending = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    const blocks = (pending + value).split(/\r?\n\r?\n/);
    pending = blocks.pop()!;
    for (const block of blocks) {
      // Baris lain adalah komentar ping dari server.
      const data = block.split(/\r?\n/).find((line) => line.startsWith("data: "));
      if (data) yield JSON.parse(data.slice(6));
    }
  }
}

export const message = (error: unknown) =>
  error instanceof ApiError ? error.message : "Sambungan terputus sebelum selesai. Coba lagi.";
