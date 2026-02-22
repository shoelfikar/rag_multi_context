import {
  CircleAlert,
  CircleCheck,
  CircleDashed,
  Clock,
  FileText,
  LoaderCircle,
  ShieldAlert,
  Upload,
} from "lucide-react";
import { type DragEvent, useRef, useState } from "react";
import { type Doc, message, type Topic, upload } from "./api";
import { Button } from "./components/button";
import { MODELS } from "./models";

const TYPES = ".pdf,.docx,.xlsx,.pptx,.md,.html";

const size = (bytes: number) =>
  bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`;

export function Documents({ topic, hidden, refresh }: { topic: Topic; hidden: boolean; refresh: () => Promise<void> }) {
  const [chosen, setChosen] = useState<File[]>([]);
  const [sending, setSending] = useState("");
  const [errors, setErrors] = useState<string[]>([]);
  const [over, setOver] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const model = MODELS[topic.model];

  function choose(files: FileList | null) {
    if (sending || !files?.length) return;
    setChosen([...files]);
    setErrors([]);
  }

  function clear() {
    setChosen([]);
    input.current!.value = "";
    input.current!.focus();
  }

  async function send() {
    const problems: string[] = [];
    for (const file of chosen) {
      setSending(file.name);
      try {
        await upload(topic.name, file);
      } catch (problem) {
        problems.push(`${file.name}: ${message(problem)}`);
      }
    }
    setSending("");
    setErrors(problems);
    clear();
    await refresh();
  }

  const drag = (inside: boolean) => (event: DragEvent) => {
    event.preventDefault();
    setOver(inside);
  };

  return (
    <div className="min-h-0 flex-1 overflow-y-auto px-4 pt-4 pb-12 md:px-6" tabIndex={0} hidden={hidden}>
      <div className="mx-auto max-w-3xl">
        <label
          className="grid justify-items-center gap-1 rounded-xl border border-dashed px-5 py-8 text-center transition-colors hover:bg-raised has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ring has-disabled:opacity-60 data-over:border-primary data-over:bg-raised"
          data-over={over || undefined}
          onDragOver={drag(true)}
          onDragLeave={drag(false)}
          onDrop={(event) => {
            drag(false)(event);
            choose(event.dataTransfer.files);
          }}
        >
          <Upload className="mb-2 size-6 text-primary" aria-hidden />
          <span className="font-medium">
            Pilih file<span className="max-md:hidden"> atau seret ke sini</span>
          </span>
          <span className="max-w-md text-sm text-muted-foreground">
            PDF, Word, Excel, PowerPoint, Markdown, atau HTML, maksimal 100 MB. PDF diproses sekitar 1 menit per
            halaman, dan halaman ini boleh ditutup sambil menunggu.
          </span>
          <input
            ref={input}
            type="file"
            className="sr-only"
            aria-label={`Tambah dokumen ke ${topic.name}`}
            multiple
            accept={TYPES}
            disabled={!!sending}
            onChange={(event) => choose(event.target.files)}
          />
        </label>
        <p className="mt-3 flex gap-2.5 text-sm text-muted-foreground">
          <ShieldAlert className="mt-0.5 size-4 shrink-0 text-foreground" aria-hidden />
          <span>
            <strong className="font-semibold text-foreground">Jangan upload dokumen pribadi atau rahasia.</strong>{" "}
            {model?.openRouter
              ? "Isinya diindeks lewat OpenRouter tanpa disimpan, tetapi pertanyaan dan potongan yang cocok tetap dikirim ke Gemini gratis, dan Google boleh memakainya."
              : "Isi dokumen dan pertanyaan dikirim ke Gemini gratis, dan Google boleh memakainya."}
          </span>
        </p>
        <p className="mt-2 pl-6.5 text-sm text-muted-foreground">Model pencarian: {model?.name ?? topic.model}</p>
        {chosen.length > 0 && (
          <div className="mt-5 rounded-xl bg-raised p-4">
            <ul className="space-y-1.5 text-sm">
              {chosen.map((file) => (
                <li key={file.name} className="flex justify-between gap-4">
                  <span className="min-w-0 wrap-anywhere">{file.name}</span>
                  <span className="shrink-0 text-muted-foreground tabular-nums">{size(file.size)}</span>
                </li>
              ))}
            </ul>
            <div className="mt-4 flex flex-wrap items-center gap-2">
              <Button className="h-10 px-4" onClick={send} disabled={!!sending}>
                {sending ? <LoaderCircle className="animate-spin" /> : <Upload />}
                {sending ? "Mengirim…" : `Upload ${chosen.length} dokumen`}
              </Button>
              {!sending && (
                <Button variant="ghost" className="h-10 px-4" onClick={clear}>
                  Batal
                </Button>
              )}
              <span className="min-w-0 text-sm wrap-anywhere text-muted-foreground" role="status">
                {sending}
              </span>
            </div>
          </div>
        )}
        {errors.length > 0 && (
          <div className="mt-5 rounded-xl border border-destructive/50 p-4 text-sm text-destructive" role="alert">
            <ul className="space-y-1">
              {errors.map((error) => (
                <li key={error} className="wrap-anywhere">
                  {error}
                </li>
              ))}
            </ul>
          </div>
        )}
        {topic.documents.length === 0 ? (
          <p className="mt-10 text-center text-muted-foreground">
            Topik ini masih kosong. Upload dokumen pertama untuk mulai bertanya.
          </p>
        ) : (
          <>
            <h3 className="mt-9 mb-1 flex flex-wrap items-baseline justify-between gap-x-4">
              <span className="font-semibold">Dokumen</span>
              <span className="text-sm text-muted-foreground tabular-nums">{summary(topic.documents)}</span>
            </h3>
            <ul className="divide-y" aria-label={`Dokumen ${topic.name}`}>
              {topic.documents.map((doc) => (
                <li
                  key={doc.file}
                  className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 py-3 sm:grid-cols-[auto_1fr_15rem]"
                >
                  <FileText className="mt-0.5 size-4 text-muted-foreground" aria-hidden />
                  <span className="min-w-0 text-[0.9375rem] wrap-anywhere">{doc.file}</span>
                  <div className="text-sm text-muted-foreground max-sm:col-start-2">
                    <Status doc={doc} />
                  </div>
                </li>
              ))}
            </ul>
          </>
        )}
      </div>
    </div>
  );
}

function summary(documents: Doc[]) {
  const count = (...states: Doc["state"][]) => documents.filter((doc) => states.includes(doc.state)).length;
  const parts: [number, string][] = [
    [count("done"), "siap"],
    [count("queued", "running"), "diproses"],
    [count("failed", "missing"), "perlu dilihat"],
  ];
  return parts
    .filter(([number]) => number)
    .map(([number, label]) => `${number} ${label}`)
    .join(", ");
}

function Status({ doc }: { doc: Doc }) {
  const line = "flex gap-2 [&_svg]:mt-0.5 [&_svg]:size-4 [&_svg]:shrink-0";
  switch (doc.state) {
    case "done":
      return (
        <span className={line}>
          <CircleCheck aria-hidden />
          {doc.detail.includes("OpenRouter") ? "Siap ditanya, dilanjutkan lewat OpenRouter (berbayar)" : "Siap ditanya"}
        </span>
      );
    case "queued":
      return (
        <span className={line}>
          <Clock aria-hidden /> {doc.detail || "Menunggu giliran"}
        </span>
      );
    case "failed":
      return (
        <span className={`${line} text-destructive`}>
          <CircleAlert aria-hidden />
          <span className="min-w-0 wrap-anywhere">
            Gagal: {doc.detail.replace(/\.$/, "")}. Perbaiki filenya, lalu upload lagi.
          </span>
        </span>
      );
    case "missing":
      return (
        <span className={line}>
          <CircleDashed aria-hidden /> Belum diproses. Jalankan ingest topik ini di terminal.
        </span>
      );
    case "running":
      return (
        <span className="block text-foreground">
          <span className={line}>
            <LoaderCircle className="animate-spin text-primary" aria-hidden />
            <span className="tabular-nums">
              {doc.detail || "Memulai"}
              {doc.total > 0 && ` ${doc.done} dari ${doc.total}`}
            </span>
          </span>
          <progress
            className="mt-2 block h-1 w-full appearance-none overflow-hidden rounded-full bg-muted [&::-moz-progress-bar]:bg-primary [&::-webkit-progress-bar]:bg-muted [&::-webkit-progress-value]:bg-primary"
            aria-label={`Kemajuan ${doc.file}`}
            max={doc.total || 1}
            value={doc.done}
          />
        </span>
      );
  }
}
