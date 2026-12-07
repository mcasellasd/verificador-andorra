# syntax=docker/dockerfile:1

# --- Stage 1: Build Next.js standalone frontend ---
FROM node:22-bookworm-slim AS frontend-builder

WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci

COPY frontend/ ./
ENV NEXT_DIST_DIR=.next
ENV NEXT_TELEMETRY_DISABLED=1
ENV BACKEND_INTERNAL_URL=http://127.0.0.1:8000
RUN npm run build

# --- Stage 2: Unified runtime (FastAPI + Next.js standalone) ---
FROM python:3.12-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV NEXT_DIST_DIR=.next
ENV NEXT_TELEMETRY_DISABLED=1
ENV BACKEND_INTERNAL_URL=http://127.0.0.1:8000
ENV HOSTNAME=0.0.0.0
ENV PORT=3000

# Copy Node.js 22 binary from the matching Debian Bookworm builder stage
COPY --from=frontend-builder /usr/local/bin/node /usr/local/bin/node

WORKDIR /app

# Install Python backend dependencies
COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt

# Copy backend code and Andorra official configuration
COPY backend/app ./backend/app
COPY backend/scripts ./backend/scripts
COPY backend/pyproject.toml ./backend/pyproject.toml
COPY config ./config

# Copy Next.js standalone build output
COPY --from=frontend-builder /app/frontend/.next/standalone ./frontend
COPY --from=frontend-builder /app/frontend/.next/static ./frontend/.next/static

COPY start.sh ./start.sh
RUN chmod +x ./start.sh \
    && groupadd --system appuser \
    && useradd --system --gid appuser --home-dir /app --shell /usr/sbin/nologin appuser \
    && mkdir -p /app/data \
    && chown -R appuser:appuser /app

USER appuser
EXPOSE 3000
CMD ["./start.sh"]
