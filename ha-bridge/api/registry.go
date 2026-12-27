package api

import (
	"encoding/json"
	"errors"
	"net/http"

	"github.com/moiseyalaev/ha-bridge/ha"
)

// Registry reads or changes how the home is organized.
// GET /registry returns the floors, areas, devices and entities.
// POST /registry {"changes": [{"command": "device_registry/update", "fields": {...}}]} answers
// {"done": 1, "error": ""}: how many changes were made, and why HA refused the next one. The
// backend decides which changes need the user's yes first.
func (h *Handler) Registry(w http.ResponseWriter, r *http.Request) {
	switch r.Method {
	case http.MethodGet:
		found, err := h.client.FetchRegistry()
		if err != nil {
			http.Error(w, err.Error(), http.StatusBadGateway)
			return
		}
		writeJSON(w, http.StatusOK, found)
	case http.MethodPost:
		var req struct {
			Changes []ha.RegistryChange `json:"changes"`
		}
		if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
			http.Error(w, "invalid body", http.StatusBadRequest)
			return
		}
		done, err := h.client.ChangeRegistry(req.Changes, h.registryCache)
		if errors.Is(err, ha.ErrNotARegistryChange) {
			http.Error(w, err.Error(), http.StatusBadRequest)
			return
		}
		reason := ""
		if err != nil {
			reason = err.Error()
		}
		writeJSON(w, http.StatusOK, map[string]any{"done": done, "error": reason})
	default:
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
	}
}
