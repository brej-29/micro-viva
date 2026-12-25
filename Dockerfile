# The web app
FROM node:24-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web ./
RUN npm run build

# The server, which also serves the web app
FROM python:3.13-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY microviva ./microviva
RUN pip install --no-cache-dir . \
 && useradd --uid 10001 --no-create-home microviva \
 && mkdir /data && chown microviva /data
COPY --from=web /web/dist ./web

ENV HOST=0.0.0.0 PORT=8000 DB_PATH=/data/microviva.db WEB_DIST=/app/web PYTHONUNBUFFERED=1
USER microviva
VOLUME /data
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s \
  CMD ["python", "-c", "import os, urllib.request as u; u.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/api/health', timeout=4)"]
CMD ["microviva", "serve"]
