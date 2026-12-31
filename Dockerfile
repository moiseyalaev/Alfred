# The one image of Alfred. Two versions come out of it, with the same app inside:
#   docker compose up --build                     any computer with Docker
#   docker build --target home-assistant .        the Home Assistant app
FROM node:22-alpine AS frontend
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
# Vite writes to ../frontend-dist
RUN npm run build

FROM golang:1.27-alpine AS bridge
WORKDIR /app/ha-bridge
COPY ha-bridge/go.mod ha-bridge/go.sum ./
RUN go mod download
COPY ha-bridge/ ./
RUN CGO_ENABLED=0 go build -o bin/ha-bridge .

# The optional parts. A stage of their own, so that app changes don't reinstall them.
# 3.14 because the simulator runs the current Home Assistant
FROM python:3.14-slim AS extras
WORKDIR /app
COPY extras.py ./
COPY simulator/ ./simulator/
COPY speech/ ./speech/
RUN mkdir -p .venv-sim .venv-speech speech/model
# Home Assistant's engine for simulated test runs (about 700 MB)
ARG SIMULATOR=true
RUN if [ "$SIMULATOR" = "true" ]; then \
      python extras.py simulator || echo "WARNING: simulator not installed; the app works without it"; \
    fi
# Speech recognition on this computer (about 1 GB), only with SPEECH=true in .env
ARG SPEECH=false
RUN if [ "$SPEECH" = "true" ]; then rmdir speech/model && python extras.py speech; fi

# Everything the app is, laid out as in the repository
FROM python:3.14-slim AS app
WORKDIR /app
COPY backend/requirements.txt ./backend/
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY launch.py extras.py ./
COPY backend/ ./backend/
COPY simulator/ ./simulator/
COPY speech/ ./speech/
# backend/version.py reads the release number from it
COPY homeassistant-app/config.yaml ./homeassistant-app/
# Done once here, and not at every first start on a small device
RUN python -m compileall -q launch.py extras.py backend
COPY --from=frontend /app/frontend-dist ./frontend-dist/
COPY --from=bridge /app/ha-bridge/bin/ha-bridge ./ha-bridge/bin/
ENV PYTHONUNBUFFERED=1

FROM app AS home-assistant
ARG VERSION=dev
COPY homeassistant-app/start.py ./homeassistant-app/
LABEL io.hass.type="app" io.hass.arch="aarch64" io.hass.version="$VERSION" \
      org.opencontainers.image.source="https://github.com/moiseyalaev/Alfred"
CMD ["python", "homeassistant-app/start.py"]

# The last stage is what `docker build` and Compose make
FROM app AS standalone
# The test engine writes in its own folder, so that belongs to the user it runs as (HELPER_UID)
COPY --from=extras --chown=65534:65534 /app/.venv-sim ./.venv-sim/
COPY --from=extras /app/.venv-speech ./.venv-speech/
COPY --from=extras /app/speech/model ./speech/model/
# The optional parts run as nobody, who can't read the app's keys
ENV HELPER_UID=65534
EXPOSE 8000
# Reachable from outside the container; docker-compose.yml decides who else can reach it
CMD ["python", "launch.py", "--host", "0.0.0.0"]
