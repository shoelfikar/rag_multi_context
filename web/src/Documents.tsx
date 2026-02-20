import { useRef, useState } from "react";
import { type Doc, message, type Topic, upload } from "./api";

const TYPES = ".pdf,.docx,.xlsx,.pptx,.md,.html";

export function Documents({ topic, hidden, refresh }: { topic: Topic; hidden: boolean; refresh: () => Promise<void> }) {
  const [chosen, setChosen] = useState<File[]>([]);
  const [sending, setSending] = useState("");
  const [errors, setErrors] = useState<string[]>([]);
  const input = useRef<HTMLInputElement>(null);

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

  return (
    <div className="documents" hidden={hidden}>
      <div className="paper upload">
        <label htmlFor={`file-${topic.name}`}>Tambah dokumen ke {topic.name}</label>
        <p className="hint">
          PDF, Word, Excel, PowerPoint, Markdown, atau HTML. Maksimal 100 MB per file. PDF diproses sekitar 1 menit per
          halaman, dan halaman ini boleh ditutup sambil menunggu.
        </p>
        <input
          ref={input}
          id={`file-${topic.name}`}
          type="file"
          multiple
          accept={TYPES}
          disabled={!!sending}
          onChange={(event) => {
            setChosen([...event.target.files!]);
            setErrors([]);
          }}
        />
        <p className="warning">
          <strong>Jangan upload dokumen pribadi atau rahasia.</strong> Isi dokumen dan pertanyaan dikirim ke Gemini
          gratis, dan Google boleh memakainya.
        </p>
        {chosen.length > 0 && (
          <div className="row">
            <button className="primary" onClick={send} disabled={!!sending}>
              {sending ? `Mengirim ${sending}…` : `Upload ${chosen.length} dokumen`}
            </button>
            {!sending && <button onClick={clear}>Batal</button>}
          </div>
        )}
        {errors.length > 0 && (
          <ul className="error" role="alert">
            {errors.map((error) => (
              <li key={error}>{error}</li>
            ))}
          </ul>
        )}
      </div>
      {topic.documents.length === 0 ? (
        <p className="empty">Map ini masih kosong. Upload dokumen pertama untuk mulai bertanya.</p>
      ) : (
        <ul className="files" aria-label={`Dokumen ${topic.name}`}>
          {topic.documents.map((doc) => (
            <li key={doc.file} data-state={doc.state}>
              <span className="file-name">{doc.file}</span>
              <Status doc={doc} />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Status({ doc }: { doc: Doc }) {
  switch (doc.state) {
    case "done":
      return <span>Siap ditanya</span>;
    case "queued":
      return <span>{doc.detail || "Menunggu giliran"}</span>;
    case "failed":
      return <span className="error">Gagal: {doc.detail.replace(/\.$/, "")}. Perbaiki filenya, lalu upload lagi.</span>;
    case "missing":
      return <span>Belum diproses. Jalankan ingest topik ini di terminal.</span>;
    case "running":
      return (
        <span className="running">
          {doc.detail || "Memulai"}
          {doc.total > 0 && ` ${doc.done} dari ${doc.total}`}
          <progress aria-label={`Kemajuan ${doc.file}`} max={doc.total || 1} value={doc.done} />
        </span>
      );
  }
}
