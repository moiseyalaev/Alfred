package ha

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/gorilla/websocket"
)

// fakeTraceServer answers trace commands with reply(request).
func fakeTraceServer(t *testing.T, reply func(req map[string]interface{}) map[string]interface{}) *Client {
	t.Helper()
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		conn, err := (&websocket.Upgrader{}).Upgrade(w, r, nil)
		if err != nil {
			return
		}
		defer conn.Close()
		conn.WriteJSON(map[string]string{"type": "auth_required"})
		var auth map[string]string
		conn.ReadJSON(&auth)
		conn.WriteJSON(map[string]string{"type": "auth_ok"})
		for {
			var req map[string]interface{}
			if conn.ReadJSON(&req) != nil {
				return
			}
			res := reply(req)
			res["id"], res["type"] = req["id"], "result"
			conn.WriteJSON(res)
		}
	}))
	t.Cleanup(srv.Close)
	return NewClient(srv.URL, "token", NewCache())
}

func TestFetchTraces_returnsEachRunAndSkipsEvictedOnes(t *testing.T) {
	c := fakeTraceServer(t, func(req map[string]interface{}) map[string]interface{} {
		if req["domain"] != "automation" || req["item_id"] != "111" {
			t.Errorf("unexpected request %v", req)
		}
		if req["type"] == "trace/list" {
			return map[string]interface{}{"success": true, "result": []map[string]string{{"run_id": "gone"}, {"run_id": "b"}}}
		}
		if req["run_id"] == "gone" {
			return map[string]interface{}{"success": false, "error": map[string]string{"code": "not_found"}}
		}
		return map[string]interface{}{"success": true, "result": map[string]interface{}{"run_id": req["run_id"]}}
	})
	traces, err := c.FetchTraces("automation", "111")
	if err != nil {
		t.Fatal(err)
	}
	if len(traces) != 1 || string(traces[0]) != `{"run_id":"b"}` {
		t.Errorf("got %s", traces)
	}
}

func TestFetchTraces_withoutIdListsAllRuns(t *testing.T) {
	c := fakeTraceServer(t, func(req map[string]interface{}) map[string]interface{} {
		if _, ok := req["item_id"]; ok || req["type"] != "trace/list" {
			t.Errorf("unexpected request %v", req)
		}
		return map[string]interface{}{"success": true, "result": []map[string]string{{"item_id": "a"}, {"item_id": "b"}}}
	})
	traces, err := c.FetchTraces("automation", "")
	if err != nil || len(traces) != 2 || string(traces[1]) != `{"item_id":"b"}` {
		t.Errorf("got %s, %v", traces, err)
	}
}

func TestFetchTraces_reportsHAError(t *testing.T) {
	c := fakeTraceServer(t, func(map[string]interface{}) map[string]interface{} {
		return map[string]interface{}{"success": false, "error": map[string]string{"code": "unauthorized", "message": "Unauthorized"}}
	})
	if _, err := c.FetchTraces("automation", "111"); err == nil || !strings.Contains(err.Error(), "unauthorized") {
		t.Errorf("expected unauthorized error, got %v", err)
	}
}

func TestFetchLogbook_asksForTheWholeWindow(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Query().Get("entity") != "light.a,light.b" || r.URL.Query().Get("end_time") != "2026-12-24T01:00:00Z" {
			t.Errorf("unexpected query %s", r.URL.RawQuery)
		}
		w.Write([]byte(`[]`))
	}))
	defer srv.Close()
	c := NewClient(srv.URL, "token", NewCache())
	if _, err := c.FetchLogbook([]string{"light.a", "light.b"}, time.Now().Add(-48*time.Hour), time.Date(2026, 12, 24, 1, 0, 0, 0, time.UTC)); err != nil {
		t.Fatal(err)
	}
}
