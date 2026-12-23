package api

import (
	"encoding/json"
	"net/http"
)

// listServices returns the names of every action HA offers, by domain: GET /services.
func (h *Handler) listServices(w http.ResponseWriter) {
	if h.client == nil {
		http.Error(w, "ha client unavailable", http.StatusBadGateway)
		return
	}
	services, err := h.client.FetchServices()
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadGateway)
		return
	}
	writeJSON(w, http.StatusOK, services)
}

// Check says whether HA could load the triggers, conditions and actions in the
// body: POST /check {"triggers": [...], "actions": [...]}. It saves nothing.
func (h *Handler) Check(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	var parts map[string]any
	if err := json.NewDecoder(r.Body).Decode(&parts); err != nil {
		http.Error(w, "invalid body", http.StatusBadRequest)
		return
	}
	if h.client == nil {
		http.Error(w, "ha client unavailable", http.StatusBadGateway)
		return
	}
	answer, err := h.client.CheckConfig(parts)
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadGateway)
		return
	}
	writeJSON(w, http.StatusOK, answer)
}
