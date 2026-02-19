import { type FormEvent, type KeyboardEvent, useEffect, useId, useRef, useState } from "react";
import Markdown from "react-markdown";
import { ask, message, type Source } from "./api";

type Turn = {
  question: string;
  answer: string;
  outside: boolean;
  cited: boolean;
  sources: Source[];
  state: "waiting" | "done" | "failed";
  error: string;
};

type Props = { topic: string; ready: boolean; hidden: boolean; onUpload: () => void };

export function Chat({ topic, ready, hidden, onUpload }: Props) {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [question, setQuestion] = useState("");
  const end = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  const id = useId();
  const last = turns.at(-1);
  const waiting = last?.state === "waiting";

  useEffect(() => {
    if (turns.length) end.current?.scrollIntoView({ block: "end" });
  }, [turns.length]);

  async function submit(event?: FormEvent) {
    event?.preventDefault();
    const asked = question.trim();
    if (!asked || waiting) return;
    const history = turns
      .filter((turn) => turn.state === "done")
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
    setTurns((all) => [...all, turn]);
    setQuestion("");
    try {
      for await (const event of ask(topic, asked, history)) {
        if (event.type === "outside") change({ outside: true });
        else if (event.type === "text") change({ answer: turn.answer + event.text });
        else if (event.type === "sources") change({ cited: event.cited, sources: event.sources });
        else if (event.type === "error") change({ state: "failed", error: event.message });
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
    <div className="chat" hidden={hidden}>
      <div className="turns">
        {!ready && (
          <div className="empty">
            <p>Topik ini belum punya dokumen yang siap ditanya.</p>
            <button className="primary" onClick={onUpload}>
              Buka dokumen
            </button>
          </div>
        )}
        {ready && !last && (
          <p className="empty">
            Tanyakan apa saja tentang isi {topic}, dalam bahasa Indonesia atau Inggris. Jawabannya hanya dicari di
            topik ini, dan hilang saat halaman ditutup.
          </p>
        )}
        {turns.map((turn, index) => (
          <article key={index} className="turn">
            <h3>{turn.question}</h3>
            <Answer turn={turn} prefix={`${id}-${index}`} />
          </article>
        ))}
        <div ref={end} />
      </div>
      <p className="visually-hidden" role="status">
        {waiting ? "Mencari jawaban" : last?.state === "done" ? "Jawaban selesai" : ""}
      </p>
      <form className="ask" onSubmit={submit}>
        <label htmlFor={`${id}-question`}>Pertanyaan untuk {topic}</label>
        <div className="row">
          <textarea
            id={`${id}-question`}
            ref={box}
            rows={2}
            maxLength={2000}
            value={question}
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={send}
            disabled={!ready}
          />
          <button className="primary" disabled={!ready || waiting || !question.trim()}>
            Tanya
          </button>
        </div>
        {last && !waiting && (
          <button
            type="button"
            className="quiet"
            onClick={() => {
              setTurns([]);
              box.current?.focus();
            }}
          >
            Mulai percakapan baru
          </button>
        )}
      </form>
    </div>
  );
}

function Answer({ turn, prefix }: { turn: Turn; prefix: string }) {
  function open(number: string) {
    const source = document.getElementById(`${prefix}-${number}`) as HTMLDetailsElement | null;
    if (!source) return;
    source.open = true;
    source.querySelector("summary")!.focus();
  }

  return (
    <div className={turn.outside ? "answer outside" : "answer paper"}>
      {turn.outside && (
        <p className="outside-label">
          <strong>Bukan dari dokumen.</strong> Jawabannya tidak ditemukan di topik ini. Yang berikut dari pengetahuan
          umum Gemini, jadi periksa lagi.
        </p>
      )}
      {turn.state === "waiting" && !turn.answer && <p className="searching">Mencari di dokumen…</p>}
      <Markdown
        // Teks model tidak dipercaya: gambar dibuang, dan tautan hanya untuk nomor sumber.
        disallowedElements={["img"]}
        components={{
          a: ({ href, children }) =>
            href?.startsWith("#sumber-") ? (
              <button
                className="cite"
                aria-label={`Buka sumber ${children}`}
                onClick={() => open(href.slice("#sumber-".length))}
              >
                {children}
              </button>
            ) : (
              <>{children}</>
            ),
        }}
      >
        {turn.answer.replace(/\[(\d+)\]/g, "[$1](#sumber-$1)")}
      </Markdown>
      {turn.sources.length > 0 && (
        <section className="sources" aria-label="Sumber">
          <h4>{turn.cited ? "Sumber" : "Jawaban ini tidak menyebut sumbernya. Potongan yang dibaca:"}</h4>
          {turn.sources.map((source) => (
            <details key={source.number} id={`${prefix}-${source.number}`}>
              <summary>
                <span className="number">{source.number}</span> {source.file}, {source.location}
              </summary>
              <blockquote>{source.text}</blockquote>
            </details>
          ))}
        </section>
      )}
      {turn.error && (
        <p className="error" role="alert">
          {turn.error}
          {turn.answer && " Jawaban di atas belum lengkap."}
        </p>
      )}
    </div>
  );
}
