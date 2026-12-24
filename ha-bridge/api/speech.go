package api

import (
	"io"
	"net/http"
)

// Far more than the backend sends at once; see MAX_BYTES in backend/speech.py.
const maxSpeechBytes = 4 << 20

// Speech uses HA's own speech-to-text. GET /speech tells whether it has any, and
// POST /speech with 16 kHz, mono, 16-bit audio returns the words.
func (h *Handler) Speech(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet && r.Method != http.MethodPost {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	if h.client == nil {
		http.Error(w, "ha client unavailable", http.StatusBadGateway)
		return
	}
	if r.Method == http.MethodGet {
		engine, err := h.client.FindSpeechEngine()
		if err != nil {
			http.Error(w, err.Error(), http.StatusBadGateway)
			return
		}
		writeJSON(w, http.StatusOK, map[string]bool{"available": engine.ID != ""})
		return
	}
	audio, err := io.ReadAll(http.MaxBytesReader(w, r.Body, maxSpeechBytes))
	if err != nil {
		http.Error(w, "could not read the audio", http.StatusBadRequest)
		return
	}
	text, err := h.client.Transcribe(audio)
	if err != nil {
		http.Error(w, err.Error(), http.StatusBadGateway)
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"text": text})
}
