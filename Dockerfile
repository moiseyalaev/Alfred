# Build the React UI. Vite writes to ../frontend-dist, i.e. /app/frontend-dist.
FROM node:22-alpine AS frontend
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# 3.14 because the simulator below runs the current Home Assistant
FROM python:3.14-slim
WORKDIR /app
# Home Assistant's engine for simulated test runs (about 700 MB). It comes first so that
# app changes don't reinstall it. Leave it out with `--build-arg SIMULATOR=false`.
ARG SIMULATOR=true
COPY simulator/ ./simulator/
RUN if [ "$SIMULATOR" = "true" ]; then \
      python -m venv .venv-sim && \
      .venv-sim/bin/pip install --no-cache-dir -r simulator/requirements.txt || \
      { echo "WARNING: simulator not installed; the app works without it"; rm -rf .venv-sim; }; \
    fi
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ ./backend/
# backend/main.py serves this directory at /
COPY --from=frontend /app/frontend-dist ./frontend-dist/
EXPOSE 8000
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
