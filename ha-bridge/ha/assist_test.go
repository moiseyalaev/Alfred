package ha

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/gorilla/websocket"
)

func TestUnderstand_onlyAsks(t *testing.T) {
	c := fakeTraceServer(t, func(req map[string]interface{}) map[string]interface{} {
		if req["type"] != "conversation/agent/homeassistant/debug" {
			t.Errorf("unexpected command %v", req["type"])
		}
		sentence := req["sentences"].([]interface{})[0]
		return map[string]interface{}{"success": true, "result": map[string]interface{}{"results": []interface{}{sentence}}}
	})
	got, err := c.Understand("lamp on")
	if err != nil || string(got) != `"lamp on"` {
		t.Errorf("got %s, %v", got, err)
	}
}

func TestUnderstand_failsWithoutAssist(t *testing.T) {
	c := fakeTraceServer(t, func(map[string]interface{}) map[string]interface{} {
		return map[string]interface{}{"success": false}
	})
	if _, err := c.Understand("lamp on"); err == nil {
		t.Error("expected an error")
	}
}

// assistServer is an HA whose answer to alfred/listen is `listen`, followed by `events`.
func assistServer(t *testing.T, listen map[string]any, events ...map[string]any) *Client {
	t.Helper()
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		conn, err := (&websocket.Upgrader{}).Upgrade(w, r, nil)
		if err != nil {
			return
		}
		defer conn.Close()
		conn.WriteJSON(map[string]any{"type": "auth_required"})
		var msg map[string]any
		conn.ReadJSON(&msg)
		conn.WriteJSON(map[string]any{"type": "auth_ok"})
		for conn.ReadJSON(&msg) == nil {
			switch msg["type"] {
			case "subscribe_events":
				conn.WriteJSON(map[string]any{"id": msg["id"], "type": "result", "success": true, "result": nil})
			case "alfred/listen":
				if msg["on_home_assistant"] != false {
					t.Errorf("claims to run on Home Assistant: %v", msg)
				}
				listen["id"], listen["type"] = msg["id"], "result"
				conn.WriteJSON(listen)
				for _, event := range events {
					conn.WriteJSON(event)
				}
			}
		}
	}))
	t.Cleanup(srv.Close)
	return NewClient(srv.URL, "token", NewCache())
}

func TestListenToAssist_passesQuestionsOn(t *testing.T) {
	c := assistServer(t, map[string]any{"success": true},
		map[string]any{"id": 1, "type": "event", "event": map[string]any{"data": map[string]any{"component": "light"}}},
		map[string]any{"id": 2, "type": "event", "event": map[string]any{"text": "lights off"}})
	enough := errors.New("enough")
	err := c.ListenToAssist(context.Background(), func(question json.RawMessage) error {
		if string(question) != `{"text":"lights off"}` {
			t.Errorf("got %s", question)
		}
		return enough
	})
	if !errors.Is(err, enough) {
		t.Errorf("got %v", err)
	}
}

func TestListenToAssist_startsOverOnceTheIntegrationIsSetUp(t *testing.T) {
	c := assistServer(t, map[string]any{"success": false, "error": map[string]string{"code": "unknown_command"}},
		map[string]any{"id": 1, "type": "event", "event": map[string]any{"data": map[string]any{"component": "alfred"}}})
	if err := c.ListenToAssist(context.Background(), nil); !errors.Is(err, errAlfredInstalled) {
		t.Errorf("got %v", err)
	}
}

func TestListenToAssist_failsWithoutAnAdminToken(t *testing.T) {
	c := assistServer(t, map[string]any{"success": false, "error": map[string]string{"code": "unauthorized"}})
	if err := c.ListenToAssist(context.Background(), nil); err == nil {
		t.Error("expected an error")
	}
}

func TestListenToAssist_endsWithItsContext(t *testing.T) {
	c := assistServer(t, map[string]any{"success": true})
	ctx, cancel := context.WithTimeout(context.Background(), 50*time.Millisecond)
	defer cancel()
	done := make(chan error)
	go func() { done <- c.ListenToAssist(ctx, nil) }()
	select {
	case <-done:
	case <-time.After(5 * time.Second):
		t.Error("still listening")
	}
}

func TestAnswerAssist(t *testing.T) {
	known := true
	c := fakeTraceServer(t, func(req map[string]interface{}) map[string]interface{} {
		if req["type"] != "alfred/answer" || req["question_id"] != "q" || req["text"] != "Done." {
			t.Errorf("unexpected request %v", req)
		}
		return map[string]interface{}{"success": known, "result": nil} // HA answers with nothing
	})
	if err := c.AnswerAssist("q", "Done.", false); err != nil {
		t.Error(err)
	}
	known = false
	if err := c.AnswerAssist("q", "Done.", false); err == nil {
		t.Error("expected an error")
	}
}
