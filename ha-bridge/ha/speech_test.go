package ha

import (
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/gorilla/websocket"
)

type object = map[string]any

// fakeSpeechServer is a HA with the given answers to WebSocket commands (none: unknown command)
// and one answer to audio. It returns the client and the last request with audio.
func fakeSpeechServer(t *testing.T, commands map[string]any, status int, answer string) (*Client, *http.Request) {
	t.Helper()
	got := &http.Request{}
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if strings.HasPrefix(r.URL.Path, "/api/stt/") {
			body, _ := io.ReadAll(r.Body)
			*got = *r
			got.Body = io.NopCloser(strings.NewReader(string(body)))
			w.WriteHeader(status)
			io.WriteString(w, answer)
			return
		}
		conn, err := (&websocket.Upgrader{}).Upgrade(w, r, nil)
		if err != nil {
			return
		}
		defer conn.Close()
		conn.WriteJSON(object{"type": "auth_required"})
		conn.ReadJSON(&object{})
		conn.WriteJSON(object{"type": "auth_ok"})
		for {
			var req object
			if conn.ReadJSON(&req) != nil {
				return
			}
			result, known := commands[req["type"].(string)]
			conn.WriteJSON(object{"id": req["id"], "type": "result", "success": known, "result": result})
		}
	}))
	t.Cleanup(srv.Close)
	return NewClient(srv.URL, "token", NewCache()), got
}

func assistants(engine any) object {
	return object{"preferred_pipeline": "b", "pipelines": []object{
		{"id": "a", "stt_engine": "stt.other", "stt_language": "de"},
		{"id": "b", "stt_engine": engine, "stt_language": "en-GB"},
	}}
}

var engineList = object{"providers": []object{
	{"engine_id": "stt.german", "supported_languages": []string{}},
	{"engine_id": "stt.cloud", "supported_languages": []string{"en-US", "en-GB"}},
}}

func TestFindSpeechEngine(t *testing.T) {
	const pipelines, engines = "assist_pipeline/pipeline/list", "stt/engine/list"
	for name, test := range map[string]struct {
		commands map[string]any
		want     SpeechEngine
	}{
		"the preferred assistant's":         {object{pipelines: assistants("stt.mine"), engines: engineList}, SpeechEngine{"stt.mine", "en-GB"}},
		"an assistant that only takes text": {object{pipelines: assistants(nil), engines: engineList}, SpeechEngine{"stt.cloud", "en-US"}},
		"no assistants":                     {object{engines: engineList}, SpeechEngine{"stt.cloud", "en-US"}},
		"a home without any speech-to-text": {object{}, SpeechEngine{}},
	} {
		c, _ := fakeSpeechServer(t, test.commands, 200, "")
		if got, err := c.FindSpeechEngine(); err != nil || got != test.want {
			t.Errorf("%s: got %v, %v", name, got, err)
		}
	}
}

func TestTranscribe(t *testing.T) {
	commands := object{"assist_pipeline/pipeline/list": assistants("stt.mine")}
	c, got := fakeSpeechServer(t, commands, 200, `{"text": "Turn on the lamp.", "result": "success"}`)
	if text, err := c.Transcribe([]byte("audio")); err != nil || text != "Turn on the lamp." {
		t.Fatalf("got %q, %v", text, err)
	}
	if got.URL.Path != "/api/stt/stt.mine" {
		t.Errorf("asked %s", got.URL.Path)
	}
	if h := got.Header.Get("X-Speech-Content"); !strings.HasSuffix(h, "channel=1; language=en-GB") {
		t.Errorf("described the audio as %q", h)
	}
	if body, _ := io.ReadAll(got.Body); string(body) != "audio" {
		t.Errorf("sent %q", body)
	}
}

func TestTranscribe_withoutWords(t *testing.T) {
	commands := object{"stt/engine/list": engineList}
	c, _ := fakeSpeechServer(t, commands, 200, `{"text": null, "result": "error"}`)
	if text, err := c.Transcribe([]byte("silence")); err != nil || text != "" {
		t.Errorf("silence: got %q, %v", text, err)
	}
	c, _ = fakeSpeechServer(t, commands, 500, "")
	if _, err := c.Transcribe([]byte("audio")); err == nil {
		t.Error("expected an error when HA fails")
	}
	c, _ = fakeSpeechServer(t, object{}, 200, "")
	if _, err := c.Transcribe([]byte("audio")); err == nil {
		t.Error("expected an error without an engine")
	}
}
