import type { ChatEvent, Topic } from "../../src/api";
import { anyReply, type State } from "../states";

const never = new Promise<never>(() => {});
const wait = (ms: number) => new Promise((done) => setTimeout(done, ms));
const json = (status: number, data: unknown) => Response.json(data, { status });
const failure = ([status, error]: [number, string]) => json(status, { error });

/** Ganti fetch dengan server palsu yang mulai dari satu keadaan. */
export function serve(state: State, pause: number) {
  const topics: Topic[] = structuredClone(state.topics ?? []);
  const replies = [...(state.replies ?? [])];
  let signedOut = !!state.signedOut;
  let loads = 0;

  // Dokumen yang baru di-upload berjalan sampai siap.
  async function process(topic: Topic, file: string) {
    const doc: Topic["documents"][number] = { file, state: "queued", detail: "", done: 0, total: 0 };
    topic.documents = [...topic.documents.filter((one) => one.file !== file), doc];
    await wait(2500);
    for (let done = 0; done <= 12; done++) {
      Object.assign(doc, { state: "running", detail: "Membaca halaman", done, total: 12 });
      await wait(700);
    }
    Object.assign(doc, { state: "done", detail: "31 potongan" });
  }

  window.fetch = async (input, init) => {
    const path = String(input).replace("/api/", "");
    if (path === "login") {
      if (state.login === "hang") return never;
      await wait(pause);
      if (state.login) return failure(state.login);
      signedOut = false;
      return json(200, {});
    }
    if (path === "topics" && init?.method !== "POST") {
      loads++;
      if (state.load === "hang") return never;
      if (state.load === "offline" || (state.load === "offline-later" && loads > 1)) throw new TypeError("offline");
      return signedOut ? failure([401, "Silakan masuk dulu"]) : json(200, { topics: structuredClone(topics) });
    }
    if (path === "topics") {
      const { name, model } = JSON.parse(String(init!.body));
      if (state.create) return failure(state.create);
      if (topics.some((topic) => topic.name === name)) return failure([409, `Topik '${name}' sudah ada`]);
      topics.push({ name, model, documents: [] });
      topics.sort((a, b) => a.name.localeCompare(b.name));
      return json(201, { name });
    }
    if (path === "chat") {
      const { topic, question } = JSON.parse(String(init!.body));
      const { events, ending } = replies.shift() ?? anyReply(topic, question);
      return new Response(stream(events, ending, pause));
    }
    if (state.upload === "hang") return never;
    await wait(pause);
    if (state.upload) return failure(state.upload);
    const topic = topics.find((one) => path.startsWith(`topics/${one.name}/`))!;
    process(topic, ((init!.body as FormData).get("file") as File).name);
    return json(202, {});
  };
}

function stream(events: ChatEvent[], ending: "stop" | "hang" | undefined, pause: number) {
  const encoder = new TextEncoder();
  return new ReadableStream({
    async start(controller) {
      await wait(pause * 2);
      for (const event of events) {
        controller.enqueue(encoder.encode(`data: ${JSON.stringify(event)}\n\n`));
        if (event.type === "text") await wait(pause / 10);
      }
      if (ending !== "hang") controller.close();
    },
  });
}
