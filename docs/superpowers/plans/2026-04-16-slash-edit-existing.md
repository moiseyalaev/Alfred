# Slash `/edit` for Existing Automations & Scripts — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a `/edit` slash command to the chat input that opens a popover listing all Home Assistant automations and scripts; selecting one resets the chat session and loads the existing entity into the AutomationPanel for LLM-assisted editing.

**Architecture:** Bottom-up. Add list/get/write endpoints on the Go bridge for both automations and scripts. Extend the FastAPI backend with a new `bridge_client` surface, a `propose_script` / `create_script` tool pair (kept separate from the automation tools so the LLM has tight, kind-specific tool descriptions), an extended `pending_automation` shape (`kind`, `is_existing`), a kind-aware system prompt, and two new routes: `GET /api/editable` (list) and `POST /api/load-for-edit` (reset + preload + LLM intro). On the frontend, add `SlashPicker` and `ConfirmModal` components, wire them into `ChatInput`, extend `useChat` with `loadExistingForEdit`, and branch `AutomationPanel` on `kind` / `is_existing`.

**Tech Stack:** Go (`net/http`, `httptest`), Python 3 (FastAPI, httpx, pydantic, pyyaml, pytest, pytest-asyncio), React 19 (functional components + hooks, Vite, CSS modules).

**Spec:** [docs/superpowers/specs/2026-04-16-slash-edit-existing-design.md](docs/superpowers/specs/2026-04-16-slash-edit-existing-design.md)

---

## File Structure

**New files:**
- `backend/tests/__init__.py` — pytest package marker
- `backend/tests/conftest.py` — shared fixtures (FastAPI TestClient, mocked bridge)
- `backend/tests/test_tools.py` — unit tests for `propose_script` / `create_script` dispatch
- `backend/tests/test_main.py` — integration tests for `/api/editable` and `/api/load-for-edit`
- `backend/tests/test_context_builder.py` — system prompt rendering tests
- `ha-bridge/api/handlers_test.go` — Go HTTP handler tests for new endpoints
- `frontend/src/components/SlashPicker.jsx` + `.module.css`
- `frontend/src/components/ConfirmModal.jsx` + `.module.css`
- `frontend/src/hooks/useEditableList.js`

**Modified files:**
- `ha-bridge/main.go` — register new routes
- `ha-bridge/api/handlers.go` — add `ListAutomations`, `AutomationByID`, `ListScripts`, `ScriptByID`, `WriteScript`
- `ha-bridge/ha/client.go` — add `FetchAutomationConfig`, `FetchScriptConfig`, `WriteScript`
- `backend/requirements.txt` — add `pytest`, `pytest-asyncio`
- `backend/bridge_client.py` — add `list_automations`, `get_automation_config`, `list_scripts`, `get_script_config`, `write_script`
- `backend/tools.py` — add `propose_script`, `create_script` tools and dispatch branches
- `backend/context_builder.py` — split pending section by kind; add edit-existing block
- `backend/models.py` — add `LoadForEditRequest` model
- `backend/main.py` — add `GET /api/editable`, `POST /api/load-for-edit`; mark synthetic user turn with `hidden: true`
- `backend/session.py` — no shape change in code; `pending_automation` simply gains optional `kind` and `is_existing` keys at write time (pure dict, no validation needed)
- `frontend/src/hooks/useChat.js` — add `loadExistingForEdit`; filter `hidden: true` messages on render input
- `frontend/src/components/ChatInput.jsx` — slash detection, picker mount, modal integration
- `frontend/src/components/AutomationPanel.jsx` — branch on `kind` / `is_existing` for header/badge/filename/deploy label
- `frontend/src/components/EmptyState.jsx` — add `/edit` hint
- `frontend/src/App.jsx` — wire `loadExistingForEdit` from `useChat` into `ChatInput`

---

## Task 0: Set up pytest infrastructure

**Why this exists:** The backend has no test framework today. Every later backend task writes pytest tests, so this scaffolds the runner first.

**Files:**
- Modify: `backend/requirements.txt`
- Create: `backend/tests/__init__.py`
- Create: `backend/tests/conftest.py`
- Create: `backend/tests/test_smoke.py`

- [ ] **Step 1: Add pytest dependencies**

Edit `backend/requirements.txt` to append:

```
pytest>=8.0.0
pytest-asyncio>=0.23.0
```

- [ ] **Step 2: Install**

Run: `.venv/bin/pip install -q -r backend/requirements.txt`
Expected: clean install, no errors.

- [ ] **Step 3: Create empty package marker**

Create `backend/tests/__init__.py` with empty content (just `touch` it via Write).

- [ ] **Step 4: Create conftest.py with shared fixtures**

Create `backend/tests/conftest.py`:

```python
"""Shared pytest fixtures for backend tests."""
from __future__ import annotations

import os

# Ensure ANTHROPIC_API_KEY is set before backend modules import config.py.
os.environ.setdefault("ANTHROPIC_API_KEY", "test-key-not-used")

import pytest
from fastapi.testclient import TestClient

from backend.main import app


@pytest.fixture
def client() -> TestClient:
    """FastAPI test client. Each test gets a fresh client."""
    return TestClient(app)


@pytest.fixture(autouse=True)
def reset_sessions():
    """Clear the in-memory session store between tests."""
    from backend import session
    session.sessions.clear()
    yield
    session.sessions.clear()
```

- [ ] **Step 5: Create smoke test**

Create `backend/tests/test_smoke.py`:

```python
def test_health_endpoint(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"
```

- [ ] **Step 6: Add pytest config to pyproject (or pytest.ini)**

Create `backend/tests/pytest.ini`:

```ini
[pytest]
asyncio_mode = auto
testpaths = .
```

Or, if a project-level `pyproject.toml` is preferred, this works equivalently — but `pytest.ini` next to the tests is the simplest, no-config-file-search-needed setup.

- [ ] **Step 7: Run the smoke test**

Run from repo root: `.venv/bin/pytest backend/tests/test_smoke.py -v`
Expected: 1 passed. The lifespan handler will try to fetch HA version on startup; with `BRIDGE_URL` unset the fixture-loaded client will still serve `/health` because `get_ha_version` returns `"unknown"` on connection failure.

- [ ] **Step 8: Commit**

```bash
git add backend/requirements.txt backend/tests/
git commit -m "test: scaffold pytest with FastAPI TestClient"
```

---

## Task 1: Bridge — list automations endpoint

**Files:**
- Modify: `ha-bridge/api/handlers.go`
- Modify: `ha-bridge/main.go`
- Create: `ha-bridge/api/handlers_test.go`

- [ ] **Step 1: Write the failing handler test**

Create `ha-bridge/api/handlers_test.go`:

```go
package api

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/moiseyalaev/ha-bridge/ha"
)

func newTestHandler(entities []ha.Entity) *Handler {
	cache := ha.NewCache()
	cache.Set(entities)
	regCache := ha.NewRegistryCache()
	return NewHandler(cache, regCache, nil)
}

func TestListAutomations_filtersToAutomationDomain(t *testing.T) {
	now := time.Now()
	h := newTestHandler([]ha.Entity{
		{EntityID: "automation.sunset_lights", State: "on", Attributes: map[string]interface{}{"friendly_name": "Sunset Lights"}, LastChanged: now},
		{EntityID: "automation.bedtime", State: "on", Attributes: map[string]interface{}{"friendly_name": "Bedtime"}, LastChanged: now},
		{EntityID: "light.kitchen", State: "on", Attributes: map[string]interface{}{}, LastChanged: now},
	})

	req := httptest.NewRequest("GET", "/automations", nil)
	rec := httptest.NewRecorder()
	h.ListAutomations(rec, req)

	if rec.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", rec.Code)
	}

	var got []map[string]interface{}
	if err := json.NewDecoder(rec.Body).Decode(&got); err != nil {
		t.Fatalf("decode: %v", err)
	}
	if len(got) != 2 {
		t.Fatalf("expected 2 automations, got %d", len(got))
	}
	for _, item := range got {
		if _, ok := item["id"]; !ok {
			t.Errorf("missing id field: %v", item)
		}
		if _, ok := item["alias"]; !ok {
			t.Errorf("missing alias field: %v", item)
		}
		if _, ok := item["last_modified"]; !ok {
			t.Errorf("missing last_modified field: %v", item)
		}
	}
}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ha-bridge && go test ./api/...`
Expected: FAIL — `h.ListAutomations undefined`.

- [ ] **Step 3: Implement the handler**

Append to `ha-bridge/api/handlers.go`:

```go
// ListAutomations returns automations from the entity cache as
// [{id, alias, last_modified}], stripping the "automation." prefix from id.
func (h *Handler) ListAutomations(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	out := listByDomain(h.cache.All(), "automation")
	writeJSON(w, http.StatusOK, out)
}

// listByDomain projects cached entities for a single domain into the
// {id, alias, last_modified} shape used by the editable-list endpoints.
func listByDomain(entities []ha.Entity, domain string) []map[string]interface{} {
	prefix := domain + "."
	out := make([]map[string]interface{}, 0)
	for _, e := range entities {
		if !strings.HasPrefix(e.EntityID, prefix) {
			continue
		}
		alias, _ := e.Attributes["friendly_name"].(string)
		out = append(out, map[string]interface{}{
			"id":            strings.TrimPrefix(e.EntityID, prefix),
			"alias":         alias,
			"last_modified": e.LastChanged,
		})
	}
	return out
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd ha-bridge && go test ./api/...`
Expected: PASS.

- [ ] **Step 5: Wire route into the mux**

Edit `ha-bridge/main.go` and add after `mux.HandleFunc("/automations", h.WriteAutomation)`:

```go
	mux.HandleFunc("/automations/list", h.ListAutomations)
```

(We use `/automations/list` to avoid clashing with the existing `POST /automations` write route. The Go stdlib mux can't multiplex by HTTP method for the same path. The Python client will call `/automations/list`.)

- [ ] **Step 6: Build the binary**

Run: `cd ha-bridge && go build -o bin/ha-bridge .`
Expected: clean build, no errors.

- [ ] **Step 7: Commit**

```bash
git add ha-bridge/api/handlers.go ha-bridge/api/handlers_test.go ha-bridge/main.go
git commit -m "feat(bridge): GET /automations/list returns id/alias/last_modified"
```

---

## Task 2: Bridge — get automation YAML config

**Files:**
- Modify: `ha-bridge/ha/client.go`
- Modify: `ha-bridge/api/handlers.go`
- Modify: `ha-bridge/main.go`
- Modify: `ha-bridge/api/handlers_test.go`

- [ ] **Step 1: Write a failing test for the handler**

Append to `ha-bridge/api/handlers_test.go`:

```go
func TestAutomationByID_404WhenMissing(t *testing.T) {
	h := newTestHandler(nil)
	req := httptest.NewRequest("GET", "/automations/nope", nil)
	rec := httptest.NewRecorder()
	h.AutomationByID(rec, req)
	if rec.Code != http.StatusBadGateway && rec.Code != http.StatusNotFound {
		t.Fatalf("expected 404 or 502 (no client), got %d", rec.Code)
	}
}
```

(The handler delegates to the HA client; without a real HA we expect a non-200 — exact code depends on the nil-client guard.)

- [ ] **Step 2: Add the HA client method**

Append to `ha-bridge/ha/client.go`:

```go
// FetchAutomationConfig fetches the full YAML config for an automation from
// HA's config REST API. Returns the parsed JSON as a generic map.
func (c *Client) FetchAutomationConfig(id string) (map[string]interface{}, error) {
	return c.fetchConfig("automation", id)
}

// FetchScriptConfig fetches the full YAML config for a script from HA.
func (c *Client) FetchScriptConfig(id string) (map[string]interface{}, error) {
	return c.fetchConfig("script", id)
}

func (c *Client) fetchConfig(kind, id string) (map[string]interface{}, error) {
	req, err := c.newRequest("GET", "/api/config/"+kind+"/config/"+id, nil)
	if err != nil {
		return nil, err
	}
	resp, err := c.http.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()

	if resp.StatusCode == http.StatusNotFound {
		return nil, fmt.Errorf("not found")
	}
	if resp.StatusCode != http.StatusOK {
		body, _ := io.ReadAll(resp.Body)
		return nil, fmt.Errorf("HA returned %d: %s", resp.StatusCode, body)
	}
	var out map[string]interface{}
	if err := json.NewDecoder(resp.Body).Decode(&out); err != nil {
		return nil, err
	}
	// Ensure id is preserved in the returned config so the FE/backend can use it.
	if _, ok := out["id"]; !ok {
		out["id"] = id
	}
	return out, nil
}
```

- [ ] **Step 3: Add the HTTP handler**

Append to `ha-bridge/api/handlers.go`:

```go
// AutomationByID fetches the YAML config for one automation and returns it as JSON.
func (h *Handler) AutomationByID(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	id := strings.TrimPrefix(r.URL.Path, "/automations/")
	if id == "" || id == "list" {
		http.Error(w, "id required", http.StatusBadRequest)
		return
	}
	if h.client == nil {
		http.Error(w, "ha client unavailable", http.StatusBadGateway)
		return
	}
	cfg, err := h.client.FetchAutomationConfig(id)
	if err != nil {
		if err.Error() == "not found" {
			http.Error(w, "not found", http.StatusNotFound)
			return
		}
		http.Error(w, err.Error(), http.StatusBadGateway)
		return
	}
	writeJSON(w, http.StatusOK, cfg)
}
```

- [ ] **Step 4: Run handler tests**

Run: `cd ha-bridge && go test ./api/...`
Expected: PASS (the new test passes because nil client returns 502).

- [ ] **Step 5: Wire route**

The existing `mux.HandleFunc("/entities/", h.EntityByID)` pattern shows that `/automations/{id}` would shadow `/automations` with the stdlib mux. Since `/automations` is already taken by `WriteAutomation` (POST) and `/automations/list` was just added (GET, list), we add a single registration for the trailing-slash form that acts as a router by HTTP method:

Edit `ha-bridge/main.go` to register:

```go
	mux.HandleFunc("/automations/", h.AutomationByID)
```

Note: `/automations` (no trailing slash) and `/automations/list` are exact matches and take priority over the `/automations/` prefix. `/automations/sunset_lights` falls through to the new handler.

- [ ] **Step 6: Build**

Run: `cd ha-bridge && go build -o bin/ha-bridge .`
Expected: clean build.

- [ ] **Step 7: Commit**

```bash
git add ha-bridge/ha/client.go ha-bridge/api/handlers.go ha-bridge/api/handlers_test.go ha-bridge/main.go
git commit -m "feat(bridge): GET /automations/{id} returns full HA config"
```

---

## Task 3: Bridge — list scripts endpoint

**Files:**
- Modify: `ha-bridge/api/handlers.go`
- Modify: `ha-bridge/main.go`
- Modify: `ha-bridge/api/handlers_test.go`

- [ ] **Step 1: Write the failing test**

Append to `ha-bridge/api/handlers_test.go`:

```go
func TestListScripts_filtersToScriptDomain(t *testing.T) {
	now := time.Now()
	h := newTestHandler([]ha.Entity{
		{EntityID: "script.announce_weather", State: "off", Attributes: map[string]interface{}{"friendly_name": "Announce Weather"}, LastChanged: now},
		{EntityID: "automation.sunset", State: "on", Attributes: map[string]interface{}{"friendly_name": "Sunset"}, LastChanged: now},
	})
	req := httptest.NewRequest("GET", "/scripts/list", nil)
	rec := httptest.NewRecorder()
	h.ListScripts(rec, req)
	if rec.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", rec.Code)
	}
	var got []map[string]interface{}
	if err := json.NewDecoder(rec.Body).Decode(&got); err != nil {
		t.Fatalf("decode: %v", err)
	}
	if len(got) != 1 {
		t.Fatalf("expected 1 script, got %d", len(got))
	}
	if got[0]["id"] != "announce_weather" {
		t.Errorf("expected id 'announce_weather', got %v", got[0]["id"])
	}
}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ha-bridge && go test ./api/...`
Expected: FAIL — `h.ListScripts undefined`.

- [ ] **Step 3: Add the handler**

Append to `ha-bridge/api/handlers.go`:

```go
// ListScripts returns scripts from the entity cache as [{id, alias, last_modified}].
func (h *Handler) ListScripts(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	out := listByDomain(h.cache.All(), "script")
	writeJSON(w, http.StatusOK, out)
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd ha-bridge && go test ./api/...`
Expected: PASS.

- [ ] **Step 5: Wire route**

Edit `ha-bridge/main.go`:

```go
	mux.HandleFunc("/scripts/list", h.ListScripts)
```

- [ ] **Step 6: Build**

Run: `cd ha-bridge && go build -o bin/ha-bridge .`
Expected: clean build.

- [ ] **Step 7: Commit**

```bash
git add ha-bridge/api/handlers.go ha-bridge/api/handlers_test.go ha-bridge/main.go
git commit -m "feat(bridge): GET /scripts/list returns id/alias/last_modified"
```

---

## Task 4: Bridge — get script YAML config

**Files:**
- Modify: `ha-bridge/api/handlers.go`
- Modify: `ha-bridge/main.go`
- Modify: `ha-bridge/api/handlers_test.go`

- [ ] **Step 1: Add the failing handler test**

Append to `ha-bridge/api/handlers_test.go`:

```go
func TestScriptByID_RoutesToScriptConfig(t *testing.T) {
	h := newTestHandler(nil)
	req := httptest.NewRequest("GET", "/scripts/announce_weather", nil)
	rec := httptest.NewRecorder()
	h.ScriptByID(rec, req)
	if rec.Code != http.StatusBadGateway && rec.Code != http.StatusNotFound {
		t.Fatalf("expected 404 or 502 (no client), got %d", rec.Code)
	}
}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd ha-bridge && go test ./api/...`
Expected: FAIL — `h.ScriptByID undefined`.

- [ ] **Step 3: Add the handler**

Append to `ha-bridge/api/handlers.go`:

```go
// ScriptByID fetches the YAML config for one script and returns it as JSON.
func (h *Handler) ScriptByID(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	id := strings.TrimPrefix(r.URL.Path, "/scripts/")
	if id == "" || id == "list" {
		http.Error(w, "id required", http.StatusBadRequest)
		return
	}
	if h.client == nil {
		http.Error(w, "ha client unavailable", http.StatusBadGateway)
		return
	}
	cfg, err := h.client.FetchScriptConfig(id)
	if err != nil {
		if err.Error() == "not found" {
			http.Error(w, "not found", http.StatusNotFound)
			return
		}
		http.Error(w, err.Error(), http.StatusBadGateway)
		return
	}
	writeJSON(w, http.StatusOK, cfg)
}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd ha-bridge && go test ./api/...`
Expected: PASS.

- [ ] **Step 5: Wire route**

Edit `ha-bridge/main.go`:

```go
	mux.HandleFunc("/scripts/", h.ScriptByID)
```

(`/scripts` and `/scripts/list` are exact-match routes; `/scripts/{id}` falls through to this prefix handler.)

- [ ] **Step 6: Build**

Run: `cd ha-bridge && go build -o bin/ha-bridge .`
Expected: clean build.

- [ ] **Step 7: Commit**

```bash
git add ha-bridge/api/handlers.go ha-bridge/api/handlers_test.go ha-bridge/main.go
git commit -m "feat(bridge): GET /scripts/{id} returns full HA config"
```

---

## Task 5: Bridge — write script endpoint

**Files:**
- Modify: `ha-bridge/ha/client.go`
- Modify: `ha-bridge/api/handlers.go`
- Modify: `ha-bridge/main.go`

- [ ] **Step 1: Add the HA client method**

Append to `ha-bridge/ha/client.go`:

```go
// WriteScript writes a script to HA via /api/config/script/config/{id} and reloads.
func (c *Client) WriteScript(id string, config map[string]interface{}) error {
	alias, _ := config["alias"].(string)
	log.Printf("write script: id=%q alias=%q", id, alias)

	body, err := json.Marshal(config)
	if err != nil {
		return fmt.Errorf("failed to encode script config: %w", err)
	}
	log.Printf("write script: payload=%s", body)

	req, err := c.newRequest("POST", "/api/config/script/config/"+id, bytes.NewReader(body))
	if err != nil {
		return err
	}
	resp, err := c.http.Do(req)
	if err != nil {
		log.Printf("write script: request failed: %v", err)
		return err
	}
	defer resp.Body.Close()
	respBody, _ := io.ReadAll(resp.Body)
	log.Printf("write script: HA responded %d — %s", resp.StatusCode, respBody)
	if resp.StatusCode >= 300 {
		return fmt.Errorf("HA returned %d when writing script %q: %s", resp.StatusCode, id, respBody)
	}
	return c.reloadScripts()
}

func (c *Client) reloadScripts() error {
	log.Printf("reloading scripts")
	req, err := c.newRequest("POST", "/api/services/script/reload", nil)
	if err != nil {
		return err
	}
	resp, err := c.http.Do(req)
	if err != nil {
		log.Printf("reload scripts: request failed: %v", err)
		return err
	}
	defer resp.Body.Close()
	respBody, _ := io.ReadAll(resp.Body)
	if resp.StatusCode >= 300 {
		return fmt.Errorf("HA reload returned %d: %s", resp.StatusCode, respBody)
	}
	log.Printf("reload scripts: done (%d)", resp.StatusCode)
	return nil
}
```

- [ ] **Step 2: Add the HTTP handler**

Append to `ha-bridge/api/handlers.go`:

```go
type writeScriptRequest struct {
	ID     string                 `json:"id"`
	Config map[string]interface{} `json:"config"`
}

func (h *Handler) WriteScript(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	var req writeScriptRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		http.Error(w, "invalid body", http.StatusBadRequest)
		return
	}
	if req.ID == "" || len(req.Config) == 0 {
		http.Error(w, "id and config are required", http.StatusBadRequest)
		return
	}
	if h.client == nil {
		http.Error(w, "ha client unavailable", http.StatusBadGateway)
		return
	}
	if err := h.client.WriteScript(req.ID, req.Config); err != nil {
		http.Error(w, err.Error(), http.StatusBadGateway)
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"status": "written"})
}
```

- [ ] **Step 3: Wire route**

Note that `/scripts` (no slash) is currently free. The `/scripts/` prefix handler from Task 4 doesn't capture exact `/scripts`. So we register `POST /scripts` cleanly:

Edit `ha-bridge/main.go`:

```go
	mux.HandleFunc("/scripts", h.WriteScript)
```

- [ ] **Step 4: Build**

Run: `cd ha-bridge && go build -o bin/ha-bridge .`
Expected: clean build, no errors.

- [ ] **Step 5: Commit**

```bash
git add ha-bridge/ha/client.go ha-bridge/api/handlers.go ha-bridge/main.go
git commit -m "feat(bridge): POST /scripts writes script config to HA"
```

---

## Task 6: Backend `bridge_client` extensions

**Files:**
- Modify: `backend/bridge_client.py`
- Create: `backend/tests/test_bridge_client.py`

- [ ] **Step 1: Write failing tests**

Create `backend/tests/test_bridge_client.py`:

```python
import pytest
import respx
import httpx

from backend import bridge_client
from backend.config import settings


@pytest.mark.asyncio
async def test_list_automations_calls_bridge():
    with respx.mock(base_url=settings.bridge_url) as mock:
        mock.get("/automations/list").mock(
            return_value=httpx.Response(200, json=[
                {"id": "sunset", "alias": "Sunset Lights", "last_modified": "2026-04-10T00:00:00Z"},
            ])
        )
        result = await bridge_client.list_automations()
        assert result == [
            {"id": "sunset", "alias": "Sunset Lights", "last_modified": "2026-04-10T00:00:00Z"},
        ]


@pytest.mark.asyncio
async def test_get_automation_config_returns_dict():
    with respx.mock(base_url=settings.bridge_url) as mock:
        mock.get("/automations/sunset").mock(
            return_value=httpx.Response(200, json={"id": "sunset", "alias": "Sunset", "triggers": []})
        )
        result = await bridge_client.get_automation_config("sunset")
        assert result["alias"] == "Sunset"


@pytest.mark.asyncio
async def test_list_scripts_calls_bridge():
    with respx.mock(base_url=settings.bridge_url) as mock:
        mock.get("/scripts/list").mock(
            return_value=httpx.Response(200, json=[{"id": "say_hi", "alias": "Say Hi", "last_modified": "2026-04-10T00:00:00Z"}])
        )
        result = await bridge_client.list_scripts()
        assert result[0]["id"] == "say_hi"


@pytest.mark.asyncio
async def test_write_script_posts_yaml_as_config():
    with respx.mock(base_url=settings.bridge_url) as mock:
        route = mock.post("/scripts").mock(return_value=httpx.Response(200, json={"status": "written"}))
        await bridge_client.write_script("say_hi", "alias: Say Hi\nsequence:\n  - service: notify.notify\n    data:\n      message: hi\n")
        assert route.called
        body = route.calls[0].request.content
        assert b'"id":"say_hi"' in body
        assert b'"sequence"' in body
```

Add `respx` to `backend/requirements.txt`:

```
respx>=0.21.0
```

Then install: `.venv/bin/pip install -q -r backend/requirements.txt`

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/pytest backend/tests/test_bridge_client.py -v`
Expected: FAIL — methods don't exist on `bridge_client`.

- [ ] **Step 3: Implement the methods**

Append to `backend/bridge_client.py`:

```python
async def list_automations() -> list[dict]:
    """Return [{id, alias, last_modified}] for all automations."""
    r = await get_client().get(f"{settings.bridge_url}/automations/list")
    r.raise_for_status()
    return r.json()


async def get_automation_config(automation_id: str) -> dict:
    """Return the parsed YAML config for one automation."""
    r = await get_client().get(f"{settings.bridge_url}/automations/{automation_id}")
    r.raise_for_status()
    return r.json()


async def list_scripts() -> list[dict]:
    """Return [{id, alias, last_modified}] for all scripts."""
    r = await get_client().get(f"{settings.bridge_url}/scripts/list")
    r.raise_for_status()
    return r.json()


async def get_script_config(script_id: str) -> dict:
    """Return the parsed YAML config for one script."""
    r = await get_client().get(f"{settings.bridge_url}/scripts/{script_id}")
    r.raise_for_status()
    return r.json()


async def write_script(script_id: str, yaml_content: str) -> None:
    config = yaml.safe_load(yaml_content)
    if not isinstance(config, dict):
        raise ValueError("Script YAML must be a mapping")
    config.pop("id", None)
    r = await get_client().post(
        f"{settings.bridge_url}/scripts",
        json={"id": script_id, "config": config},
    )
    r.raise_for_status()
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/pytest backend/tests/test_bridge_client.py -v`
Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
git add backend/bridge_client.py backend/tests/test_bridge_client.py backend/requirements.txt
git commit -m "feat(backend): bridge_client list/get/write for scripts and automations"
```

---

## Task 7: Backend tools — `propose_script` and `create_script`

**Files:**
- Modify: `backend/tools.py`
- Create: `backend/tests/test_tools.py`

- [ ] **Step 1: Write failing tests**

Create `backend/tests/test_tools.py`:

```python
import pytest
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace

from backend import tools


def make_block(name: str, inp: dict, block_id: str = "tool_1"):
    return SimpleNamespace(name=name, input=inp, id=block_id)


@pytest.mark.asyncio
async def test_propose_script_stores_pending_with_kind_script():
    session = {"history": [], "pending_automation": None}
    block = make_block("propose_script", {
        "name": "Say Hi",
        "description": "Speaks a greeting",
        "yaml": "alias: Say Hi\nsequence:\n  - service: notify.notify\n    data:\n      message: hi\n",
    })
    result = await tools.dispatch(block, session, confirmed=False)
    assert "Script proposed" in result
    pending = session["pending_automation"]
    assert pending["kind"] == "script"
    assert pending["is_existing"] is False
    assert pending["name"] == "Say Hi"


@pytest.mark.asyncio
async def test_create_script_blocked_when_not_confirmed():
    session = {"history": [], "pending_automation": {
        "id": "say_hi", "kind": "script", "name": "Say Hi", "description": "", "yaml": "alias: x\n", "is_existing": False,
    }}
    block = make_block("create_script", {"automation_id": "say_hi"})
    result = await tools.dispatch(block, session, confirmed=False)
    assert "not confirmed" in result.lower()


@pytest.mark.asyncio
async def test_create_script_dispatches_to_bridge_write_script():
    session = {"history": [], "pending_automation": {
        "id": "say_hi", "kind": "script", "name": "Say Hi", "description": "", "yaml": "alias: Say Hi\n", "is_existing": True,
    }}
    block = make_block("create_script", {"automation_id": "say_hi"})
    with patch.object(tools.bridge, "write_script", new=AsyncMock(return_value=None)) as mock_write:
        result = await tools.dispatch(block, session, confirmed=True)
    mock_write.assert_awaited_once_with("say_hi", "alias: Say Hi\n")
    assert "successfully" in result.lower() or "written" in result.lower()
    assert session["pending_automation"] is None


@pytest.mark.asyncio
async def test_create_automation_does_not_dispatch_when_kind_is_script():
    """If pending kind is 'script' but Claude calls create_automation, error out — don't write a script as an automation."""
    session = {"history": [], "pending_automation": {
        "id": "say_hi", "kind": "script", "name": "Say Hi", "description": "", "yaml": "alias: Say Hi\n", "is_existing": False,
    }}
    block = make_block("create_automation", {"automation_id": "say_hi"})
    result = await tools.dispatch(block, session, confirmed=True)
    assert "kind" in result.lower() or "mismatch" in result.lower()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/pytest backend/tests/test_tools.py -v`
Expected: FAIL — `propose_script` / `create_script` not in `TOOLS`; dispatch doesn't handle them.

- [ ] **Step 3: Add the new tool definitions to `TOOLS`**

Edit `backend/tools.py`. After the existing `create_automation` entry, append two more entries inside the `TOOLS` list:

```python
    {
        "name": "propose_script",
        "description": (
            "Propose a Home Assistant script to the user. Surfaces a YAML preview with "
            "Confirm/Cancel buttons in the UI. Do NOT call create_script — wait for the "
            "user to confirm. A script is a reusable sequence of actions; it has NO "
            "triggers and NO conditions at the top level. Required keys: 'alias', "
            "'sequence' (a list of action steps). Optional: 'mode' "
            "(single | restart | queued | parallel), 'variables', 'icon', 'description'."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Short human-readable name for the script"},
                "description": {"type": "string", "description": "Plain English explanation of what this script does"},
                "yaml": {"type": "string", "description": "Complete Home Assistant script YAML, ready to be written"},
            },
            "required": ["name", "description", "yaml"],
        },
    },
    {
        "name": "create_script",
        "description": (
            "Write a confirmed script to Home Assistant. Only call this after the user "
            "has explicitly confirmed the proposed script. The backend enforces this — "
            "the call will fail if the user has not confirmed."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "automation_id": {
                    "type": "string",
                    "description": "The id returned when propose_script was called (or the existing script id if editing)",
                }
            },
            "required": ["automation_id"],
        },
    },
```

- [ ] **Step 4: Add `is_existing` and `kind` to `propose_automation` storage**

In `backend/tools.py`, modify the `propose_automation` branch in `dispatch()` to set the new fields. Replace the existing `if name == "propose_automation":` block with:

```python
    if name == "propose_automation":
        # Preserve existing id (and is_existing flag) when editing — Claude may
        # re-propose during an edit session and the bridge write needs the same id.
        existing = session.get("pending_automation") or {}
        is_existing = bool(existing.get("is_existing")) and existing.get("kind") == "automation"
        automation_id = existing["id"] if is_existing else str(uuid.uuid4())[:8]
        session["pending_automation"] = {
            "id": automation_id,
            "name": inp["name"],
            "description": inp["description"],
            "yaml": inp["yaml"],
            "kind": "automation",
            "is_existing": is_existing,
        }
        log.info("propose_automation: stored id=%s name=%r is_existing=%s", automation_id, inp["name"], is_existing)
        return (
            f"Automation proposed (id={automation_id}). "
            "The user now sees a preview with Confirm/Cancel. "
            "Tell them to confirm if it looks correct."
        )
```

- [ ] **Step 5: Add the `propose_script` dispatch branch**

Append to the dispatch function (after `propose_automation` block, before `create_automation`):

```python
    if name == "propose_script":
        existing = session.get("pending_automation") or {}
        is_existing = bool(existing.get("is_existing")) and existing.get("kind") == "script"
        script_id = existing["id"] if is_existing else str(uuid.uuid4())[:8]
        session["pending_automation"] = {
            "id": script_id,
            "name": inp["name"],
            "description": inp["description"],
            "yaml": inp["yaml"],
            "kind": "script",
            "is_existing": is_existing,
        }
        log.info("propose_script: stored id=%s name=%r is_existing=%s", script_id, inp["name"], is_existing)
        return (
            f"Script proposed (id={script_id}). "
            "The user now sees a preview with Confirm/Cancel. "
            "Tell them to confirm if it looks correct."
        )
```

- [ ] **Step 6: Make `create_automation` reject scripts and `create_script` reject automations**

Replace the existing `create_automation` branch with kind-checking logic, and add a new `create_script` branch right after:

```python
    if name == "create_automation":
        log.info("create_automation: called — confirmed=%s input=%s", confirmed, inp)
        if not confirmed:
            log.warning("create_automation: rejected — not confirmed")
            return "Cannot write automation: user has not confirmed yet."
        pending = session.get("pending_automation")
        if not pending:
            return "No pending automation found in this session."
        if pending.get("kind", "automation") != "automation":
            return f"Tool kind mismatch: pending entry is a {pending['kind']}; call create_{pending['kind']} instead."
        if pending["id"] != inp.get("automation_id"):
            return f"Automation ID mismatch. Expected {pending['id']}."
        log.info("create_automation: writing id=%s name=%r", pending["id"], pending["name"])
        try:
            await bridge.write_automation(pending["id"], pending["yaml"])
            session["pending_automation"] = None
            return f"Automation '{pending['name']}' successfully written to Home Assistant."
        except Exception as e:
            log.error("create_automation: bridge error: %s", e)
            return f"Error writing automation to HA: {e}"

    if name == "create_script":
        log.info("create_script: called — confirmed=%s input=%s", confirmed, inp)
        if not confirmed:
            return "Cannot write script: user has not confirmed yet."
        pending = session.get("pending_automation")
        if not pending:
            return "No pending script found in this session."
        if pending.get("kind") != "script":
            return f"Tool kind mismatch: pending entry is a {pending.get('kind', 'automation')}; call create_{pending.get('kind', 'automation')} instead."
        if pending["id"] != inp.get("automation_id"):
            return f"Script ID mismatch. Expected {pending['id']}."
        log.info("create_script: writing id=%s name=%r", pending["id"], pending["name"])
        try:
            await bridge.write_script(pending["id"], pending["yaml"])
            session["pending_automation"] = None
            return f"Script '{pending['name']}' successfully written to Home Assistant."
        except Exception as e:
            log.error("create_script: bridge error: %s", e)
            return f"Error writing script to HA: {e}"
```

- [ ] **Step 7: Run tests to verify they pass**

Run: `.venv/bin/pytest backend/tests/test_tools.py -v`
Expected: 4 passed.

- [ ] **Step 8: Commit**

```bash
git add backend/tools.py backend/tests/test_tools.py
git commit -m "feat(backend): add propose_script + create_script tools with kind routing"
```

---

## Task 8: Backend `context_builder` — kind-aware system prompt

**Files:**
- Modify: `backend/context_builder.py`
- Create: `backend/tests/test_context_builder.py`

- [ ] **Step 1: Write failing tests**

Create `backend/tests/test_context_builder.py`:

```python
from backend.context_builder import build_system_prompt


def test_prompt_includes_script_section_when_pending_script():
    prompt = build_system_prompt(
        entities=[],
        ha_version="2025.1",
        pending_automation={
            "id": "say_hi", "name": "Say Hi", "description": "", "yaml": "alias: Say Hi\nsequence: []\n",
            "kind": "script", "is_existing": False,
        },
        registry_available=True,
    )
    assert "Pending Script" in prompt
    assert "Say Hi" in prompt
    assert "propose_script" in prompt or "create_script" in prompt


def test_prompt_includes_edit_existing_block_when_is_existing():
    prompt = build_system_prompt(
        entities=[],
        ha_version="2025.1",
        pending_automation={
            "id": "sunset", "name": "Sunset", "description": "", "yaml": "alias: Sunset\n",
            "kind": "automation", "is_existing": True,
        },
        registry_available=True,
    )
    assert "editing an existing automation" in prompt.lower()
    assert "sunset" in prompt
    assert "overwrite" in prompt.lower()


def test_prompt_no_pending_section_when_none():
    prompt = build_system_prompt(entities=[], ha_version="2025.1", pending_automation=None)
    assert "Pending Automation" not in prompt
    assert "Pending Script" not in prompt
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/pytest backend/tests/test_context_builder.py -v`
Expected: FAIL — current builder only renders `== Current Pending Automation ==`.

- [ ] **Step 3: Update `_pending_section` to branch on kind**

Replace the `_pending_section` function in `backend/context_builder.py` with:

```python
def _pending_section(pending: Optional[dict]) -> str:
    if not pending:
        return ""
    kind = pending.get("kind", "automation")
    is_existing = bool(pending.get("is_existing"))
    header = "Current Pending Script" if kind == "script" else "Current Pending Automation"
    propose_tool = f"propose_{kind}"
    create_tool = f"create_{kind}"

    edit_block = ""
    if is_existing:
        edit_block = (
            f"\nYou are editing an existing {kind} (id: `{pending['id']}`). "
            f"The current YAML is shown below. When the user confirms changes, calling "
            f"`{create_tool}` will overwrite the existing entry — the id is preserved.\n"
        )

    return f"""
== {header} ==
Name: {pending["name"]}
ID: {pending["id"]}
The user is actively working on this {kind}. If they ask to modify, fix, \
or update it, base your new proposal on the YAML below — do not regenerate \
from scratch. Use `{propose_tool}` to surface changes; use `{create_tool}` \
only after explicit user confirmation.{edit_block}

```yaml
{pending["yaml"]}
```
"""
```

- [ ] **Step 4: Add a brief "two kinds" instruction near the bottom of the system prompt**

In `build_system_prompt`, locate the `== Instructions ==` block and add a new instruction line at the end:

```python
5. The user can ask you to work with two kinds of HA configurations: \
**automations** (have triggers + conditions + actions) and **scripts** \
(reusable action sequences with NO triggers — just `alias`, `sequence`, optional `mode`). \
Use `propose_automation` / `create_automation` for the former and \
`propose_script` / `create_script` for the latter. Pick the tool that matches the \
**kind** of the current pending entry shown above; if there is none, infer from \
what the user is asking for.
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `.venv/bin/pytest backend/tests/test_context_builder.py -v`
Expected: 3 passed.

- [ ] **Step 6: Commit**

```bash
git add backend/context_builder.py backend/tests/test_context_builder.py
git commit -m "feat(backend): kind-aware system prompt with edit-existing block"
```

---

## Task 9: Backend route — `GET /api/editable`

**Files:**
- Modify: `backend/main.py`
- Modify: `backend/tests/test_main.py` (or create)

- [ ] **Step 1: Write failing test**

Create `backend/tests/test_main.py`:

```python
import respx
import httpx

from backend.config import settings


def test_editable_returns_automations_and_scripts(client):
    with respx.mock(base_url=settings.bridge_url) as mock:
        mock.get("/automations/list").mock(return_value=httpx.Response(200, json=[
            {"id": "sunset", "alias": "Sunset Lights", "last_modified": "2026-04-10T00:00:00Z"},
        ]))
        mock.get("/scripts/list").mock(return_value=httpx.Response(200, json=[
            {"id": "say_hi", "alias": "Say Hi", "last_modified": "2026-04-09T00:00:00Z"},
        ]))
        resp = client.get("/api/editable")
    assert resp.status_code == 200
    body = resp.json()
    assert body["automations"][0]["id"] == "sunset"
    assert body["scripts"][0]["id"] == "say_hi"


def test_editable_handles_bridge_failure_gracefully(client):
    with respx.mock(base_url=settings.bridge_url) as mock:
        mock.get("/automations/list").mock(return_value=httpx.Response(502))
        mock.get("/scripts/list").mock(return_value=httpx.Response(200, json=[]))
        resp = client.get("/api/editable")
    assert resp.status_code == 200
    assert resp.json()["automations"] == []
    assert resp.json()["scripts"] == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/pytest backend/tests/test_main.py -v`
Expected: FAIL — `/api/editable` returns 404.

- [ ] **Step 3: Add the route**

In `backend/main.py`, import the new bridge methods and add a route. Update the import line:

```python
from .bridge_client import (
    close_client, get_entities, get_ha_version, get_registry_status,
    list_automations, list_scripts,
)
```

Add the route, before the static-file mount:

```python
@app.get("/api/editable")
async def editable():
    """Return all automations and scripts available for /edit."""
    automations: list[dict] = []
    scripts: list[dict] = []
    try:
        automations = await list_automations()
    except Exception as exc:
        log.warning("editable: failed to list automations: %s", exc)
    try:
        scripts = await list_scripts()
    except Exception as exc:
        log.warning("editable: failed to list scripts: %s", exc)
    return JSONResponse({"automations": automations, "scripts": scripts})
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/pytest backend/tests/test_main.py -v`
Expected: 2 passed.

- [ ] **Step 5: Commit**

```bash
git add backend/main.py backend/tests/test_main.py
git commit -m "feat(backend): GET /api/editable returns all automations + scripts"
```

---

## Task 10: Backend route — `POST /api/load-for-edit`

**Files:**
- Modify: `backend/models.py`
- Modify: `backend/main.py`
- Modify: `backend/tests/test_main.py`

- [ ] **Step 1: Add the request model**

Append to `backend/models.py`:

```python
class LoadForEditRequest(BaseModel):
    id: str
    kind: str  # "automation" | "script"
    session_id: Optional[str] = None
```

- [ ] **Step 2: Write failing test**

Append to `backend/tests/test_main.py`:

```python
def test_load_for_edit_resets_session_and_loads_yaml(client):
    """POST /api/load-for-edit fetches YAML, resets the session, and streams an SSE response."""
    import yaml as pyyaml
    fake_config = {"id": "sunset", "alias": "Sunset Lights", "triggers": [], "actions": []}
    fake_yaml = pyyaml.safe_dump(fake_config, sort_keys=False)
    fake_yaml_no_id = pyyaml.safe_dump({k: v for k, v in fake_config.items() if k != "id"}, sort_keys=False)

    with respx.mock(base_url=settings.bridge_url) as mock:
        mock.get("/automations/sunset").mock(return_value=httpx.Response(200, json=fake_config))
        # Stub HA entities — empty list is fine, lifespan-ish behavior already runs
        mock.get("/entities", params={"domains": "light,switch,climate,cover,automation,media_player,scene,script,input_boolean"}).mock(
            return_value=httpx.Response(200, json={"entities": [], "registry_available": True})
        )

        # Patch stream_chat so we don't hit the real Anthropic API.
        from unittest.mock import patch, AsyncMock
        async def fake_stream(*_args, **_kwargs):
            yield 'data: {"text": "Loaded Sunset Lights for editing."}\n\n'

        with patch("backend.main.stream_chat", new=fake_stream):
            with client.stream("POST", "/api/load-for-edit",
                               json={"id": "sunset", "kind": "automation"}) as resp:
                assert resp.status_code == 200
                body = b"".join(resp.iter_bytes())

    text = body.decode()
    assert "Loaded Sunset Lights" in text or "session_id" in text

    # Verify session state: pending_automation populated with kind + is_existing.
    from backend import session as session_module
    assert len(session_module.sessions) == 1
    sid, sess = next(iter(session_module.sessions.items()))
    assert sess["pending_automation"]["kind"] == "automation"
    assert sess["pending_automation"]["is_existing"] is True
    assert sess["pending_automation"]["id"] == "sunset"
    # The synthetic user turn must be present in history but flagged hidden.
    assert any(m.get("hidden") and m.get("role") == "user" for m in sess["history"])
```

- [ ] **Step 3: Run test to verify it fails**

Run: `.venv/bin/pytest backend/tests/test_main.py::test_load_for_edit_resets_session_and_loads_yaml -v`
Expected: FAIL — route doesn't exist.

- [ ] **Step 4: Implement the route**

In `backend/main.py`, update the bridge_client import to also pull in the new fetchers:

```python
from .bridge_client import (
    close_client, get_entities, get_ha_version, get_registry_status,
    list_automations, list_scripts, get_automation_config, get_script_config,
)
```

Update the models import to include `LoadForEditRequest`:

```python
from .models import ChatRequest, ValidateRequest, LoadForEditRequest
```

Also add `import yaml as pyyaml` at the top if it's not already imported. (It is — from the validate route.)

Add the route, before the static-file mount:

```python
@app.post("/api/load-for-edit")
async def load_for_edit(req: LoadForEditRequest):
    """Reset the session and preload an existing automation or script for editing."""
    if req.kind not in ("automation", "script"):
        return JSONResponse({"error": "kind must be 'automation' or 'script'"}, status_code=400)

    # Fetch the current config from HA via the bridge.
    try:
        if req.kind == "automation":
            config = await get_automation_config(req.id)
        else:
            config = await get_script_config(req.id)
    except Exception as exc:
        log.error("load-for-edit: bridge fetch failed for %s/%s: %s", req.kind, req.id, exc)
        return JSONResponse({"error": f"Failed to load {req.kind} '{req.id}': {exc}"}, status_code=502)

    name = config.get("alias") or req.id
    description = config.get("description") or ""
    yaml_text = pyyaml.safe_dump(config, sort_keys=False)

    # Always start a fresh session — confirmation already happened on the frontend.
    from .session import sessions
    import uuid
    session_id = str(uuid.uuid4())
    session = {
        "history": [{
            "role": "user",
            "content": f"I want to edit my existing {req.kind} '{name}'.",
            "hidden": True,
        }],
        "pending_automation": {
            "id": req.id,
            "name": name,
            "description": description,
            "yaml": yaml_text,
            "kind": req.kind,
            "is_existing": True,
        },
    }
    sessions[session_id] = session

    entities, registry_available = await get_entities(domains=CONTEXT_DOMAINS)
    system_prompt = build_system_prompt(
        entities,
        ha_version=app.state.ha_version,
        pending_automation=session["pending_automation"],
        registry_available=registry_available,
    )

    async def event_stream():
        yield f"data: {json.dumps({'session_id': session_id})}\n\n"
        # Push the loaded automation up front so the FE shows the panel before the LLM responds.
        yield f"data: {json.dumps({'automation': session['pending_automation']})}\n\n"
        # The session history already has the synthetic user turn (hidden); strip it
        # only when sending to the model — actually we WANT it sent, since it's the trigger.
        # Reuse the standard chat stream; it reads session['history'] verbatim.
        async for chunk in stream_chat(session, system_prompt, confirmed=False):
            yield chunk
        yield "data: {\"done\": true}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")
```

- [ ] **Step 5: Make `/api/chat` strip `hidden` flag when sending to model**

Hidden messages are stored verbatim and sent to Claude (we want them in the LLM context — they're the trigger for the edit session). The `hidden` flag matters only for the frontend, which filters them out at render time. The backend should include them when constructing `messages` for the API. Check `backend/claude_client.py::stream_chat` — it does `messages = list(session["history"])`. The `hidden` key is an extra field; the Anthropic SDK ignores unknown fields on dict messages — but to be safe, strip it at send time:

In `backend/claude_client.py`, replace `messages = list(session["history"])` with:

```python
    messages = [{k: v for k, v in m.items() if k != "hidden"} for m in session["history"]]
```

- [ ] **Step 6: Run test to verify it passes**

Run: `.venv/bin/pytest backend/tests/test_main.py -v`
Expected: 3 passed (the new test plus the two from Task 9).

- [ ] **Step 7: Commit**

```bash
git add backend/main.py backend/models.py backend/claude_client.py backend/tests/test_main.py
git commit -m "feat(backend): POST /api/load-for-edit resets session, preloads YAML, streams intro"
```

---

## Task 11: Frontend — `useEditableList` hook

**Files:**
- Create: `frontend/src/hooks/useEditableList.js`

- [ ] **Step 1: Create the hook**

Create `frontend/src/hooks/useEditableList.js`:

```javascript
import { useState, useCallback, useEffect } from 'react'

/**
 * Fetches the merged list of editable automations + scripts from the backend.
 * Returns { items, loading, error, refresh }.
 *
 * `items` is a flat array, each item: { id, name, kind, last_modified }
 * — sorted by last_modified desc (most-recently-changed first).
 */
export default function useEditableList() {
  const [items, setItems] = useState([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)

  const refresh = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const resp = await fetch('/api/editable')
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
      const data = await resp.json()
      const merged = [
        ...data.automations.map(a => ({ id: a.id, name: a.alias || a.id, kind: 'automation', last_modified: a.last_modified })),
        ...data.scripts.map(s => ({ id: s.id, name: s.alias || s.id, kind: 'script', last_modified: s.last_modified })),
      ]
      merged.sort((a, b) => (b.last_modified || '').localeCompare(a.last_modified || ''))
      setItems(merged)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    refresh()
  }, [refresh])

  return { items, loading, error, refresh }
}
```

- [ ] **Step 2: Verify lint passes**

Run: `cd frontend && npx eslint src/hooks/useEditableList.js`
Expected: no errors.

- [ ] **Step 3: Commit**

```bash
git add frontend/src/hooks/useEditableList.js
git commit -m "feat(frontend): useEditableList hook — fetches /api/editable"
```

---

## Task 12: Frontend — `SlashPicker` component

**Files:**
- Create: `frontend/src/components/SlashPicker.jsx`
- Create: `frontend/src/components/SlashPicker.module.css`

- [ ] **Step 1: Create the component**

Create `frontend/src/components/SlashPicker.jsx`:

```javascript
import { useState, useEffect, useRef, useMemo } from 'react'
import { Zap, FileText } from 'lucide-react'
import styles from './SlashPicker.module.css'

/**
 * Popover that lists editable automations + scripts, filterable by query.
 *
 * Props:
 * - items: [{ id, name, kind, last_modified }]
 * - query: string — text after "/edit " in the input (or whole text if just "/")
 * - onPick(item): called when user selects an item (Enter or click)
 * - onClose(): called when user dismisses (Esc or click outside)
 */
export default function SlashPicker({ items, query, onPick, onClose }) {
  const [highlightIdx, setHighlightIdx] = useState(0)
  const containerRef = useRef(null)

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return items
    return items.filter(it =>
      it.name.toLowerCase().includes(q) || it.id.toLowerCase().includes(q)
    )
  }, [items, query])

  // Reset highlight when filter changes
  useEffect(() => { setHighlightIdx(0) }, [query])

  // Keyboard nav — listen on document so input keystrokes still focus the input
  useEffect(() => {
    const onKey = (e) => {
      if (e.key === 'ArrowDown') {
        e.preventDefault()
        setHighlightIdx(i => Math.min(i + 1, filtered.length - 1))
      } else if (e.key === 'ArrowUp') {
        e.preventDefault()
        setHighlightIdx(i => Math.max(i - 1, 0))
      } else if (e.key === 'Enter') {
        e.preventDefault()
        if (filtered[highlightIdx]) onPick(filtered[highlightIdx])
      } else if (e.key === 'Escape') {
        e.preventDefault()
        onClose()
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [filtered, highlightIdx, onPick, onClose])

  // Click outside closes
  useEffect(() => {
    const onClick = (e) => {
      if (containerRef.current && !containerRef.current.contains(e.target)) {
        onClose()
      }
    }
    document.addEventListener('mousedown', onClick)
    return () => document.removeEventListener('mousedown', onClick)
  }, [onClose])

  if (filtered.length === 0) {
    return (
      <div className={styles.popover} ref={containerRef}>
        <div className={styles.empty}>
          {items.length === 0 ? 'No automations or scripts found.' : `No matches for "${query}".`}
        </div>
      </div>
    )
  }

  return (
    <div className={styles.popover} ref={containerRef}>
      {filtered.map((item, i) => (
        <button
          key={`${item.kind}-${item.id}`}
          type="button"
          className={`${styles.row} ${i === highlightIdx ? styles.highlighted : ''}`}
          onMouseEnter={() => setHighlightIdx(i)}
          onClick={() => onPick(item)}
        >
          <span className={styles.icon}>
            {item.kind === 'script' ? <FileText size={13} /> : <Zap size={13} />}
          </span>
          <span className={styles.name}>{item.name}</span>
          <span className={styles.badge}>{item.kind}</span>
        </button>
      ))}
    </div>
  )
}
```

- [ ] **Step 2: Create the CSS module**

Create `frontend/src/components/SlashPicker.module.css`:

```css
.popover {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 100%;
  margin-bottom: 8px;
  background: #181818;
  border: 1px solid #3a3a3a;
  border-radius: 8px;
  box-shadow: 0 12px 32px rgba(0, 0, 0, 0.6);
  padding: 4px;
  max-height: 320px;
  overflow-y: auto;
  z-index: 50;
}

.row {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 8px 10px;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: inherit;
  font-size: 13px;
  text-align: left;
  cursor: pointer;
}

.row:hover,
.row.highlighted {
  background: #2a2f55;
  color: #e8ecff;
}

.icon { opacity: 0.7; }
.name { flex: 1; }

.badge {
  background: #333;
  padding: 2px 8px;
  border-radius: 4px;
  font-size: 10px;
  opacity: 0.85;
  text-transform: lowercase;
}

.empty {
  padding: 16px;
  text-align: center;
  font-size: 12px;
  opacity: 0.6;
}
```

- [ ] **Step 3: Verify lint passes**

Run: `cd frontend && npx eslint src/components/SlashPicker.jsx`
Expected: no errors.

- [ ] **Step 4: Commit**

```bash
git add frontend/src/components/SlashPicker.jsx frontend/src/components/SlashPicker.module.css
git commit -m "feat(frontend): SlashPicker popover with keyboard nav + filter"
```

---

## Task 13: Frontend — `ConfirmModal` component

**Files:**
- Create: `frontend/src/components/ConfirmModal.jsx`
- Create: `frontend/src/components/ConfirmModal.module.css`

- [ ] **Step 1: Create the component**

Create `frontend/src/components/ConfirmModal.jsx`:

```javascript
import { useEffect } from 'react'
import styles from './ConfirmModal.module.css'

/**
 * Generic confirmation modal. Renders nothing when `open` is false.
 *
 * Props:
 * - open: boolean
 * - title: string
 * - body: string | ReactNode
 * - confirmLabel: string (default "Confirm")
 * - cancelLabel: string (default "Cancel")
 * - onConfirm(): user clicked confirm
 * - onCancel(): user clicked cancel or hit Esc
 */
export default function ConfirmModal({
  open,
  title,
  body,
  confirmLabel = 'Confirm',
  cancelLabel = 'Cancel',
  onConfirm,
  onCancel,
}) {
  useEffect(() => {
    if (!open) return
    const onKey = (e) => {
      if (e.key === 'Escape') onCancel()
      if (e.key === 'Enter') onConfirm()
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [open, onCancel, onConfirm])

  if (!open) return null

  return (
    <div className={styles.overlay} onClick={onCancel}>
      <div className={styles.modal} onClick={e => e.stopPropagation()}>
        <h3 className={styles.title}>{title}</h3>
        <div className={styles.body}>{body}</div>
        <div className={styles.actions}>
          <button type="button" className={styles.cancelBtn} onClick={onCancel}>{cancelLabel}</button>
          <button type="button" className={styles.confirmBtn} onClick={onConfirm}>{confirmLabel}</button>
        </div>
      </div>
    </div>
  )
}
```

- [ ] **Step 2: Create the CSS**

Create `frontend/src/components/ConfirmModal.module.css`:

```css
.overlay {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.55);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 100;
}

.modal {
  background: #181818;
  border: 1px solid #3a3a3a;
  border-radius: 10px;
  padding: 20px 22px;
  min-width: 320px;
  max-width: 460px;
  box-shadow: 0 20px 50px rgba(0, 0, 0, 0.7);
}

.title {
  margin: 0 0 8px;
  font-size: 15px;
  font-weight: 600;
}

.body {
  font-size: 13px;
  opacity: 0.85;
  line-height: 1.5;
  margin-bottom: 18px;
}

.actions {
  display: flex;
  gap: 8px;
  justify-content: flex-end;
}

.cancelBtn,
.confirmBtn {
  padding: 7px 14px;
  border-radius: 6px;
  border: 1px solid #3a3a3a;
  font-size: 12px;
  cursor: pointer;
}

.cancelBtn {
  background: transparent;
  color: inherit;
}
.cancelBtn:hover { background: #2a2a2a; }

.confirmBtn {
  background: #6b7cff;
  color: white;
  border-color: #6b7cff;
}
.confirmBtn:hover { background: #5a6cef; }
```

- [ ] **Step 3: Verify lint passes**

Run: `cd frontend && npx eslint src/components/ConfirmModal.jsx`
Expected: no errors.

- [ ] **Step 4: Commit**

```bash
git add frontend/src/components/ConfirmModal.jsx frontend/src/components/ConfirmModal.module.css
git commit -m "feat(frontend): reusable ConfirmModal component"
```

---

## Task 14: Frontend — extend `useChat` with `loadExistingForEdit` and hidden-message filtering

**Files:**
- Modify: `frontend/src/hooks/useChat.js`

- [ ] **Step 1: Add `loadExistingForEdit` function**

In `frontend/src/hooks/useChat.js`, inside the `useChat` hook, add a new function before the `confirm` callback definition:

```javascript
  const loadExistingForEdit = useCallback(async ({ id, kind }) => {
    setError(null)
    setIsLoading(true)
    setIsStreaming(false)

    // Reset all session-local state — this IS a new session.
    setMessages([])
    setPendingAutomation(null)
    sessionIdRef.current = null
    editedYamlRef.current = null

    abortRef.current = new AbortController()

    try {
      const resp = await fetch('/api/load-for-edit', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id, kind }),
        signal: abortRef.current.signal,
      })

      if (!resp.ok) {
        const text = await resp.text()
        throw new Error(`Server error ${resp.status}: ${text}`)
      }

      const reader = resp.body.getReader()
      const decoder = new TextDecoder()
      let assistantText = ''
      let buffer = ''
      let assistantPushed = false

      while (true) {
        const { done, value } = await reader.read()
        if (done) break

        buffer += decoder.decode(value, { stream: true })
        const lines = buffer.split('\n')
        buffer = lines.pop()

        for (const line of lines) {
          if (!line.startsWith('data: ')) continue
          try {
            const data = JSON.parse(line.slice(6))
            if (data.session_id) sessionIdRef.current = data.session_id
            if (data.automation) {
              editedYamlRef.current = null
              setPendingAutomation(data.automation)
            }
            if (data.text) {
              assistantText += data.text
              if (!assistantPushed) {
                setMessages([{ role: 'assistant', content: assistantText, isStreaming: true }])
                assistantPushed = true
                setIsLoading(false)
                setIsStreaming(true)
              } else {
                setMessages([{ role: 'assistant', content: assistantText, isStreaming: true }])
              }
            }
            if (data.done) {
              setMessages(prev => prev.length
                ? [{ ...prev[0], isStreaming: false }]
                : prev
              )
            }
          } catch {
            // skip malformed
          }
        }
      }
    } catch (err) {
      if (err.name !== 'AbortError') {
        setError(err.message)
      }
    } finally {
      setIsLoading(false)
      setIsStreaming(false)
      abortRef.current = null
    }
  }, [])
```

- [ ] **Step 2: Export `loadExistingForEdit` from the hook**

In the same file, add `loadExistingForEdit` to the returned object:

```javascript
  return {
    messages,
    isLoading,
    isStreaming,
    isConfirming,
    pendingAutomation,
    error,
    send,
    confirm,
    dismissAutomation,
    updateEditedYaml,
    reset,
    loadExistingForEdit,
  }
```

- [ ] **Step 3: Verify lint passes**

Run: `cd frontend && npx eslint src/hooks/useChat.js`
Expected: no errors.

- [ ] **Step 4: Commit**

```bash
git add frontend/src/hooks/useChat.js
git commit -m "feat(frontend): useChat.loadExistingForEdit consumes /api/load-for-edit SSE"
```

---

## Task 15: Frontend — wire `SlashPicker` + `ConfirmModal` into `ChatInput`

**Files:**
- Modify: `frontend/src/components/ChatInput.jsx`
- Modify: `frontend/src/components/ChatInput.module.css`
- Modify: `frontend/src/App.jsx`

- [ ] **Step 1: Update `ChatInput.jsx`**

Replace `frontend/src/components/ChatInput.jsx` with:

```javascript
import { useState, useRef, useEffect } from 'react'
import { Send, Mic, MicOff, Square } from 'lucide-react'
import SlashPicker from './SlashPicker'
import ConfirmModal from './ConfirmModal'
import useEditableList from '../hooks/useEditableList'
import styles from './ChatInput.module.css'

const SLASH_EDIT_PREFIX = /^\/(edit\b ?|\b)/i

export default function ChatInput({
  onSend,
  onLoadForEdit,
  disabled,
  isDeploying,
  isListening,
  onStartListening,
  onStopListening,
  hasRecognition,
}) {
  const [text, setText] = useState('')
  const [pendingItem, setPendingItem] = useState(null)
  const inputRef = useRef(null)
  const wrapperRef = useRef(null)
  const editable = useEditableList()

  useEffect(() => {
    if (!disabled) inputRef.current?.focus()
  }, [disabled])

  const showPicker = text.startsWith('/') && !pendingItem

  // Refresh the editable list each time the picker is about to open.
  useEffect(() => {
    if (showPicker) editable.refresh()
    // editable.refresh is stable (useCallback with []), safe to omit
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [showPicker])

  const filterQuery = (() => {
    if (!text.startsWith('/')) return ''
    const m = text.match(/^\/(edit)?\s*(.*)$/i)
    return m ? (m[2] || '') : ''
  })()

  const handleSubmit = (e) => {
    e?.preventDefault()
    const trimmed = text.trim()
    if (!trimmed || disabled) return
    // If the picker is open and a slash command is in flight, do NOT send as chat.
    // The picker handles Enter via its own listener and calls onPick.
    if (showPicker) return
    onSend(trimmed)
    setText('')
  }

  const handleKeyDown = (e) => {
    if (showPicker) {
      // Picker owns these keys — don't let the form submit on Enter.
      if (['ArrowDown', 'ArrowUp', 'Enter', 'Escape'].includes(e.key)) return
    }
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      handleSubmit(e)
    }
  }

  const handlePick = (item) => {
    setPendingItem(item)
  }

  const handleClosePicker = () => {
    // User dismissed — clear the slash text so the picker hides.
    setText('')
  }

  const handleConfirmEdit = async () => {
    const item = pendingItem
    setPendingItem(null)
    setText('')
    await onLoadForEdit({ id: item.id, kind: item.kind })
  }

  const handleCancelEdit = () => {
    setPendingItem(null)
    // Keep the slash text so the user can pick again or type more.
  }

  return (
    <>
      <form className={styles.form} onSubmit={handleSubmit}>
        <div className={styles.inputWrapper} ref={wrapperRef}>
          {showPicker && (
            <SlashPicker
              items={editable.items}
              query={filterQuery}
              onPick={handlePick}
              onClose={handleClosePicker}
            />
          )}
          <textarea
            ref={inputRef}
            className={styles.input}
            value={text}
            onChange={(e) => setText(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder={
              isListening ? 'Listening...'
              : isDeploying ? 'Deploying to Home Assistant — please wait…'
              : disabled ? 'Waiting for response…'
              : 'Describe an automation, or type / to edit an existing one…'
            }
            disabled={disabled}
            rows={1}
          />
          <div className={styles.buttons}>
            {hasRecognition && (
              <button
                type="button"
                className={`${styles.btn} ${isListening ? styles.listening : ''}`}
                onClick={isListening ? onStopListening : onStartListening}
                title={isListening ? 'Stop listening' : 'Voice input'}
              >
                {isListening ? <Square size={14} /> : <Mic size={14} />}
              </button>
            )}
            <button
              type="submit"
              className={`${styles.btn} ${styles.sendBtn}`}
              disabled={!text.trim() || disabled || showPicker}
            >
              <Send size={14} />
            </button>
          </div>
        </div>
        <p className={styles.hint}>
          {isDeploying ? 'Writing to Home Assistant and reloading…' : 'Press Enter to send · Shift+Enter for new line · / to edit existing'}
        </p>
      </form>

      <ConfirmModal
        open={!!pendingItem}
        title={pendingItem ? `Start editing '${pendingItem.name}'?` : ''}
        body="Your current chat will be cleared. This cannot be undone."
        confirmLabel="Start editing"
        cancelLabel="Cancel"
        onConfirm={handleConfirmEdit}
        onCancel={handleCancelEdit}
      />
    </>
  )
}
```

- [ ] **Step 2: Update `ChatInput.module.css`**

In `frontend/src/components/ChatInput.module.css`, ensure the wrapper has `position: relative` so the picker can position itself with `position: absolute`. Look for `.inputWrapper` and add (or confirm) the line:

```css
.inputWrapper {
  position: relative;
  /* keep all existing properties */
}
```

If `.inputWrapper` doesn't exist or has different name, mirror the change to whatever wraps the textarea — the SlashPicker uses `position: absolute` with `bottom: 100%`.

- [ ] **Step 3: Wire `onLoadForEdit` from `App.jsx`**

In `frontend/src/App.jsx`, find the `<ChatInput ...>` JSX (around line 124) and add the `onLoadForEdit` prop:

```jsx
      <ChatInput
        onSend={chat.send}
        onLoadForEdit={chat.loadExistingForEdit}
        disabled={chat.isLoading || chat.isStreaming}
        isDeploying={chat.isConfirming}
        isListening={voice.isListening}
        onStartListening={voice.startListening}
        onStopListening={voice.stopListening}
        hasRecognition={voice.hasRecognition}
      />
```

- [ ] **Step 4: Verify lint passes**

Run: `cd frontend && npx eslint src/components/ChatInput.jsx src/App.jsx`
Expected: no errors.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/components/ChatInput.jsx frontend/src/components/ChatInput.module.css frontend/src/App.jsx
git commit -m "feat(frontend): wire SlashPicker + ConfirmModal into ChatInput"
```

---

## Task 16: Frontend — branch `AutomationPanel` on `kind` and `is_existing`

**Files:**
- Modify: `frontend/src/components/AutomationPanel.jsx`

- [ ] **Step 1: Compute kind-aware labels in the component**

In `frontend/src/components/AutomationPanel.jsx`, inside the component before the `return` statement, compute the labels:

```javascript
  const kind = automation.kind || 'automation'
  const isExisting = !!automation.is_existing
  const titleLabel = isExisting
    ? `Editing · ${automation.name || automation.id}`
    : (automation.name || (kind === 'script' ? 'Proposed Script' : 'Proposed Automation'))
  const badgeLabel = isExisting
    ? (isDirty ? 'Editing existing · unsaved' : 'Editing existing')
    : (isDirty ? 'Edited locally' : 'Ready to deploy')
  const filenameLabel = kind === 'script' ? 'script.yaml' : 'automation.yaml'
  const deployLabel = isExisting
    ? `Update ${kind} in Home Assistant`
    : `Deploy ${kind} to Home Assistant`
```

(Compute these AFTER the existing `const isDirty = yaml !== automation.yaml` line so `isDirty` is defined.)

- [ ] **Step 2: Use the computed labels in the JSX**

Replace the existing literals in the JSX:

- `<h3 className={styles.title}>{automation.name || 'Proposed Automation'}</h3>` → `<h3 className={styles.title}>{titleLabel}</h3>`
- `{isDirty ? 'Edited locally' : 'Ready to deploy'}` → `{badgeLabel}`
- `<span className={styles.filename}>automation.yaml</span>` → `<span className={styles.filename}>{filenameLabel}</span>`
- The deploy button label inside the `isConfirming` ternary, replace `'Deploy to Home Assistant'` with `deployLabel`. The full block:

```jsx
        <button
          className={styles.deployBtn}
          onClick={onConfirm}
          disabled={isConfirming}
        >
          {isConfirming
            ? <><span className={styles.spinner} /> Deploying…</>
            : <><Rocket size={14} /> {deployLabel}</>
          }
        </button>
```

- [ ] **Step 3: Verify lint passes**

Run: `cd frontend && npx eslint src/components/AutomationPanel.jsx`
Expected: no errors.

- [ ] **Step 4: Commit**

```bash
git add frontend/src/components/AutomationPanel.jsx
git commit -m "feat(frontend): AutomationPanel branches on kind + is_existing"
```

---

## Task 17: Frontend — `EmptyState` hint

**Files:**
- Modify: `frontend/src/components/EmptyState.jsx`
- Modify: `frontend/src/components/EmptyState.module.css`

- [ ] **Step 1: Add the hint to `EmptyState.jsx`**

In `frontend/src/components/EmptyState.jsx`, add a small footer line after the suggestions block, before the closing `</div>` of `.container`:

```jsx
      <p className={styles.editHint}>
        Tip: type <kbd className={styles.kbd}>/</kbd> to edit an existing automation or script.
      </p>
```

- [ ] **Step 2: Add the styles**

Append to `frontend/src/components/EmptyState.module.css`:

```css
.editHint {
  margin-top: 24px;
  font-size: 11px;
  opacity: 0.55;
  text-align: center;
}

.kbd {
  background: #2a2a2a;
  padding: 1px 6px;
  border-radius: 4px;
  font-size: 10px;
  font-family: ui-monospace, SFMono-Regular, monospace;
  border: 1px solid #3a3a3a;
}
```

- [ ] **Step 3: Verify lint passes**

Run: `cd frontend && npx eslint src/components/EmptyState.jsx`
Expected: no errors.

- [ ] **Step 4: Commit**

```bash
git add frontend/src/components/EmptyState.jsx frontend/src/components/EmptyState.module.css
git commit -m "feat(frontend): EmptyState hint about / slash command"
```

---

## Task 18: Frontend — filter `hidden` messages on render (defensive)

**Files:**
- Modify: `frontend/src/App.jsx`

The backend already only sends streamed `text` chunks (not raw history), so no `hidden` messages reach the frontend in normal flow. But the `useChat` hook stores assistant turns from streaming. To be defensive and to support a future "load history" route, filter `hidden` at render time.

- [ ] **Step 1: Filter on render in `App.jsx`**

In `frontend/src/App.jsx`, locate the `chat.messages.map(...)` call (around line 113) and update it to filter:

```jsx
            {chat.messages.filter(m => !m.hidden).map((msg, i) => (
              <ChatMessage key={i} {...msg} />
            ))}
```

Also update `isEmpty` to consider only visible messages:

```javascript
  const isEmpty = chat.messages.filter(m => !m.hidden).length === 0
```

- [ ] **Step 2: Verify lint passes**

Run: `cd frontend && npx eslint src/App.jsx`
Expected: no errors.

- [ ] **Step 3: Commit**

```bash
git add frontend/src/App.jsx
git commit -m "feat(frontend): filter hidden messages from chat render"
```

---

## Task 19: End-to-end manual verification

This task has no code changes — it confirms the integrated flow against a running stack.

- [ ] **Step 1: Build everything**

Run from repo root: `just build`
Expected: Go binary builds, frontend builds to `frontend-dist/`, no errors.

- [ ] **Step 2: Run the full backend test suite**

Run: `.venv/bin/pytest backend/tests/ -v`
Expected: all tests pass (smoke + bridge_client + tools + context_builder + main).

- [ ] **Step 3: Run the bridge test suite**

Run: `cd ha-bridge && go test ./...`
Expected: all tests pass.

- [ ] **Step 4: Boot the dev stack**

In one terminal: `just dev`
Expected: bridge on :8080, backend on :8000, Vite on :5173. No errors.

- [ ] **Step 5: Verify `/edit` end-to-end in the browser**

Open http://localhost:5173. Verify:

1. The empty state shows the `Tip: type / to edit…` line.
2. Type `/` in the chat input — the picker pops up above with all your automations + scripts. Each row shows kind badge + name.
3. Type `/edit sun` — list filters to entries containing "sun".
4. Press `↓` then `Enter` — confirmation modal appears: *"Start editing 'X'? Your current chat will be cleared."*
5. Click Cancel — modal closes, slash text remains, picker is still open.
6. Click an item, then click Confirm — chat clears, AutomationPanel opens with the entity's current YAML, header reads `Editing · <name>`, badge reads `Editing existing`, deploy button reads `Update automation in Home Assistant` (or `Update script ...` for scripts).
7. The chat shows a single assistant message (the LLM's intro) — no synthetic user turn visible.
8. Ask Claude to make a change (e.g., "make the trigger fire 30 minutes earlier"). It should `propose_automation` (or `propose_script`) and the panel should update; deploying should overwrite the existing entry in HA.

- [ ] **Step 6: Confirm overwrite semantics in HA**

After Step 5.8 deploys, refresh Home Assistant's automations/scripts list. The id should be unchanged, and the entry should reflect the new YAML — not a duplicate with a new id.

- [ ] **Step 7: Final commit (optional)**

If anything required a small fix during verification, commit it with a descriptive message. Otherwise, the feature is complete — the previous task commits are the final state.

---

## Self-Review Notes (already addressed)

- **Spec coverage:** Every section of the spec maps to tasks above — Go bridge endpoints (Tasks 1-5), `bridge_client` extensions (6), tools (7), system prompt (8), `/api/editable` (9), `/api/load-for-edit` (10), `useEditableList` (11), `SlashPicker` (12), `ConfirmModal` (13), `useChat.loadExistingForEdit` (14), `ChatInput` integration (15), `AutomationPanel` branching (16), `EmptyState` hint (17), hidden-message filter (18). End-to-end verification in Task 19.
- **Type consistency:** `pending_automation` shape is consistently `{id, name, description, yaml, kind, is_existing}` across `tools.py` (Task 7), `context_builder.py` (Task 8), `/api/load-for-edit` (Task 10), and the frontend (`useChat`, `AutomationPanel`).
- **Tool naming:** `propose_script` / `create_script` mirrored to `propose_automation` / `create_automation`. The dispatcher checks `pending_automation.kind` and rejects cross-kind calls.
- **No frontend automated tests:** documented as a deliberate scope choice — manual browser verification in Task 19. A follow-up plan can introduce vitest.
