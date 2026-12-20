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
RUN mkdir -p data && chown appuser:appuser data
USER appuser

EXPOSE 7860
HEALTHCHECK --interval=30s --timeout=3s --start-period=20s \
    CMD python -c "import os,urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/api/v1/health', timeout=2)"

# Shell form so ${PORT} expands (HF Spaces uses 7860; other hosts may set PORT).
CMD uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --no-access-log
