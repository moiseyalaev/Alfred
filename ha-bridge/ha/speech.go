package ha

import (
	"bytes"
	"encoding/json"
	"fmt"
	"log"
	"net/http"
	"net/url"
	"time"
)

// speechTimeout covers engines that run on a small device.
const speechTimeout = 45 * time.Second

// SpeechEngine is one of HA's speech-to-text engines and the language to use it with.
type SpeechEngine struct {
	ID       string
	Language string
}

// FindSpeechEngine returns the engine of HA's preferred voice assistant, or the first one that
// understands English if that assistant has none. Its ID is empty when HA has no engine.
func (c *Client) FindSpeechEngine() (SpeechEngine, error) {
	var none SpeechEngine
	conn, err := dialHA(c.baseURL, c.token)
	if err != nil {
		return none, err
	}
	defer conn.Close()

	// A refusal means that this part of HA isn't set up, so result stays as it is.
	ask := func(id int, request map[string]any, result any) error {
		request["id"] = id
		conn.SetReadDeadline(time.Now().Add(handshakeTimeout))
		if err := conn.WriteJSON(request); err != nil {
			return err
		}
		var msg wsMessage
		if err := conn.ReadJSON(&msg); err != nil {
			return err
		}
		if !msg.Success {
			return nil
		}
		return json.Unmarshal(msg.Result, result)
	}

	var assistants struct {
		Preferred string `json:"preferred_pipeline"`
		Pipelines []struct {
			ID       string `json:"id"`
			Engine   string `json:"stt_engine"`
			Language string `json:"stt_language"`
		} `json:"pipelines"`
	}
	if err := ask(1, map[string]any{"type": "assist_pipeline/pipeline/list"}, &assistants); err != nil {
		return none, err
	}
	for _, p := range assistants.Pipelines {
		if p.ID == assistants.Preferred && p.Engine != "" && p.Language != "" {
			return SpeechEngine{p.Engine, p.Language}, nil
		}
	}

	var engines struct {
		Providers []struct {
			ID        string   `json:"engine_id"`
			Languages []string `json:"supported_languages"` // those that match, best first
		} `json:"providers"`
	}
	if err := ask(2, map[string]any{"type": "stt/engine/list", "language": "en", "country": "US"}, &engines); err != nil {
		return none, err
	}
	for _, e := range engines.Providers {
		if len(e.Languages) > 0 {
			return SpeechEngine{e.ID, e.Languages[0]}, nil
		}
	}
	return none, nil
}

// Transcribe returns the words in 16 kHz, mono, 16-bit audio, or "" if the engine found none.
func (c *Client) Transcribe(audio []byte) (string, error) {
	engine, err := c.FindSpeechEngine()
	if err != nil {
		return "", err
	}
	if engine.ID == "" {
		return "", fmt.Errorf("Home Assistant has no speech-to-text engine")
	}
	req, err := c.newRequest("POST", "/api/stt/"+url.PathEscape(engine.ID), bytes.NewReader(audio))
	if err != nil {
		return "", err
	}
	// Like Assist, this says WAV but sends the samples without a header.
	req.Header.Set("Content-Type", "application/octet-stream")
	req.Header.Set("X-Speech-Content",
		"format=wav; codec=pcm; sample_rate=16000; bit_rate=16; channel=1; language="+engine.Language)
	resp, err := (&http.Client{Timeout: speechTimeout}).Do(req)
	if err != nil {
		return "", err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return "", fmt.Errorf("Home Assistant returned %d for %s", resp.StatusCode, engine.ID)
	}
	var heard struct {
		Text   *string `json:"text"`
		Result string  `json:"result"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&heard); err != nil {
		return "", err
	}
	if heard.Result != "success" || heard.Text == nil {
		// Engines answer like this to silence too, so it can't be reported as a failure.
		log.Printf("speech: %s found no words; if this keeps happening, see Home Assistant's log", engine.ID)
		return "", nil
	}
	return *heard.Text, nil
}
