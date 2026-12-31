package api

import (
	"encoding/json"
	"net/http"

	"github.com/moiseyalaev/ha-bridge/ha"
)

type callServiceRequest struct {
	Domain    string                 `json:"domain"`
	Service   string                 `json:"service"`
	EntityIDs []string               `json:"entity_ids"`
	Data      map[string]interface{} `json:"data"`
	Expect    *ha.Expectation        `json:"expect"` // null if there is no telling
}

// CallService changes device states: POST /services
// {"domain": "light", "service": "turn_on", "entity_ids": [...], "data": {...}}.
// It answers with the entities' states after the call. The backend decides which
// calls are allowed and which need the user's confirmation first.
// GET /services lists what there is to call.
func (h *Handler) CallService(w http.ResponseWriter, r *http.Request) {
	if r.Method == http.MethodGet {
		h.listServices(w)
		return
	}
	if r.Method != http.MethodPost {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	var req callServiceRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		http.Error(w, "invalid body", http.StatusBadRequest)
		return
	}
	if req.Domain == "" || req.Service == "" || len(req.EntityIDs) == 0 {
		http.Error(w, "domain, service and entity_ids are required", http.StatusBadRequest)
		return
	}
	if h.client == nil {
		http.Error(w, "ha client unavailable", http.StatusBadGateway)
		return
	}
	states, err := h.client.CallService(req.Domain, req.Service, req.EntityIDs, req.Data, req.Expect)
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadGateway)
		return
	}
	writeJSON(w, http.StatusOK, map[string]interface{}{"states": states})
}
