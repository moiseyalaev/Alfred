package api

import (
	"encoding/json"
	"net/http"
	"strings"
)

type writeSceneRequest struct {
	ID     string                 `json:"id"`
	Config map[string]interface{} `json:"config"`
}

func (h *Handler) WriteScene(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	var req writeSceneRequest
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
	if err := h.client.WriteScene(req.ID, req.Config); err != nil {
		http.Error(w, err.Error(), http.StatusBadGateway)
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"status": "written"})
}

// ListScenes returns the scenes HA lets us edit as [{id, alias, state, last_modified}].
func (h *Handler) ListScenes(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	writeJSON(w, http.StatusOK, listByDomain(h.cache.All(), "scene", h.registryCache))
}

// SceneByID fetches the YAML config for one scene and returns it as JSON.
func (h *Handler) SceneByID(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	id := strings.TrimPrefix(r.URL.Path, "/scenes/")
	if id == "" || id == "list" {
		http.Error(w, "id required", http.StatusBadRequest)
		return
	}
	if h.client == nil {
		http.Error(w, "ha client unavailable", http.StatusBadGateway)
		return
	}
	cfg, err := h.client.FetchSceneConfig(id)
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
