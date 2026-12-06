FROM python:3.12-slim

# poppler-utils: pdftotext and pdfinfo for the PDF extractor (MOD-03.2)
RUN apt-get update && apt-get install -y --no-install-recommends poppler-utils \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir uv==0.11.32

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/app/.venv \
    PATH=/app/.venv/bin:$PATH TIKTOKEN_CACHE_DIR=/app/tiktoken_cache
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY docstore ./docstore
COPY schema ./schema
COPY rules ./rules
RUN uv sync --frozen --no-dev
# Bake the tokenizer file into the image; the VM fetches it from openaipublic.blob.core.windows.net.
ARG TIKTOKEN_PREFETCH=1
RUN if [ "$TIKTOKEN_PREFETCH" = "1" ]; then \
      python -c "import tiktoken; tiktoken.get_encoding('cl100k_base')"; fi

RUN useradd --system --uid 10001 docstore
USER docstore
ENTRYPOINT ["docstore"]
