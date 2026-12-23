# Public mode only (ADR-0025): the API on loopback and the web server, non-root, no model, no key.
# Base images are pinned by digest; packages come from the two lock files.
FROM ghcr.io/astral-sh/uv:0.9.0@sha256:8f926a80debadba6f18442030df316c0e2b28d6af62d1292fb44b1c874173dc0 AS uv

FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2 AS python-build
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --group build --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev --no-editable --group build --no-build-isolation

FROM node:24-bookworm-slim@sha256:57701ab7c5e907b8a28c043c4ae5dad66156fc2016bc05602f07d688cf2c0202 AS web-build
WORKDIR /app/web
ENV NEXT_TELEMETRY_DISABLED=1 COREPACK_ENABLE_DOWNLOAD_PROMPT=0
RUN corepack enable
COPY web/package.json web/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY web/next.config.ts web/tsconfig.json web/postcss.config.mjs ./
COPY web/scripts ./scripts
COPY web/src ./src
RUN pnpm build && rm -rf .next/cache && CI=true pnpm prune --prod

FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2
COPY --from=web-build /usr/local/bin/node /usr/local/bin/node
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin app
WORKDIR /app
COPY --from=python-build /app/.venv ./.venv
COPY --from=web-build /app/web ./web
ENV PATH=/app/.venv/bin:/usr/local/bin:/usr/bin:/bin \
    FAIRRENT_MODE=public \
    FAIRRENT_DB_SSLROOTCERT=/etc/ssl/certs/ca-certificates.crt \
    NEXT_TELEMETRY_DISABLED=1 \
    PYTHONDONTWRITEBYTECODE=1
USER app
EXPOSE 8080
CMD ["python", "-m", "fairrent.supervise"]
