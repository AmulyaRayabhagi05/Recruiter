# One image for every environment (mock / staging / production): behaviour is set by
# env vars only. Slim base, no PyTorch: embeddings use ONNX (fastembed).

# Stage 1: build the UI (web/) to static files. Node stays in this stage only, so the
# image that runs has no Node and the UI adds just its built files (~0.3 MB).
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web ./
RUN npm run build

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=7860

# Hugging Face Spaces runs containers as uid 1000; use the same user everywhere.
RUN useradd --create-home --uid 1000 appuser
WORKDIR /home/appuser/app

# Dependencies first so code-only changes reuse this cached layer.
COPY pyproject.toml ./
RUN python -c "import tomllib; print('\n'.join(tomllib.load(open('pyproject.toml','rb'))['project']['dependencies']))" > requirements.txt \
    && pip install -r requirements.txt

COPY app ./app
# Served at / by app/api/web_router.py (WEB_DIR defaults to web/dist).
COPY --from=web /web/dist ./web/dist
# Writable data dir for the local file store (FILE_STORE=local); the rest of the app stays
# read-only to the runtime user.
RUN mkdir -p data models && chown appuser:appuser data models
USER appuser

# The embedding model (~130 MB) is baked in: free hosts sleep and wake often, and
# downloading it on every wake-up added seconds to the first search.
ENV FASTEMBED_CACHE_PATH=/home/appuser/app/models
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-en-v1.5')"

# Public demo only: the synthetic resumes' PDFs, unpacked at build time (Render passes its
# environment variables as build args). Unpacking 11,000 files on a free host's slice of
# a CPU took ~4 minutes per start; the start command below still fetches them if missing.
ARG DEMO_FILES_URL=""
ARG FILE_STORE_DIR="data/files"
RUN if [ -n "$DEMO_FILES_URL" ]; then \
        mkdir -p "$FILE_STORE_DIR" && python -c "import os,urllib.request; urllib.request.urlretrieve(os.environ['DEMO_FILES_URL'], '/tmp/files.tgz')" \
        && tar -xzf /tmp/files.tgz -C "$FILE_STORE_DIR" && rm /tmp/files.tgz; \
    fi

EXPOSE 7860
HEALTHCHECK --interval=30s --timeout=3s --start-period=20s \
    CMD python -c "import os,urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/api/v1/health', timeout=2)"

# Shell form so ${PORT} expands (HF Spaces uses 7860; other hosts may set PORT).
# DEMO_FILES_URL (public demo only): a .tar.gz of PDFs unpacked into FILE_STORE_DIR on start,
# because a free host's disk is empty after every restart.
CMD if [ -n "$DEMO_FILES_URL" ] && [ ! -d "${FILE_STORE_DIR:-data/local/files}/resumes" ]; then \
        mkdir -p "${FILE_STORE_DIR:-data/local/files}" && python -c "import os,urllib.request; urllib.request.urlretrieve(os.environ['DEMO_FILES_URL'], '/tmp/files.tgz')" \
        && tar -xzf /tmp/files.tgz -C "${FILE_STORE_DIR:-data/local/files}" && rm /tmp/files.tgz; \
    fi; \
    exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --no-access-log
