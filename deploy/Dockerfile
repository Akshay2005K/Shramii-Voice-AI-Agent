FROM node:22-bookworm-slim AS frontend
WORKDIR /app
COPY web/package*.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM caddy:2-alpine AS gateway
COPY --from=frontend /app/dist/ /srv/
COPY deploy/Caddyfile /etc/caddy/Caddyfile

FROM python:3.11-slim AS api
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 SHRAMII_ENV=production SHRAMII_STORAGE=database
WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt && useradd --create-home operator
COPY backend/ backend/
USER operator
CMD ["python","-m","uvicorn","backend.main:app","--host","0.0.0.0","--port","8000","--workers","1","--no-access-log"]
