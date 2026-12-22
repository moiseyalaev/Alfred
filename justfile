set dotenv-load

bridge_bin := "ha-bridge/bin/ha-bridge"

# List available recipes
default:
    @just --list

# Create .env from template — skips if already exists
setup:
    @test -f .env \
        && echo ".env already exists — skipping" \
        || (cp .env.example .env && echo "Created .env — fill in HA_URL, HA_TOKEN, and ANTHROPIC_API_KEY")
    @chmod 600 .env

# Install all dependencies
install:
    @echo "→ Go dependencies"
    cd ha-bridge && go mod tidy
    @echo "→ Python virtual environment"
    python3 -m venv .venv
    @echo "→ Python packages"
    .venv/bin/pip install -q -r backend/requirements.txt
    @echo "→ Frontend dependencies"
    cd frontend && npm install
    @echo "✓ Done — run 'just run' to start"

# Install Home Assistant's engine for simulated test runs (about 700 MB, needs Python 3.14)
install-simulator:
    #!/usr/bin/env bash
    set -euo pipefail
    if command -v uv >/dev/null; then
        uv venv --python 3.14 .venv-sim
        uv pip install --python .venv-sim/bin/python -r simulator/requirements.txt
    else
        python3.14 -m venv .venv-sim
        .venv-sim/bin/pip install -q -r simulator/requirements.txt
    fi
    echo "✓ Done — simulated test runs are ready"

# Install speech recognition that runs on this computer (about 1 GB), as a choice next to the browser's
install-speech:
    #!/usr/bin/env bash
    set -euo pipefail
    if command -v uv >/dev/null; then
        uv venv --allow-existing .venv-speech
        uv pip install --python .venv-speech/bin/python -r speech/requirements.txt
    else
        python3 -m venv .venv-speech
        .venv-speech/bin/pip install -q -r speech/requirements.txt
    fi
    .venv-speech/bin/python speech/download_model.py
    echo "✓ Done — restart the app and pick Local under the message box"

# Build the Go bridge binary + frontend
build:
    mkdir -p ha-bridge/bin
    cd ha-bridge && go build -o bin/ha-bridge .
    cd frontend && npm run build

# Start all services + Vite dev server — Ctrl+C shuts everything down
dev: build
    #!/usr/bin/env bash
    set -euo pipefail

    echo "▶  Starting HA bridge   → http://localhost:8080"
    HA_URL="$HA_URL" HA_TOKEN="$HA_TOKEN" ./{{bridge_bin}} &
    BRIDGE_PID=$!

    echo "▶  Starting backend     → http://localhost:8000"
    ANTHROPIC_API_KEY="$ANTHROPIC_API_KEY" BRIDGE_URL="http://localhost:8080" \
        .venv/bin/uvicorn backend.main:app --host "${APP_HOST:-127.0.0.1}" --port 8000 &
    BACKEND_PID=$!

    echo "▶  Starting Vite dev    → http://localhost:5173"
    cd frontend && npm run dev &
    VITE_PID=$!

    cleanup() {
        echo ""
        echo "■  Stopping services..."
        kill "$VITE_PID" "$BACKEND_PID" "$BRIDGE_PID" 2>/dev/null || true
        wait "$VITE_PID" "$BACKEND_PID" "$BRIDGE_PID" 2>/dev/null || true
        echo "■  Stopped."
    }
    trap cleanup INT TERM EXIT

    wait

# Set a new password for someone who forgot theirs
reset-password username:
    @.venv/bin/python -m backend.users reset-password {{username}}

# Start both services (production) — Ctrl+C shuts both down cleanly
run: build
    #!/usr/bin/env bash
    set -euo pipefail

    echo "▶  Starting HA bridge   → http://localhost:8080"
    HA_URL="$HA_URL" HA_TOKEN="$HA_TOKEN" ./{{bridge_bin}} &
    BRIDGE_PID=$!

    cleanup() {
        echo ""
        echo "■  Stopping services..."
        kill "$BRIDGE_PID" 2>/dev/null || true
        wait "$BRIDGE_PID" 2>/dev/null || true
        echo "■  Stopped."
    }
    trap cleanup INT TERM EXIT

    echo "▶  Starting backend     → http://localhost:8000"
    ANTHROPIC_API_KEY="$ANTHROPIC_API_KEY" BRIDGE_URL="http://localhost:8080" \
        .venv/bin/uvicorn backend.main:app --host "${APP_HOST:-127.0.0.1}" --port 8000

# Run every test, including the whole app on a virtual home. Free: Claude's replies are scripted
test:
    .venv/bin/python -m pytest backend/tests -q
    cd ha-bridge && go vet ./... && go test ./... && go build -o bin/ha-bridge .
    .venv/bin/python -m pytest evals -q

# Try the app by hand on a virtual home at http://localhost:8000. Never touches your real one
sandbox: build
    .venv/bin/python -m evals.sandbox

# Run the virtual home checks with the real Claude model. Costs money
evals *args:
    cd ha-bridge && go build -o bin/ha-bridge .
    .venv/bin/python -m pytest evals --live -rA {{args}}
