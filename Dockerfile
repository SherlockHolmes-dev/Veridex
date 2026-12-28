# Multi-stage build for Veridex API + Worker serving built React app on one origin
FROM node:22-alpine AS web-build
WORKDIR /app/web
COPY web/package.json web/package-lock.json* ./
RUN npm ci || npm install
COPY web/ ./
RUN npm run build

FROM python:3.12-slim AS runtime
WORKDIR /app

# System libraries for WeasyPrint PDF rendering
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpango-1.0-0 libpangoft2-1.0-0 libgdk-pixbuf-2.0-0 \
    libcairo2 libffi-dev shared-mime-info fonts-liberation \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    VERIDEX_WEB_DIST=/app/web/dist

COPY api/pyproject.toml api/requirements.txt ./api/
RUN pip install --no-cache-dir -r api/requirements.txt

COPY api/src ./api/src
COPY samples ./samples
COPY validation ./validation
COPY --from=web-build /app/web/dist /app/web/dist

RUN useradd --create-home --shell /bin/bash veridex \
    && mkdir -p /app/data/storage /app/data/mailbox \
    && chown -R veridex:veridex /app

USER veridex
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"

# Run API (override CMD to `python -m veridex_api.worker` for worker process)
CMD ["uvicorn", "veridex_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
