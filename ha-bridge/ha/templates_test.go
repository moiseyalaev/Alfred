package ha

import (
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/gorilla/websocket"
)

// What Home Assistant 2026.12 sends for one template that works, one that fails, one that uses an
// unknown name and one that takes too long.
var renderAnswers = map[string][]string{
	"works": {`{"id":1,"type":"result","success":true}`, `{"id":1,"type":"event","event":{"result":true}}`},
	"fails": {
		`{"id":1,"type":"event","event":{"result":false}}`, // the first one again, as a state changed
		`{"id":2,"type":"event","event":{"error":"no default","level":"ERROR"}}`,
		`{"id":2,"type":"result","success":true}`,
		`{"id":2,"type":"event","event":{"error":"no default","level":"ERROR"}}`},
	"unknown": {
		`{"id":3,"type":"event","event":{"error":"'x' is undefined","level":"WARNING"}}`,
		`{"id":3,"type":"result","success":true}`,
		`{"id":3,"type":"event","event":{"error":"'x' is undefined","level":"WARNING"}}`,
		`{"id":3,"type":"event","event":{"result":""}}`},
	"slow": {`{"id":4,"type":"result","success":false,"error":{"message":"Exceeded maximum execution time"}}`},
}

func TestRenderTemplates_readsEachAnswer(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		conn, err := (&websocket.Upgrader{}).Upgrade(w, r, nil)
		if err != nil {
			return
		}
		defer conn.Close()
		conn.WriteJSON(map[string]string{"type": "auth_required"})
		var msg map[string]any
		conn.ReadJSON(&msg)
		conn.WriteJSON(map[string]string{"type": "auth_ok"})
		for conn.ReadJSON(&msg) == nil {
			if msg["type"] != "render_template" || msg["variables"] == nil {
				t.Errorf("unexpected request %v", msg)
			}
			for _, answer := range renderAnswers[msg["template"].(string)] {
				conn.WriteMessage(websocket.TextMessage, []byte(answer))
			}
		}
	}))
	defer srv.Close()

	got, err := NewClient(srv.URL, "token", NewCache()).RenderTemplates(
		[]string{"works", "fails", "unknown", "slow"}, map[string]any{"trigger": 1})
	if err != nil {
		t.Fatal(err)
	}
	if string(got[0].Result) != "true" || got[0].Error != "" {
		t.Errorf("works: %+v", got[0])
	}
	if got[1].Error != "no default" || got[1].Result != nil {
		t.Errorf("fails: %+v", got[1])
	}
	if string(got[2].Result) != `""` || len(got[2].Warnings) != 1 {
		t.Errorf("unknown: %+v", got[2])
	}
	if got[3].Error != "Exceeded maximum execution time" {
		t.Errorf("slow: %+v", got[3])
	}
}

func TestFetchActionCalls_saysWhatAnOlderHomeAssistantLacks(t *testing.T) {
	c := fakeTraceServer(t, func(req map[string]interface{}) map[string]interface{} {
		if req["type"] != "logbook/get_action_calls" || req["start_time"] != "2026-12-27T00:00:00Z" {
			t.Errorf("unexpected request %v", req)
		}
		return map[string]interface{}{"success": false, "error": map[string]string{"code": "unknown_command"}}
	})
	if _, err := c.FetchActionCalls(time.Date(2026, 12, 27, 0, 0, 0, 0, time.UTC)); err == nil {
		t.Error("expected an error")
	}
}
