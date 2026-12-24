package api

import (
	"encoding/json"
	"log"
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

// AssistQuestions streams what people say to Alfred through HA's voice assistant,
// one JSON object per line, until either side hangs up: GET /assist/questions.
func (h *Handler) AssistQuestions(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	if h.client == nil {
		http.Error(w, "ha client unavailable", http.StatusBadGateway)
		return
	}
	stream := http.NewResponseController(w)
	w.Header().Set("Content-Type", "application/x-ndjson")
	w.WriteHeader(http.StatusOK)
	stream.Flush()
	err := h.client.ListenToAssist(r.Context(), func(question json.RawMessage) error {
		if _, err := w.Write(append(question, '\n')); err != nil {
			return err
		}
		return stream.Flush()
	})
	if r.Context().Err() == nil {
		log.Printf("assist: %v", err)
	}
}

// AssistAnswer replies to one of those questions:
// POST /assist/answers {"question_id": "...", "text": "...", "expects_reply": false}.
func (h *Handler) AssistAnswer(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	var req struct {
		QuestionID   string `json:"question_id"`
		Text         string `json:"text"`
		ExpectsReply bool   `json:"expects_reply"`
	}
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil || req.QuestionID == "" {
		http.Error(w, "question_id is required", http.StatusBadRequest)
		return
	}
	if h.client == nil {
		http.Error(w, "ha client unavailable", http.StatusBadGateway)
		return
	}
	if err := h.client.AnswerAssist(req.QuestionID, req.Text, req.ExpectsReply); err != nil {
		http.Error(w, err.Error(), http.StatusBadGateway)
		return
	}
	writeJSON(w, http.StatusOK, map[string]string{"status": "answered"})
}
