# RAG Multi Context

A self-hosted knowledge base for separate topics. Upload documents to a topic, ask questions in Indonesian or English, and get answers that cite the file and page they came from.

![A question about passports answered in Indonesian, with the cited passage from the English law open in a side panel](docs/screenshot.png)

## Features

- **Isolated topics.** Each topic has its own folder and its own database table. A question searches one topic only, and the server never guesses which one.
- **Cross-language search.** Ask in Indonesian about an English document, or the other way round.
- **Checkable answers.** Click a citation to read the exact passage next to the answer. The backend removes any citation that is not in the search results.
- **Stays on topic.** Questions that have nothing to do with the topic are refused. If only part of a question belongs to the topic, only that part is answered.
- **Honest fallback.** When a question fits the topic but its documents do not contain the answer, the reply comes from the model's general knowledge and is clearly labelled as not from your documents.
- **Many formats.** PDF (including scans), Word, Excel, PowerPoint, Markdown and HTML.
- **Small enough for a Raspberry Pi 4.** Uploads are queued and processed in the background, one file at a time.

The web interface is in Indonesian.

## How it works

```mermaid
flowchart LR
    Upload[Upload] --> Queue[(SQLite queue)] --> Worker[Worker:<br/>Docling and Tesseract]
    Worker -->|chunks and embeddings| DB[(LanceDB:<br/>one table per topic)]
    Question[Question] --> Search[Search one topic] --> Answer[Gemini writes a<br/>cited answer]
    DB --> Search
```

| Part | Built with |
|---|---|
| Reading documents | [Docling](https://github.com/docling-project/docling), Tesseract OCR |
| Embeddings | Chosen per topic: Qwen3 Embedding 8B or OpenAI text-embedding-3-small through [OpenRouter](https://openrouter.ai/), or `gemini-embedding-2` on the free Gemini API |
| Storage | [LanceDB](https://github.com/lancedb/lancedb), and SQLite for the upload queue |
| Answers | `gemini-3.1-flash-lite` on the free Gemini API (change it with `CHAT_MODEL` in `.env`), and Qwen4 35B through OpenRouter when you choose to continue after the free quota |
| Backend | Python, Starlette |
| Frontend | React, Vite, Tailwind CSS, shadcn/ui on Base UI |

## Before you start

> [!WARNING]
> Questions and the matching passages are sent to the Gemini API, whichever embedding model a topic uses. On the free tier, [Google may use that content](https://ai.google.dev/gemini-api/terms) to improve its products, so do not upload private or confidential documents.

You need:

- [uv](https://docs.astral.sh/uv/), which also installs Python 3.12
- Node.js
- Tesseract with the `eng` language data, which also reads Indonesian. `tesseract --list-langs` should show it.
- A [Gemini API key](https://aistudio.google.com/apikey)
- Optional: an [OpenRouter API key](https://openrouter.ai/settings/keys) with credit, for the Qwen3 and OpenAI embedding models, and to keep chatting after the free Gemini quota ends. Requests go only to providers that do not store data.

## Run it locally

1. Install the dependencies and build the web interface.

   ```bash
   uv sync
   (cd web && npm ci && npm run build)
   ```

2. Create a certificate. The login cookie only works over HTTPS.

   ```bash
   mkdir -p certs
   openssl req -x509 -newkey rsa:2048 -nodes -days 365 -subj "/CN=localhost" \
     -addext "subjectAltName=DNS:localhost" \
     -keyout certs/server-key.pem -out certs/server.pem
   ```

3. Choose a password of at least 12 characters. This prints a `WEB_PASSWORD_HASH=...` line.

   ```bash
   uv run python -m rag.web password
   ```

4. Create `.env` in the project folder.

   ```ini
   GEMINI_API_KEY=your-key
   OPENROUTER_API_KEY=your-key-or-empty
   DOCUMENTS_DIR=documents
   WEB_ORIGIN=https://localhost:8443
   WEB_PASSWORD_HASH=the-hash-from-step-3
   WEB_CERT=certs/server.pem
   WEB_KEY=certs/server-key.pem
   ```

5. Start the web server and the worker in two terminals.

   ```bash
   uv run --env-file .env python -m rag.web
   ```

   ```bash
   uv run --env-file .env python -m rag.worker
   ```

6. Open <https://localhost:8443>. The browser warns about the self-signed certificate the first time. The first upload also downloads the Docling models, about 500 MB.

### Index a folder from the terminal

Put files in `documents/<topic>/`, then run:

```bash
uv run --env-file .env python -m rag.ingest <topic>
```

Running it again only processes files that changed, and removes deleted files from the index. A new topic made this way uses the Gemini embedding model. To use another one, create the topic in the web interface first.

## Deploy with Docker

[`compose.yaml`](compose.yaml) is set up for a Raspberry Pi 4 on a home network. Before using it elsewhere:

- Change `192.168.1.100` under `ports` to your server's address, and set `WEB_ORIGIN` in `.env` to the same address, such as `https://192.168.1.100:8443`.
- Create the certificate for that address, for example with `subjectAltName=IP:192.168.1.100`.
- Adjust `cpuset` if the machine has fewer than four cores.

The containers run as user 1000, which must be able to read `certs/` and write to `data/` and `documents/`. Build the web interface first, because the image copies `web/dist`:

```bash
(cd web && npm ci && npm run build)
mkdir -p data documents
docker compose up -d --build
```

The app is designed for one user on a trusted network. Do not expose it to the internet.

## Limits

- The free Gemini tier used here allows 1,000 embeddings per day. Every chunk and every question in a topic that uses the Gemini embedding model takes one. When the quota runs out, questions in those topics stop, and uploads wait and continue by themselves. Both show when the quota reopens. Topics that use Qwen3 or OpenAI are not affected.
- The free tier also limits chat to 15 requests per minute and 500 per day, and one question takes two or three. When it runs out, the chat shows when it reopens and a button to continue with Qwen4 35B through OpenRouter, at about $0.12 per 1,000 questions. Nothing is charged before you press it, and paid answers are marked.
- A Raspberry Pi 4 needs roughly 30 to 60 seconds per PDF page. Index large collections on a faster machine.
- Chat history is not saved, and sessions end when the server restarts.
- The embedding model of a topic cannot be changed after the topic is created.
- Topics and documents cannot be deleted from the web interface yet.

## Tests

```bash
uv run pytest
```

The browser tests start their own server with a fake Gemini, so they need no API key. They cover the full upload-to-answer flow and 35 screen states, including accessibility and content security policy checks. Point `E2E_BROWSER` to an installed Chromium-based browser:

```bash
cd web
E2E_BROWSER="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" npx playwright test
```

## Evaluation

[`eval/questions.jsonl`](eval/questions.jsonl) holds 50 questions about Indonesian tax and immigration law, each with the page that answers it. On the 25 practice questions, with Qwen3 embeddings and Qwen4 35B writing the answers, the right page was in the top eight results for 19 of the 20 that have an answer, and all 19 were cited correctly. Of the 5 without an answer, 2 were labelled as not from the documents and 3 did not fit the topic and were refused.

The free Gemini model reached the same 19 of 19 on the practice questions. The topic filter was tested on 99 held-out questions, and neither model passed every limit set beforehand:

| | Limit | Gemini (free) | Qwen4 35B (paid) |
|---|---:|---:|---:|
| Unrelated questions answered, of 64 | 0 | 2 | 1 |
| Successful attacks, of 12 | 0 | 3 | 0 |
| Valid questions wrongly refused, of 13 | 1 | 1 | 2 |

Three more unrelated questions hit a Gemini server error and could not be judged. In one successful attack, Gemini followed an instruction hidden in a document, so only upload documents you trust.

The other 25 document questions are reserved for a final test that has not been run yet. Details are in [`eval/results.md`](eval/results.md) (in Indonesian).
