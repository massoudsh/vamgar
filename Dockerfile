# syntax=docker/dockerfile:1

FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Install dependencies first so application edits reuse the cached layer.
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt gunicorn

COPY src ./src
COPY frontend ./frontend

# SQLite lives outside the image so the decision history survives restarts.
ENV VAMGAR_DB_PATH=/data/vamgar.db
RUN mkdir -p /data \
    && useradd --create-home --uid 10001 vamgar \
    && chown -R vamgar:vamgar /app /data

USER vamgar

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"

# Single worker by default: the SQLite write path assumes one writer process.
CMD ["gunicorn", "src.vamgar.main:app", \
     "--worker-class", "uvicorn.workers.UvicornWorker", \
     "--workers", "1", \
     "--bind", "0.0.0.0:8000", \
     "--access-logfile", "-", \
     "--error-logfile", "-"]
