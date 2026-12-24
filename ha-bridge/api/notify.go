package api

import (
	"encoding/json"
	"net/http"
)

type notifyRequest struct {
	Phone   string `json:"phone"` // empty for the notifications in HA's sidebar
	ID      string `json:"id"`
	Title   string `json:"title"`
	Message string `json:"message"`
}

// Notify tells a person something: POST /notify
func (h *Handler) Notify(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	var req notifyRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		http.Error(w, "invalid body", http.StatusBadRequest)
		return
	}
	if req.ID == "" || req.Message == "" {
		http.Error(w, "id and message are required", http.StatusBadRequest)
		return
	}
	if h.client == nil {
		http.Error(w, "ha client unavailable", http.StatusBadGateway)
		return
	}
	if err := h.client.Notify(req.Phone, req.ID, req.Title, req.Message); err != nil {
		http.Error(w, err.Error(), http.StatusBadGateway)
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"status": "sent"})
}
