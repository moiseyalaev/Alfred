package api

import (
	"errors"
	"net/http"

	"github.com/moiseyalaev/ha-bridge/ha"
)

// Connections returns the state of every integration, with devices and repairs: GET /connections
func (h *Handler) Connections(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	found, err := h.client.FetchConnections()
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadGateway)
		return
	}
	writeJSON(w, http.StatusOK, found)
}

// Errors returns the warnings and errors Home Assistant logged: GET /errors
func (h *Handler) Errors(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	entries, err := h.client.FetchErrors()
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadGateway)
		return
	}
	writeJSON(w, http.StatusOK, entries)
}

// Log returns the last lines of a log as text: GET /logs?name=core, supervisor, host or app:<slug>
func (h *Handler) Log(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	text, err := h.client.FetchLog(r.URL.Query().Get("name"))
	if err != nil {
		http.Error(w, err.Error(), supervisorStatus(err))
		return
	}
	writeJSON(w, http.StatusOK, text)
}

// Apps lists the apps installed next to Home Assistant: GET /apps
func (h *Handler) Apps(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	apps, err := h.client.FetchApps()
	if err != nil {
		http.Error(w, err.Error(), supervisorStatus(err))
		return
	}
	writeJSON(w, http.StatusOK, apps)
}

func supervisorStatus(err error) int {
	if errors.Is(err, ha.ErrNoSupervisor) {
		return http.StatusNotFound
	}
	return http.StatusBadGateway
}
