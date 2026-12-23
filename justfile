set dotenv-load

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
    cd ha-bridge && go mod download
    @echo "→ Python virtual environment"
    python3 -m venv .venv
    @echo "→ Python packages"
    .venv/bin/pip install -q -r backend/requirements.txt
    @echo "→ Frontend dependencies"
    cd frontend && npm ci
    @echo "✓ Done — run 'just run' to start"

# Install Home Assistant's engine for simulated test runs (about 700 MB, needs uv or Python 3.14)
install-simulator:
    .venv/bin/python extras.py simulator

# Install speech recognition that runs on this computer (about 1 GB), as a choice next to the browser's
install-speech:
    .venv/bin/python extras.py speech

# Move to the newest release, the same one Home Assistant gets. Keeps .env, chats and history
update:
    #!/usr/bin/env bash
    set -euo pipefail
    git fetch --quiet --tags origin
    release=$(git tag --list 'v*' --sort=-v:refname | head -n 1)
    [ -n "$release" ] || { echo "No release has been tagged yet"; exit 1; }
    git checkout --quiet --detach "refs/tags/$release"
    just install
    .venv/bin/python extras.py update
    echo "✓ Alfred ${release#v} is ready — restart it with 'just run'"

# Build the Go bridge binary + frontend
build:
    mkdir -p ha-bridge/bin
    cd ha-bridge && go build -o bin/ha-bridge .
    cd frontend && npm run build

# Start everything with a hot-reload frontend at http://localhost:5173 — Ctrl+C stops it
dev: build
    @.venv/bin/python launch.py --dev

# Set a new password for someone who forgot theirs
reset-password username:
    @.venv/bin/python -m backend.users reset-password {{username}}

# Start the app at http://localhost:8000 — Ctrl+C stops it
run: build
    @.venv/bin/python launch.py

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
