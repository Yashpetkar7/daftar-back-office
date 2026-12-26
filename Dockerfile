# One-container public demo: the API and the web app in one image, on one port.
# Build:  docker build -t daftar-demo .
# Run:    docker run -p 3000:3000 daftar-demo      then open http://localhost:3000
# Nothing here holds a key or personal data. Demo mode is on: workspaces are deleted after an hour.

# 1. Web app, built as a self-contained server that sends /api/* to the API inside the container.
FROM node:22-bookworm-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json* ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
ENV DAFTAR_STANDALONE=1 DAFTAR_API_INTERNAL=http://127.0.0.1:8000 NEXT_PUBLIC_API_URL="" NEXT_TELEMETRY_DISABLED=1
RUN npm run build

# 2. Python API, synthetic demo data made at build time so the first visit is fast.
FROM python:3.12-slim-bookworm
COPY --from=web /usr/local/bin/node /usr/local/bin/node
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ backend/
COPY packs/ packs/
COPY evals/ evals/
COPY scripts/serve_demo.sh scripts/serve_demo.sh
RUN cd backend && python -m daftar.gen
COPY --from=web /web/.next/standalone/ web/
COPY --from=web /web/.next/static/ web/.next/static/

ENV DAFTAR_DEMO_MODE=1 DAFTAR_TRUST_PROXY_HOPS=2 PORT=3000 PYTHONUNBUFFERED=1 NEXT_TELEMETRY_DISABLED=1
RUN useradd --create-home daftar && chown -R daftar /app
USER daftar
EXPOSE 3000
CMD ["sh", "scripts/serve_demo.sh"]
