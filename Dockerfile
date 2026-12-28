# syntax=docker/dockerfile:1

FROM --platform=$BUILDPLATFORM node:24-alpine AS web
WORKDIR /src
COPY hids-web/package.json hids-web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY hids-web/ ./
# Même origine que l'API : ni CORS, ni adresse à configurer.
RUN VITE_API_BASE=/api npm run build

FROM python:3.12-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HIDS_HOST_ROOT=/host \
    HIDS_WEB_DIR=/app/web

COPY backend/requirements.txt ./
RUN pip install --no-cache-dir --no-compile -r requirements.txt

COPY backend/app ./app
RUN python -m app.agent.bundle hids-agent.pyz && python -m app.cli.bundle hids-cli.pyz
COPY --from=web /src/dist ./web
COPY --chmod=755 docker/hids /usr/local/bin/hids
# Le code appartient à root : le processus, lui, ne peut écrire que dans data et logs.
RUN groupadd --gid 10001 hids \
 && useradd --uid 10001 --gid hids --no-create-home --shell /usr/sbin/nologin hids \
 && mkdir -p data logs /host \
 && chown hids:hids data logs && chmod 750 data logs

VOLUME ["/app/data", "/app/logs"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s CMD ["hids", "health"]
ENTRYPOINT ["hids"]
CMD ["serve"]
