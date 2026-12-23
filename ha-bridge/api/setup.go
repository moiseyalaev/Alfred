package api

import (
	"encoding/json"
	"net/http"
	"strings"
)

// StartSetup opens one of Home Assistant's forms: POST /setup {"kind": "config", "data": {...}}
func (h *Handler) StartSetup(w http.ResponseWriter, r *http.Request) {
	var req struct {
		Kind string         `json:"kind"`
		Data map[string]any `json:"data"`
	}
	if r.Method != http.MethodPost {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		http.Error(w, "invalid body", http.StatusBadRequest)
		return
	}
	status, body, err := h.client.StartFlow(req.Kind, req.Data)
	passOn(w, status, body, err)
}

// Setup reads, answers or cancels an open form: GET, POST or DELETE /setup/{kind}/{id}
func (h *Handler) Setup(w http.ResponseWriter, r *http.Request) {
	kind, id, _ := strings.Cut(strings.TrimPrefix(r.URL.Path, "/setup/"), "/")
	var data map[string]any
	switch r.Method {
	case http.MethodGet, http.MethodDelete:
	case http.MethodPost:
		if err := json.NewDecoder(r.Body).Decode(&data); err != nil {
			http.Error(w, "invalid body", http.StatusBadRequest)
			return
		}
	default:
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	status, body, err := h.client.Flow(r.Method, kind, id, data)
	passOn(w, status, body, err)
}

// SetupHandlers lists the integrations that have a form: GET /setup-handlers
func (h *Handler) SetupHandlers(w http.ResponseWriter, r *http.Request) {
	list, err := h.client.FetchSetupHandlers()
	passOn(w, http.StatusOK, list, err)
}

// Translations returns the texts of an integration's forms: GET /translations?integration=hue&category=config
func (h *Handler) Translations(w http.ResponseWriter, r *http.Request) {
	texts, err := h.client.FetchTranslations(r.URL.Query().Get("integration"), r.URL.Query().Get("category"))
	passOn(w, http.StatusOK, texts, err)
}

func passOn(w http.ResponseWriter, status int, body []byte, err error) {
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadGateway)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	w.Write(body)
}
