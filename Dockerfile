FROM node:24-alpine AS frontend
WORKDIR /build
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY index.html tsconfig.json vite.config.ts ./
COPY public public
COPY src src
RUN npm run build

FROM python:3.12-slim AS dependencies
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt && python -c "import zoneinfo; zoneinfo.ZoneInfo('America/La_Paz')"

FROM dependencies
COPY backend backend
COPY --from=frontend /build/dist dist
ARG REVISION
LABEL org.opencontainers.image.source="https://github.com/QuantumCode2000/orvia-deskathon" \
      org.opencontainers.image.revision="${REVISION}"
USER 10001:10001
EXPOSE 8077
HEALTHCHECK --interval=20s --timeout=5s --start-period=15s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8077/api/health',timeout=3).read()"]
CMD ["python","-m","uvicorn","backend.demo:app","--host","0.0.0.0","--port","8077","--workers","1","--no-proxy-headers","--no-access-log","--limit-concurrency","80"]
