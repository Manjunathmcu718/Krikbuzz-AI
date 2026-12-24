FROM node:22-alpine AS frontend
WORKDIR /build/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app

COPY backend/requirements.txt ./backend/requirements.txt
RUN python -m pip install --no-cache-dir -r backend/requirements.txt
RUN useradd --uid 10001 --user-group --create-home krikbuzz

COPY backend/ ./backend/
COPY --from=frontend /build/frontend/dist/ ./frontend/dist/
USER krikbuzz

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; port = os.getenv('PORT') or '8000'; urllib.request.urlopen('http://127.0.0.1:' + port + '/api/health', timeout=3).close()"]

# One worker owns the simulator, WebSocket viewers and in-memory rate limits.
# Only expose this port through a trusted proxy that replaces forwarded headers.
CMD ["/bin/sh", "-c", "exec python -m uvicorn app.main:app --app-dir backend --host 0.0.0.0 --port \"${PORT:-8000}\" --workers 1 --proxy-headers --forwarded-allow-ips=\"*\""]
