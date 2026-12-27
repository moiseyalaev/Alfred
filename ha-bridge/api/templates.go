package api

import (
	"encoding/json"
	"net/http"
)

const maxTemplates = 20

// Templates renders templates on the current states:
// POST /templates {"templates": ["{{ ... }}"], "variables": {...}}. It changes nothing.
func (h *Handler) Templates(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	var body struct {
		Templates []string       `json:"templates"`
		Variables map[string]any `json:"variables"`
	}
	if err := json.NewDecoder(r.Body).Decode(&body); err != nil || len(body.Templates) == 0 || len(body.Templates) > maxTemplates {
		http.Error(w, "invalid body", http.StatusBadRequest)
		return
	}
	if h.client == nil {
		http.Error(w, "ha client unavailable", http.StatusBadGateway)
		return
	}
	answers, err := h.client.RenderTemplates(body.Templates, body.Variables)
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadGateway)
		return
	}
	writeJSON(w, http.StatusOK, answers)
}
