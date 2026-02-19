import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { ApiError, createTopic, getTopics, login, message, type Topic } from "./api";
import { Chat } from "./Chat";
import { Documents } from "./Documents";

const FOLDERS = 6;

/** Warna map tetap sama untuk nama topik yang sama. */
const folder = (name: string) =>
  ([...name].reduce((hash, c) => Math.imul(hash ^ c.charCodeAt(0), 16777619), 2166136261) >>> 8) % FOLDERS;

export function App() {
  const [topics, setTopics] = useState<Topic[] | null>(null);
  const [signedOut, setSignedOut] = useState(false);
  const [error, setError] = useState("");
  const [active, setActive] = useState("");

  const refresh = useCallback(async () => {
    try {
      setTopics(await getTopics());
      setSignedOut(false);
      setError("");
    } catch (problem) {
      if (problem instanceof ApiError && problem.status === 401) setSignedOut(true);
      else setError(message(problem));
    }
  }, []);

  const busy = topics?.some((topic) => topic.documents.some((doc) => /queued|running/.test(doc.state)));
  useEffect(() => {
    if (signedOut) return;
    refresh();
    const timer = setInterval(refresh, busy ? 2000 : 30000);
    return () => clearInterval(timer);
  }, [refresh, busy, signedOut]);

  // Di ponsel, daftar topik digeser ke samping.
  const nav = useRef<HTMLElement>(null);
  useEffect(() => {
    nav.current?.querySelector("[aria-current]")?.scrollIntoView({ inline: "nearest" });
  }, [active]);

  if (signedOut) return <Login onDone={refresh} />;
  if (!topics)
    return (
      <main className="notice">
        {error ? (
          <>
            <p role="alert">{error}</p>
            <button onClick={refresh}>Coba lagi</button>
          </>
        ) : (
          <p role="status">Memuat topik…</p>
        )}
      </main>
    );

  const current = topics.find((topic) => topic.name === active)?.name ?? topics[0]?.name;
  return (
    <div className="desk">
      <header className="rack">
        <h1>Rak Dokumen</h1>
        <nav aria-label="Topik" ref={nav}>
          {topics.map(({ name }) => (
            <button
              key={name}
              className="tab"
              data-folder={folder(name)}
              aria-current={name === current || undefined}
              onClick={() => setActive(name)}
            >
              {name}
            </button>
          ))}
        </nav>
        <NewTopic
          first={topics.length === 0}
          onCreated={async (name) => {
            await refresh();
            setActive(name);
          }}
        />
      </header>
      <main>
        {error && (
          <p className="offline" role="alert">
            {error}
          </p>
        )}
        {topics.length === 0 && (
          <div className="notice">
            <h2>Belum ada topik</h2>
            <p>Beri nama topik pertama, lalu upload dokumennya. Isi tiap topik selalu terpisah.</p>
          </div>
        )}
        {topics.map((topic) => (
          <Workspace key={topic.name} topic={topic} hidden={topic.name !== current} refresh={refresh} />
        ))}
      </main>
    </div>
  );
}

/** Tetap terpasang saat disembunyikan, supaya percakapan tiap topik tidak hilang atau tercampur. */
function Workspace({ topic, hidden, refresh }: { topic: Topic; hidden: boolean; refresh: () => Promise<void> }) {
  const ready = topic.documents.some((doc) => doc.state === "done");
  const [view, setView] = useState<"chat" | "documents">(ready ? "chat" : "documents");
  return (
    <section className="folder" data-folder={folder(topic.name)} hidden={hidden} aria-label={`Topik ${topic.name}`}>
      <div className="folder-head">
        <h2>{topic.name}</h2>
        <div className="views">
          <button aria-pressed={view === "chat"} onClick={() => setView("chat")}>
            Chat
          </button>
          <button aria-pressed={view === "documents"} onClick={() => setView("documents")}>
            Dokumen ({topic.documents.length})
          </button>
        </div>
      </div>
      <Chat topic={topic.name} ready={ready} hidden={view !== "chat"} onUpload={() => setView("documents")} />
      <Documents topic={topic} hidden={view !== "documents"} refresh={refresh} />
    </section>
  );
}

function NewTopic({ first, onCreated }: { first: boolean; onCreated: (name: string) => Promise<void> }) {
  const [open, setOpen] = useState(first);
  const [name, setName] = useState("");
  const [error, setError] = useState("");

  async function submit(event: FormEvent) {
    event.preventDefault();
    try {
      await createTopic(name);
      setName("");
      setError("");
      setOpen(false);
      await onCreated(name);
    } catch (problem) {
      setError(message(problem));
    }
  }

  return (
    <details className="new-topic" open={open} onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>Topik baru</summary>
      <form className="row" onSubmit={submit}>
        <input
          id="topic-name"
          value={name}
          onChange={(event) => setName(event.target.value.toLowerCase().replaceAll(" ", "-"))}
          maxLength={40}
          required
          autoComplete="off"
          aria-label="Nama topik"
          placeholder="resep-ibu"
          aria-describedby="topic-error"
        />
        <button>Buat</button>
      </form>
      <p id="topic-error" className="error" role="alert">
        {error}
      </p>
    </details>
  );
}

function Login({ onDone }: { onDone: () => Promise<void> }) {
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [sending, setSending] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setSending(true);
    try {
      await login(password);
      await onDone();
    } catch (problem) {
      setError(message(problem));
      setSending(false);
    }
  }

  return (
    <main className="login">
      <form onSubmit={submit}>
        <h1>Rak Dokumen</h1>
        <label htmlFor="password">Password</label>
        <input
          id="password"
          type="password"
          autoComplete="current-password"
          autoFocus
          required
          value={password}
          onChange={(event) => setPassword(event.target.value)}
          aria-describedby="login-error"
        />
        <p id="login-error" className="error" role="alert">
          {error}
        </p>
        <button disabled={sending}>{sending ? "Memeriksa…" : "Masuk"}</button>
      </form>
    </main>
  );
}
