import {
  FileText,
  Folder,
  FolderPlus,
  LibraryBig,
  LoaderCircle,
  MessageSquareText,
  PanelLeft,
  WifiOff,
} from "lucide-react";
import { type FormEvent, useCallback, useEffect, useState } from "react";
import { ApiError, createTopic, getTopics, login, message, type Topic } from "./api";
import { Chat } from "./Chat";
import { Button } from "./components/button";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "./components/dialog";
import { Sheet, SheetContent, SheetTitle } from "./components/sheet";
import { Documents } from "./Documents";
import { MODELS } from "./models";

const processing = (topic: Topic) => topic.documents.some((doc) => /queued|running/.test(doc.state));

/** Warna penanda tetap sama untuk nama topik yang sama. */
const mark = (name: string) =>
  ([...name].reduce((hash, c) => Math.imul(hash ^ c.charCodeAt(0), 16777619), 2166136261) >>> 8) % 6;

function TopicIcon({ topic }: { topic: Topic }) {
  return (
    <span className="topic-mark shrink-0" data-mark={mark(topic.name)}>
      <Folder className="size-4" aria-hidden />
    </span>
  );
}

export function App() {
  const [topics, setTopics] = useState<Topic[] | null>(null);
  const [signedOut, setSignedOut] = useState(false);
  const [error, setError] = useState("");
  const [active, setActive] = useState("");
  const [menu, setMenu] = useState(false);
  const [creating, setCreating] = useState(false);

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

  const busy = topics?.some(processing);
  useEffect(() => {
    if (signedOut) return;
    refresh();
    const timer = setInterval(refresh, busy ? 2000 : 30000);
    return () => clearInterval(timer);
  }, [refresh, busy, signedOut]);

  if (signedOut) return <Login onDone={refresh} />;
  if (!topics)
    return (
      <main className="grid h-full place-items-center p-6 text-center">
        {error ? (
          <div className="grid max-w-sm justify-items-center gap-4">
            <WifiOff className="size-8 text-muted-foreground" aria-hidden />
            <p role="alert">{error}</p>
            <Button className="h-11 px-5" onClick={refresh}>
              Coba lagi
            </Button>
          </div>
        ) : (
          <p role="status" className="flex items-center gap-2 text-muted-foreground">
            <LoaderCircle className="size-4 animate-spin" aria-hidden /> Memuat topik…
          </p>
        )}
      </main>
    );

  const current = topics.find((topic) => topic.name === active)?.name ?? topics[0]?.name;
  const sidebar = (
    <Sidebar
      topics={topics}
      current={current}
      onChoose={(name) => {
        setActive(name);
        setMenu(false);
      }}
      onCreate={() => {
        setMenu(false);
        setCreating(true);
      }}
    />
  );
  const openMenu = (
    <Button variant="ghost" className="size-11 md:hidden" aria-label="Buka daftar topik" onClick={() => setMenu(true)}>
      <PanelLeft className="size-5" />
    </Button>
  );

  return (
    <div className="flex h-full">
      <div className="hidden w-66 shrink-0 bg-sidebar md:block">{sidebar}</div>
      <Sheet open={menu} onOpenChange={setMenu}>
        <SheetContent side="left" className="w-72 bg-sidebar">
          <SheetTitle className="sr-only">Daftar topik</SheetTitle>
          {sidebar}
        </SheetContent>
      </Sheet>
      <NewTopic
        open={creating}
        onOpenChange={setCreating}
        onCreated={async (name) => {
          await refresh();
          setActive(name);
        }}
      />
      <main className="flex min-w-0 flex-1 flex-col">
        {error && (
          <p className="flex items-center gap-2 bg-raised px-4 py-2.5 text-sm" role="alert">
            <WifiOff className="size-4 shrink-0 text-destructive" aria-hidden /> {error}
          </p>
        )}
        {topics.length === 0 && (
          <>
            <div className="p-2 md:hidden">{openMenu}</div>
            <div className="m-auto grid max-w-md justify-items-center gap-3 p-6 text-center">
              <FolderPlus className="size-9 text-primary" strokeWidth={1.5} aria-hidden />
              <h2 className="text-2xl font-semibold">Belum ada topik</h2>
              <p className="text-muted-foreground">
                Buat topik pertama, lalu upload dokumennya. Isi tiap topik selalu terpisah.
              </p>
              <Button className="mt-3 h-11 px-5" onClick={() => setCreating(true)}>
                Buat topik
              </Button>
            </div>
          </>
        )}
        {topics.map((topic) => (
          <Workspace
            key={topic.name}
            topic={topic}
            hidden={topic.name !== current}
            refresh={refresh}
            menuButton={openMenu}
          />
        ))}
      </main>
    </div>
  );
}

type SidebarProps = {
  topics: Topic[];
  current?: string;
  onChoose: (name: string) => void;
  onCreate: () => void;
};

function Sidebar({ topics, current, onChoose, onCreate }: SidebarProps) {
  return (
    <header className="flex h-full min-h-0 flex-col gap-1 p-3">
      <h1 className="flex h-11 items-center gap-2.5 px-2.5 font-semibold">
        <LibraryBig className="size-5 text-primary" aria-hidden /> Rak Dokumen
      </h1>
      <Button variant="ghost" className="h-11 justify-start gap-2.5 px-2.5 md:h-10" onClick={onCreate}>
        <FolderPlus /> Topik baru
      </Button>
      <nav aria-label="Topik" className="-mx-1 mt-3 min-h-0 flex-1 overflow-y-auto px-1 pb-2">
        {topics.map((topic) => (
          <Button
            key={topic.name}
            variant="ghost"
            className="mb-0.5 h-11 w-full justify-start gap-2.5 px-2.5 font-normal text-muted-foreground aria-[current]:bg-raised aria-[current]:font-medium aria-[current]:text-foreground md:h-10"
            aria-current={topic.name === current || undefined}
            onClick={() => onChoose(topic.name)}
          >
            <TopicIcon topic={topic} />
            <span className="min-w-0 truncate" title={topic.name}>
              {topic.name}
            </span>
            {processing(topic) && (
              <LoaderCircle className="ml-auto animate-spin" aria-label="Ada dokumen yang diproses" role="img" />
            )}
          </Button>
        ))}
      </nav>
    </header>
  );
}

type WorkspaceProps = { topic: Topic; hidden: boolean; refresh: () => Promise<void>; menuButton: React.ReactNode };

/** Tetap terpasang saat disembunyikan, supaya percakapan tiap topik tidak hilang atau tercampur. */
function Workspace({ topic, hidden, refresh, menuButton }: WorkspaceProps) {
  const ready = topic.documents.some((doc) => doc.state === "done");
  const [view, setView] = useState<"chat" | "documents">(ready ? "chat" : "documents");
  const tab = "h-9 gap-1.5 rounded-md px-3 text-muted-foreground aria-pressed:bg-muted aria-pressed:text-foreground";
  return (
    <section className="flex min-h-0 flex-1 flex-col" hidden={hidden} aria-label={`Topik ${topic.name}`}>
      <div className="flex h-15 shrink-0 items-center gap-2 px-2 md:px-5">
        {menuButton}
        <TopicIcon topic={topic} />
        <h2 className="min-w-0 flex-1 truncate font-semibold" title={topic.name}>
          {topic.name}
        </h2>
        <div className="flex shrink-0 rounded-lg bg-sidebar p-1">
          <Button variant="ghost" className={tab} aria-pressed={view === "chat"} onClick={() => setView("chat")}>
            <MessageSquareText className="max-sm:hidden" /> Chat
          </Button>
          <Button
            variant="ghost"
            className={tab}
            aria-pressed={view === "documents"}
            onClick={() => setView("documents")}
          >
            <FileText className="max-sm:hidden" /> Dokumen
            <span className="tabular-nums">{topic.documents.length}</span>
          </Button>
        </div>
      </div>
      <Chat topic={topic} ready={ready} hidden={view !== "chat"} onUpload={() => setView("documents")} />
      <Documents topic={topic} hidden={view !== "documents"} refresh={refresh} />
    </section>
  );
}

const field =
  "h-11 w-full rounded-lg border bg-background px-3 text-base outline-none placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/40";

type NewTopicProps = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onCreated: (name: string) => Promise<void>;
};

function NewTopic({ open, onOpenChange, onCreated }: NewTopicProps) {
  const [name, setName] = useState("");
  const [model, setModel] = useState(Object.keys(MODELS)[0]);
  const [error, setError] = useState("");

  async function submit(event: FormEvent) {
    event.preventDefault();
    try {
      await createTopic(name, model);
      setName("");
      setError("");
      onOpenChange(false);
      await onCreated(name);
    } catch (problem) {
      setError(message(problem));
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] gap-0 overflow-y-auto p-6">
        <DialogTitle className="text-lg font-semibold">Topik baru</DialogTitle>
        <DialogDescription className="mt-2">Isi topik ini tidak tercampur dengan topik lain.</DialogDescription>
        <form onSubmit={submit} className="mt-5">
          <label htmlFor="topic-name" className="mb-2 block font-medium">
            Nama topik
          </label>
          <input
            id="topic-name"
            className={field}
            value={name}
            onChange={(event) => setName(event.target.value.toLowerCase().replaceAll(" ", "-"))}
            maxLength={40}
            required
            autoComplete="off"
            placeholder="resep-ibu"
            aria-describedby="topic-error"
          />
          <fieldset className="mt-5">
            <legend className="font-medium">Model pencarian</legend>
            <p className="mt-1 mb-2 text-muted-foreground">Tidak bisa diganti setelah topik dibuat.</p>
            <div className="divide-y rounded-lg border">
              {Object.entries(MODELS).map(([key, { name, note }]) => (
                <label key={key} className="flex cursor-pointer gap-3 px-3 py-2.5 hover:bg-muted/50">
                  <input
                    type="radio"
                    name="model"
                    value={key}
                    checked={model === key}
                    onChange={() => setModel(key)}
                    className="mt-0.5 size-4 shrink-0 accent-primary"
                  />
                  <span>
                    <span className="block font-medium">{name}</span>
                    <span className="block text-muted-foreground">{note}</span>
                  </span>
                </label>
              ))}
            </div>
          </fieldset>
          <p id="topic-error" className="mt-2 text-destructive empty:hidden" role="alert">
            {error}
          </p>
          <Button type="submit" className="mt-5 h-11 w-full">
            Buat topik
          </Button>
        </form>
      </DialogContent>
    </Dialog>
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
    <main className="grid h-full place-items-center p-6">
      <form onSubmit={submit} className="w-full max-w-80">
        <LibraryBig className="mb-5 size-9 text-primary" strokeWidth={1.5} aria-hidden />
        <h1 className="text-2xl font-semibold">Rak Dokumen</h1>
        <p className="mt-1.5 mb-7 text-muted-foreground">Masuk untuk membuka topik dan dokumen Anda.</p>
        <label htmlFor="password" className="mb-2 block text-sm font-medium">
          Password
        </label>
        <input
          id="password"
          type="password"
          className={field}
          autoComplete="current-password"
          autoFocus
          required
          value={password}
          onChange={(event) => setPassword(event.target.value)}
          aria-describedby="login-error"
        />
        <p id="login-error" className="mt-2 text-sm text-destructive empty:hidden" role="alert">
          {error}
        </p>
        <Button type="submit" className="mt-5 h-11 w-full" disabled={sending}>
          {sending ? "Memeriksa…" : "Masuk"}
        </Button>
      </form>
    </main>
  );
}
