package api

import (
	"encoding/json"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/moiseyalaev/ha-bridge/ha"
)

type Handler struct {
	cache         *ha.Cache
	registryCache *ha.RegistryCache
	client        *ha.Client
}

func NewHandler(cache *ha.Cache, registryCache *ha.RegistryCache, client *ha.Client) *Handler {
	return &Handler{cache: cache, registryCache: registryCache, client: client}
}

func (h *Handler) Health(w http.ResponseWriter, r *http.Request) {
	stale := h.cache.IsStale()
	status := "ok"
	if stale {
		status = "stale"
	}
	registryStatus := "unavailable"
	if h.registryCache.IsReady() {
		registryStatus = "ok"
	}
	writeJSON(w, http.StatusOK, map[string]string{
		"status":          status,
		"registry_status": registryStatus,
	})
}

func (h *Handler) Entities(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}

	entities := h.cache.All()

	// ?domains=light,switch,climate — filter to specific domains if provided
	if raw := r.URL.Query().Get("domains"); raw != "" {
		allowed := make(map[string]bool)
		for _, d := range strings.Split(raw, ",") {
			allowed[strings.TrimSpace(d)] = true
		}
		filtered := entities[:0]
		for _, e := range entities {
			domain := strings.SplitN(e.EntityID, ".", 2)[0]
			if allowed[domain] {
				filtered = append(filtered, e)
			}
		}
		entities = filtered
	}

	enriched := make([]ha.EnrichedEntity, 0, len(entities))
	for _, e := range entities {
		enriched = append(enriched, h.registryCache.WithRegistry(e))
	}

	writeJSON(w, http.StatusOK, map[string]interface{}{
		"registry_available": h.registryCache.IsReady(),
		"entities":           enriched,
	})
}

func (h *Handler) EntityByID(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	id := strings.TrimPrefix(r.URL.Path, "/entities/")
	if id == "" {
		http.Error(w, "entity_id required", http.StatusBadRequest)
		return
	}
	entity, ok := h.cache.Get(id)
	if !ok {
		http.Error(w, "not found", http.StatusNotFound)
		return
	}
	writeJSON(w, http.StatusOK, h.registryCache.WithRegistry(entity))
}

type writeAutomationRequest struct {
	ID     string                 `json:"id"`
	Config map[string]interface{} `json:"config"`
}

func (h *Handler) WriteAutomation(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	var req writeAutomationRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		http.Error(w, "invalid body", http.StatusBadRequest)
		return
	}
	if req.ID == "" || len(req.Config) == 0 {
		http.Error(w, "id and config are required", http.StatusBadRequest)
		return
	}
	if err := h.client.WriteAutomation(req.ID, req.Config); err != nil {
		http.Error(w, err.Error(), http.StatusBadGateway)
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"status": "written"})
}

func (h *Handler) Version(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	version, err := h.client.FetchVersion()
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadGateway)
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"version": version})
}

// Home returns the location and time zone, which time and sun triggers depend on.
func (h *Handler) Home(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	home, err := h.client.FetchHome()
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadGateway)
		return
	}
	writeJSON(w, http.StatusOK, home)
}

// Users returns the people who can sign in to Home Assistant, and who is an administrator.
func (h *Handler) Users(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	users, err := h.client.FetchUsers()
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadGateway)
		return
	}
	writeJSON(w, http.StatusOK, users)
}

func writeJSON(w http.ResponseWriter, code int, v interface{}) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	json.NewEncoder(w).Encode(v)
}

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

// ListAutomations returns automations from the entity cache as
// [{id, alias, state, last_modified}], stripping the "automation." prefix from id.
func (h *Handler) ListAutomations(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	out := listByDomain(h.cache.All(), "automation", h.registryCache)
	writeJSON(w, http.StatusOK, out)
}

// ListScripts returns scripts from the entity cache as [{id, alias, state, last_modified}].
func (h *Handler) ListScripts(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	out := listByDomain(h.cache.All(), "script", h.registryCache)
	writeJSON(w, http.StatusOK, out)
}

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

// listByDomain projects cached entities for a single domain into the
// {id, alias, state, last_modified} shape used by the editable-list endpoints.
func listByDomain(entities []ha.Entity, domain string, reg *ha.RegistryCache) []map[string]interface{} {
	prefix := domain + "."
	out := make([]map[string]interface{}, 0)
	for _, e := range entities {
		if !strings.HasPrefix(e.EntityID, prefix) {
			continue
		}
		// Scripts are keyed by their registry unique_id (the config key, which survives
		// entity renames), falling back to the entity name; automations and scenes by their `id` attribute.
		id := strings.TrimPrefix(e.EntityID, prefix)
		if uid := reg.UniqueID(e.EntityID); domain == "script" && uid != "" {
			id = uid
		}
		if domain != "script" {
			configID, _ := e.Attributes["id"].(string)
			if configID == "" {
				continue // no config id (e.g. YAML-only, or a scene from a Hue bridge) — can't be edited via the API
			}
			id = configID
		}
		alias, _ := e.Attributes["friendly_name"].(string)
		out = append(out, map[string]interface{}{
			"id":            id,
			"alias":         alias,
			"state":         e.State,
			"last_modified": e.LastChanged,
		})
	}
	return out
}

// Resolve maps an entity registry id or device id (as used in device
// triggers/conditions) to readable entity ids.
func (h *Handler) Resolve(w http.ResponseWriter, r *http.Request) {
	id := strings.TrimPrefix(r.URL.Path, "/resolve/")
	if id == "" {
		http.Error(w, "id required", http.StatusBadRequest)
		return
	}
	res, ok := h.registryCache.Resolve(id)
	if !ok {
		http.Error(w, "not found", http.StatusNotFound)
		return
	}
	writeJSON(w, http.StatusOK, res)
}

const maxHistoryHours = 10 * 24 // as much as HA keeps by default

// History proxies HA state history: GET /history?entity_id=a,b&hours=24
func (h *Handler) History(w http.ResponseWriter, r *http.Request) {
	ids := strings.Split(r.URL.Query().Get("entity_id"), ",")
	if ids[0] == "" {
		http.Error(w, "entity_id required", http.StatusBadRequest)
		return
	}
	if h.client == nil {
		http.Error(w, "ha client unavailable", http.StatusBadGateway)
		return
	}
	body, err := h.client.FetchHistory(ids, lookback(r))
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadGateway)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	w.Write(body)
}

// lookback turns the request's ?hours=, which can be a fraction, into a start time, 24 hours ago by default.
func lookback(r *http.Request) time.Time {
	hours, err := strconv.ParseFloat(r.URL.Query().Get("hours"), 64)
	if err != nil || !(hours > 0) { // also NaN
		hours = 24
	}
	return time.Now().Add(-time.Duration(min(hours, maxHistoryHours) * float64(time.Hour)))
}

// Logbook proxies HA's logbook, which says what caused each state change:
// GET /logbook?entity_id=a,b&hours=24, and &until=12 to leave out the last 12 hours.
func (h *Handler) Logbook(w http.ResponseWriter, r *http.Request) {
	ids := strings.Split(r.URL.Query().Get("entity_id"), ",")
	if ids[0] == "" {
		http.Error(w, "entity_id required", http.StatusBadRequest)
		return
	}
	if h.client == nil {
		http.Error(w, "ha client unavailable", http.StatusBadGateway)
		return
	}
	until := time.Now()
	if hours, err := strconv.ParseFloat(r.URL.Query().Get("until"), 64); err == nil && hours > 0 {
		until = until.Add(-time.Duration(min(hours, maxHistoryHours) * float64(time.Hour)))
	}
	body, err := h.client.FetchLogbook(ids, lookback(r), until)
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadGateway)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	w.Write(body)
}

// ActionCalls returns the actions HA was asked to do, and by what: GET /action-calls?hours=24.
func (h *Handler) ActionCalls(w http.ResponseWriter, r *http.Request) {
	if h.client == nil {
		http.Error(w, "ha client unavailable", http.StatusBadGateway)
		return
	}
	calls, err := h.client.FetchActionCalls(lookback(r))
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadGateway)
		return
	}
	writeJSON(w, http.StatusOK, calls)
}

// Traces returns HA's stored execution traces for one automation or script:
// GET /traces?domain=automation&id=123. Without an id, one short line per run of all of them.
func (h *Handler) Traces(w http.ResponseWriter, r *http.Request) {
	domain, id := r.URL.Query().Get("domain"), r.URL.Query().Get("id")
	if domain != "automation" && domain != "script" {
		http.Error(w, "domain must be automation or script", http.StatusBadRequest)
		return
	}
	if h.client == nil {
		http.Error(w, "ha client unavailable", http.StatusBadGateway)
		return
	}
	traces, err := h.client.FetchTraces(domain, id)
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadGateway)
		return
	}
	writeJSON(w, http.StatusOK, traces)
}
