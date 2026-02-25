import { ArrowUp, Ban, BookX, CircleAlert, Coins, FileText, FileUp, LoaderCircle, SquarePen, X } from "lucide-react";
import {
  createContext,
  type FormEvent,
  type KeyboardEvent,
  type ReactNode,
  use,
  useEffect,
  useId,
  useRef,
  useState,
} from "react";
import Markdown from "react-markdown";
import { ask, type ChatEvent, message, type Offer, type Source, type Topic } from "./api";
import { Button } from "./components/button";

type Turn = {
  question: string;
  answer: string;
  relevant?: Extract<ChatEvent, { type: "scope" }>["relevant"];
  outside: boolean;
  cited: boolean;
  sources: Source[];
  state: "waiting" | "done" | "failed";
  error: string;
  offer?: Offer;
  paid?: string;
};

/** Izin memakai saldo, berlaku untuk semua topik sampai kuota gratis terbuka atau halaman ditutup. */
let paidUntil = 0;

type Props = { topic: Topic; ready: boolean; hidden: boolean; onUpload: () => void };

export function Chat({ topic, ready, hidden, onUpload }: Props) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [question, setQuestion] = useState("");
  const [shown, setShown] = useState<Source | null>(null);
  const opener = useRef<HTMLElement>(null);
  const quote = useRef<HTMLQuoteElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  const id = useId();
  const last = turns.at(-1);
  const waiting = last?.state === "waiting";

  // Pertanyaan baru dibawa ke atas layar, supaya awal jawaban dan label asalnya langsung terlihat.
  useEffect(() => {
    if (turns.length) scroller.current!.querySelector("article:last-child")!.scrollIntoView({ block: "start" });
  }, [turns.length]);

  // Di ponsel panel sumber mempersempit layar, jadi nomor yang ditekan dibawa kembali ke layar.
  useEffect(() => {
    if (!shown) return;
    opener.current?.scrollIntoView({ block: "nearest" });
    quote.current?.focus({ preventScroll: true });
  }, [shown]);

  function close() {
    setShown(null);
    opener.current?.focus();
  }

  function submit(event?: FormEvent) {
    event?.preventDefault();
    const asked = question.trim();
    if (!asked || waiting) return;
    setQuestion("");
    run(asked, turns);
  }

  function continuePaid({ question, offer }: Turn) {
    paidUntil = Date.now() + offer!.seconds * 1000;
    scroller.current!.focus({ preventScroll: true });
    run(question, turns.slice(0, -1));
  }

  async function run(asked: string, before: Turn[]) {
    const history = before
      .filter((turn) => turn.state === "done" && turn.answer)
      .slice(-3)
      .map(({ question, answer }) => ({ question, answer }));
    let turn: Turn = {
      question: asked,
      answer: "",
      outside: false,
      cited: false,
      sources: [],
      state: "waiting",
      error: "",
    };
    const change = (values: Partial<Turn>) => {
      turn = { ...turn, ...values };
      setTurns((all) => [...all.slice(0, -1), turn]);
    };
    setTurns([...before, turn]);
    try {
      for await (const event of ask(topic.name, asked, history, Date.now() < paidUntil)) {
        if (event.type === "scope") change({ relevant: event.relevant });
        else if (event.type === "outside") change({ outside: true });
        else if (event.type === "text") change({ answer: turn.answer + event.text });
        else if (event.type === "sources") change({ cited: event.cited, sources: event.sources });
        else if (event.type === "error") change({ state: "failed", error: event.message, offer: event.offer });
        else if (event.type === "paid") change({ paid: event.model });
        else change({ state: "done" });
      }
      if (turn.state === "waiting") throw new Error("putus");
    } catch (problem) {
      change({ state: "failed", error: message(problem) });
    }
  }

  function send(event: KeyboardEvent) {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      submit();
    }
  }

  return (
    <div className="flex min-h-0 flex-1 max-md:flex-col" hidden={hidden}>
      <div className="flex min-h-0 min-w-0 flex-1 flex-col">
        <div ref={scroller} tabIndex={0} className="@container-size min-h-0 flex-1 overflow-y-auto px-4 md:px-6">
          <div className="mx-auto flex min-h-full max-w-3xl flex-col">
            {!last && <Empty topic={topic} ready={ready} onUpload={onUpload} />}
            {turns.map((turn, index) => (
              <article key={index} className="py-5 last:min-h-[100cqh]">
                <h3 className="ml-auto w-fit max-w-[85%] rounded-2xl rounded-br-sm bg-raised px-4 py-2.5 leading-relaxed wrap-anywhere">
                  {turn.question}
                </h3>
                <Answer
                  topic={topic.name}
                  turn={turn}
                  shown={shown}
                  onShow={(source, button) => {
                    opener.current = button;
                    setShown(source === shown ? null : source);
                  }}
                />
                {turn.paid && (
                  <p className="mt-4 flex items-center gap-2 text-sm text-muted-foreground">
                    <Coins className="size-4 shrink-0" aria-hidden /> Memakai {turn.paid} lewat OpenRouter (berbayar)
                  </p>
                )}
                {turn.offer && turn === last && (
                  <div className="mt-4 rounded-xl border p-4 text-sm text-muted-foreground">
                    <p>
                      Bisa dilanjutkan sekarang dengan {turn.offer.model} lewat OpenRouter, memakai saldo Anda. Izin ini
                      berlaku sampai model gratis bisa dipakai lagi atau halaman ini ditutup.
                    </p>
                    <Button className="mt-3" onClick={() => continuePaid(turn)}>
                      Lanjutkan berbayar
                    </Button>
                  </div>
                )}
              </article>
            ))}
          </div>
        </div>
        <p className="sr-only" role="status">
          {waiting ? "Mencari jawaban" : last?.state === "done" ? "Jawaban selesai" : ""}
        </p>
        <form className={`px-3 pb-3 md:px-6 md:pb-5 ${shown ? "max-md:hidden" : ""}`} onSubmit={submit}>
          <div className="mx-auto max-w-3xl rounded-2xl border bg-raised p-2 transition-colors focus-within:border-muted-foreground">
            <label htmlFor={`${id}-question`} className="sr-only">
              Pertanyaan untuk {topic.name}
            </label>
            <textarea
              id={`${id}-question`}
              ref={box}
              rows={1}
              className="block field-sizing-content max-h-48 min-h-11 w-full resize-none bg-transparent px-2.5 py-2.5 text-base outline-none placeholder:text-muted-foreground"
              placeholder={ready ? `Tanya isi ${topic.name}` : "Menunggu dokumen siap"}
              maxLength={2000}
              value={question}
              onChange={(event) => setQuestion(event.target.value)}
              onKeyDown={send}
              disabled={!ready}
            />
            <div className="flex items-center justify-between gap-2">
              {last && !waiting ? (
                <Button
                  variant="ghost"
                  className="h-9 text-muted-foreground"
                  onClick={() => {
                    setTurns([]);
                    setShown(null);
                    box.current?.focus();
                  }}
                >
                  <SquarePen /> Percakapan baru
                </Button>
              ) : (
                <span className="min-w-0 truncate px-2.5 text-sm text-muted-foreground">
                  Hanya mencari di {topic.name}
                </span>
              )}
              <Button
                type="submit"
                className="size-9 rounded-full disabled:bg-muted disabled:text-muted-foreground disabled:opacity-100"
                aria-label="Tanya"
                disabled={!ready || waiting || !question.trim()}
              >
                {waiting ? <LoaderCircle className="animate-spin" /> : <ArrowUp className="size-5" />}
              </Button>
            </div>
          </div>
        </form>
      </div>
      {shown && (
        <aside
          aria-label="Isi sumber"
          onKeyDown={(event) => event.key === "Escape" && close()}
          className="flex min-h-0 shrink-0 flex-col bg-sidebar p-4 max-md:h-1/2 max-md:border-t md:w-96 md:border-l"
        >
          <div className="mb-3 flex items-start justify-between gap-2">
            <p className="min-w-0 text-sm">
              <span className="font-medium wrap-anywhere">{shown.file}</span>
              <span className="block text-muted-foreground">{shown.location}</span>
            </p>
            <Button variant="ghost" size="icon" aria-label="Tutup sumber" onClick={close}>
              <X />
            </Button>
          </div>
          <blockquote
            key={`${shown.file} ${shown.location} ${shown.number}`}
            ref={quote}
            tabIndex={0}
            className="min-h-0 overflow-y-auto border-l-2 border-primary pl-3.5 text-[0.9375rem] leading-relaxed wrap-anywhere whitespace-pre-line"
          >
            {shown.text}
          </blockquote>
        </aside>
      )}
    </div>
  );
}

function Empty({ topic, ready, onUpload }: Pick<Props, "topic" | "ready" | "onUpload">) {
  const running = topic.documents.filter((doc) => /queued|running/.test(doc.state)).length;
  return (
    <div className="m-auto max-w-lg py-8 text-center">
      <h3 className="text-2xl font-semibold text-balance wrap-anywhere md:text-3xl">
        {ready ? `Apa yang ingin Anda cari di ${topic.name}?` : "Belum ada dokumen yang siap ditanya"}
      </h3>
      <p className="mt-3 text-balance text-muted-foreground">
        {ready
          ? "Tulis dalam bahasa Indonesia atau Inggris. Percakapan hilang saat halaman ditutup."
          : running
            ? `${running} dokumen sedang diproses. Anda bisa bertanya setelah satu dokumen selesai.`
            : "Upload dokumen ke topik ini, lalu kembali ke sini untuk bertanya."}
      </p>
      {!ready && (
        <Button className="mt-6 h-11 px-5" onClick={onUpload}>
          <FileUp /> Buka dokumen
        </Button>
      )}
    </div>
  );
}

type AnswerProps = {
  topic: string;
  turn: Turn;
  shown: Source | null;
  onShow: (source: Source, button: HTMLElement) => void;
};

const Sources = createContext<{ sources: Source[] } & Omit<AnswerProps, "topic" | "turn">>(null!);

type SourceButtonProps = { number: string; label?: string; className: string; children: ReactNode };

/** Membuka isi satu sumber. Nomornya belum bisa dibuka selama jawaban masih ditulis. */
function SourceButton({ number, label, className, children }: SourceButtonProps) {
  const { sources, shown, onShow } = use(Sources);
  const source = sources.find((one) => String(one.number) === number);
  return (
    <button
      className={className}
      aria-label={label}
      aria-expanded={!!source && source === shown}
      disabled={!source}
      onClick={(event) => onShow(source!, event.currentTarget)}
    >
      {children}
    </button>
  );
}

/** Tautan dari model hanya dipakai untuk nomor sumber. Didefinisikan sekali, supaya fokus tidak hilang. */
function Cite({ href, children }: { href?: string; children?: ReactNode }) {
  if (!href?.startsWith("#sumber-")) return <>{children}</>;
  return (
    <SourceButton
      number={href.slice("#sumber-".length)}
      label={`Buka sumber ${children}`}
      className="mx-0.5 inline-grid h-5 min-w-5 place-items-center rounded-md bg-primary/18 px-1 align-[0.1em] font-sans text-xs font-semibold text-primary tabular-nums hover:bg-primary hover:text-primary-foreground aria-expanded:bg-primary aria-expanded:text-primary-foreground"
    >
      {children}
    </SourceButton>
  );
}

function Answer({ topic, turn, shown, onShow }: AnswerProps) {
  if (turn.relevant === "greeting") return <p className="mt-5">Halo. Tanyakan apa saja seputar topik {topic}.</p>;
  if (turn.relevant === "none")
    return (
      <p className="mt-5 flex gap-2.5 rounded-xl border p-4 text-muted-foreground">
        <Ban className="mt-1 size-4 shrink-0 text-foreground" aria-hidden />
        <span>
          <strong className="font-semibold text-foreground">Tidak relevan dengan topik {topic}.</strong> Pertanyaan ini
          tidak dijawab. Tanyakan hal yang berhubungan dengan topik ini.
        </span>
      </p>
    );
  return (
    <div className={turn.outside ? "mt-5 rounded-xl border border-dashed border-muted-foreground p-4" : "mt-5"}>
      {turn.outside && (
        <p className="mb-4 flex gap-2.5 text-sm text-muted-foreground">
          <BookX className="mt-0.5 size-4 shrink-0 text-foreground" aria-hidden />
          <span>
            <strong className="font-semibold text-foreground">Bukan dari dokumen.</strong> Jawabannya tidak ditemukan di
            topik ini. Yang berikut dari pengetahuan umum model AI, jadi periksa lagi.
          </span>
        </p>
      )}
      {turn.relevant === "part" && (
        <p className="mb-4 flex gap-2.5 text-sm text-muted-foreground">
          <Ban className="mt-0.5 size-4 shrink-0 text-foreground" aria-hidden />
          <span>
            <strong className="font-semibold text-foreground">Sebagian tidak dijawab.</strong> Bagian pertanyaan yang
            tidak relevan dengan topik {topic} dilewati.
          </span>
        </p>
      )}
      {turn.state === "waiting" && !turn.answer && (
        <p className="flex items-center gap-2 text-muted-foreground">
          <LoaderCircle className="size-4 animate-spin" aria-hidden /> Mencari di dokumen…
        </p>
      )}
      <Sources value={{ sources: turn.sources, shown, onShow }}>
        <div className="prose-answer">
          <Markdown
            // Teks model tidak dipercaya: gambar dibuang, dan tautan tidak pernah dibuka.
            disallowedElements={["img"]}
            components={{ a: Cite }}
          >
            {turn.answer.replace(/\s*\[(\d+)\]/g, "[$1](#sumber-$1)")}
          </Markdown>
        </div>
        {turn.sources.length > 0 && (
          <section className="mt-5" aria-label="Sumber">
            {!turn.cited && (
              <h4 className="mb-2 text-sm text-muted-foreground">
                Jawaban ini tidak menyebut sumbernya. Potongan yang dibaca:
              </h4>
            )}
            <ul className="flex flex-wrap gap-2">
              {turn.sources.map((source) => (
                <li key={source.number} className="flex max-w-full">
                  <SourceButton
                    number={String(source.number)}
                    className="flex h-9 min-w-0 items-center gap-2 rounded-lg border px-2.5 text-[0.8125rem] hover:bg-raised aria-expanded:bg-raised"
                  >
                    <span className="font-semibold text-primary tabular-nums">{source.number}</span>
                    <FileText className="size-3.5 shrink-0 text-muted-foreground" aria-hidden />
                    <span className="min-w-0 truncate">{source.file}</span>
                    <span className="shrink-0 text-muted-foreground">{source.location}</span>
                  </SourceButton>
                </li>
              ))}
            </ul>
          </section>
        )}
      </Sources>
      {turn.error && (
        <p className="mt-4 flex gap-2.5 text-sm text-destructive" role="alert">
          <CircleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
          <span>
            {turn.error}
            {turn.answer && " Jawaban di atas belum lengkap."}
          </span>
        </p>
      )}
    </div>
  );
}
