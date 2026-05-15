# Multi-stage build keeps the final image small, which matters for Cloud Run
# cold-start latency. The slim variant is a good balance of size and
# compatibility (alpine often breaks pip-installed wheels that need glibc).

FROM python:3.12-slim AS builder

WORKDIR /build

# Install build deps separately so pip caching is effective.
COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip wheel \
 && pip wheel --no-cache-dir --wheel-dir /wheels -r requirements.txt


FROM python:3.12-slim AS runtime

# PYTHONUNBUFFERED ensures stdout/stderr flush immediately so Cloud Logging
# captures logs in real time, including from crashing processes.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY --from=builder /wheels /wheels
COPY requirements.txt .
RUN pip install --no-cache-dir --no-index --find-links=/wheels -r requirements.txt \
 && rm -rf /wheels

COPY app ./app

# Cloud Run injects PORT; default to 8080 locally.
ENV PORT=8080
EXPOSE 8080

# Use uvicorn directly. For higher concurrency on Cloud Run, you can also run
# gunicorn with uvicorn workers, but for an async-first FastAPI app a single
# uvicorn process per container is usually fine — Cloud Run handles horizontal
# scaling.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
