FROM node:24-alpine AS web
WORKDIR /web
RUN npm install -g pnpm@11.15.1
COPY frontend/package.json frontend/pnpm-*.yaml ./
RUN --mount=type=cache,id=pnpm,target=/root/.local/share/pnpm/store pnpm install --frozen-lockfile
COPY frontend/index.html frontend/tsconfig.json frontend/vite.config.ts ./
COPY frontend/src/ src/
COPY frontend/public/ public/
RUN pnpm build

FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.11.31 /uv /bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,id=uv,target=/root/.cache/uv uv sync --locked --no-dev && mkdir /data && chown 10001:10001 /data
COPY backend/ backend/
COPY --from=web /web/dist/ /app/static/
ENV TW_DATABASE=/data/tasks.sqlite3 TW_STATIC=/app/static PYTHONDONTWRITEBYTECODE=1
USER 10001:10001
CMD [".venv/bin/uvicorn", "backend.app.api:app", "--host", "0.0.0.0", "--port", "8000"]
