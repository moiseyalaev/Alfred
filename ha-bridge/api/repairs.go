package api

import (
	"encoding/json"
	"net/http"
)

// Repair restarts an integration, an app or Home Assistant: POST /repairs
// {"action": "reload_integration", "target": "<entry id>"}. The backend asks the user first.
func (h *Handler) Repair(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	var req struct {
		Action string `json:"action"`
		Target string `json:"target"`
	}
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		http.Error(w, "invalid body", http.StatusBadRequest)
		return
	}
	result, err := h.client.Repair(req.Action, req.Target)
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadGateway)
		return
	}
	writeJSON(w, http.StatusOK, result)
}
