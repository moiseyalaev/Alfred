package api

import (
	"encoding/json"
	"net/http"
)

// Understand says what HA's own voice assistant makes of a sentence:
// POST /understand {"text": "..."}. Nothing is carried out.
func (h *Handler) Understand(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	var req struct {
		Text string `json:"text"`
	}
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil || req.Text == "" {
		http.Error(w, "text is required", http.StatusBadRequest)
		return
	}
	if h.client == nil {
		http.Error(w, "ha client unavailable", http.StatusBadGateway)
		return
	}
	answer, err := h.client.Understand(req.Text)
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadGateway)
		return
	}
	writeJSON(w, http.StatusOK, answer)
}
