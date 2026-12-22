# The whole app in one image, for Home Assistant. Build it from the repository root:
#   docker build -f homeassistant-app/Dockerfile .
FROM node:22-alpine AS frontend
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM golang:1.27-alpine AS bridge
WORKDIR /app
COPY ha-bridge/go.mod ha-bridge/go.sum ./
RUN go mod download
COPY ha-bridge/ ./
RUN CGO_ENABLED=0 go build -o ha-bridge .

# 3.14 because the simulator runs the current Home Assistant
FROM python:3.14-slim
ARG VERSION=dev
WORKDIR /app
COPY backend/requirements.txt ./backend/
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend/ ./backend/
COPY simulator/ ./simulator/
COPY homeassistant-app/start.py ./
COPY --from=frontend /app/frontend-dist ./frontend-dist/
COPY --from=bridge /app/ha-bridge ./
ENV APP_VERSION=$VERSION PYTHONUNBUFFERED=1
LABEL io.hass.type="app" io.hass.arch="aarch64" io.hass.version="$VERSION" \
      org.opencontainers.image.source="https://github.com/moiseyalaev/HomeAssistant-Automation-Assistant"
CMD ["python", "start.py"]
