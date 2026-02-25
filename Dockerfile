FROM python:3.12-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.10.11 /uv /bin/uv

WORKDIR /app
ENV PATH=/app/.venv/bin:$PATH PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HF_HOME=/models HOME=/tmp
COPY pyproject.toml uv.lock ./
# Unduhan disimpan di cache build, dan ditunggu lebih lama, karena jaringan Raspberry Pi kadang tersendat.
RUN --mount=type=cache,target=/unduhan UV_CACHE_DIR=/unduhan/uv UV_LINK_MODE=copy UV_HTTP_TIMEOUT=300 \
    uv sync --locked --no-dev

COPY rag rag
# Unduh model saat build, dengan jalur yang sama seperti saat dipakai. Setelah itu selalu offline.
# Cache build mencegah unduhan 500 MB diulang setiap kali rag/ berubah.
RUN --mount=type=cache,target=/unduhan HF_HOME=/unduhan/hf python -c "from pathlib import Path; \
from PIL import Image; from rag import ingest; \
Image.new('RGB', (850, 1100), 'white').save('/tmp/kosong.pdf'); \
ingest.convert(Path('/tmp/kosong.pdf'), scan=True); ingest.chunker()" \
    && cp -r /unduhan/hf /models && chmod -R a+rX /models && rm /tmp/kosong.pdf
ENV HF_HUB_OFFLINE=1
COPY web/dist web/dist

USER 1000:1000
