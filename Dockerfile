FROM node:22-bookworm-slim AS frontend
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN VITE_API_URL=/api npm run build && npm prune --omit=dev

FROM python:3.12-slim-bookworm
RUN apt-get update \
    && apt-get install -y --no-install-recommends nginx poppler-utils tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN pip install --no-cache-dir uv \
    && uv sync --frozen --no-dev --no-install-project --no-cache

COPY --from=frontend /usr/local/bin/node /usr/local/bin/node
COPY --from=frontend /frontend/build ./frontend/build
COPY --from=frontend /frontend/node_modules ./frontend/node_modules
COPY --from=frontend /frontend/package.json ./frontend/package.json
COPY alembic.ini ./
COPY backend ./backend
COPY docker ./docker

RUN useradd --system --uid 10001 --user-group lss \
    && mkdir /data \
    && chown lss:lss /data

ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    LIBRE_STAGE_DATA_ROOT=/data \
    DATABASE_URL=sqlite:////data/db/app.db \
    ORIGIN=http://localhost:8080

USER lss
VOLUME /data
EXPOSE 8080
HEALTHCHECK CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/health', timeout=5)"]
CMD ["bash", "/app/docker/entrypoint.sh"]
