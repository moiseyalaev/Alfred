package ha

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestCallService_targetsOnlyGivenEntitiesAndReadsBackLiveState(t *testing.T) {
	settleDelay = 0
	var gotPath string
	var got map[string]interface{}
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method == "POST" {
			gotPath = r.URL.Path
			json.NewDecoder(r.Body).Decode(&got)
			w.Write([]byte(`[]`))
			return
		}
		w.Write([]byte(`{"entity_id":"light.desk","state":"on","attributes":{"brightness":102}}`))
	}))
	defer srv.Close()

	c := NewClient(srv.URL, "token", NewCache())
	states, err := c.CallService("light", "turn_on", []string{"light.desk"},
		map[string]interface{}{"brightness_pct": 40, "entity_id": "lock.front_door"})
	if err != nil {
		t.Fatal(err)
	}
	if gotPath != "/api/services/light/turn_on" {
		t.Errorf("path = %s", gotPath)
	}
	ids, _ := got["entity_id"].([]interface{})
	if len(ids) != 1 || ids[0] != "light.desk" {
		t.Errorf("entity_id = %v, data must not override the target", got["entity_id"])
	}
	if got["brightness_pct"] != 40.0 {
		t.Errorf("brightness_pct = %v", got["brightness_pct"])
	}
	if len(states) != 1 || states[0].State != "on" {
		t.Errorf("states = %+v", states)
	}
}

func TestCallService_returnsHomeAssistantError(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		http.Error(w, `{"message":"bad code"}`, http.StatusBadRequest)
	}))
	defer srv.Close()
	_, err := NewClient(srv.URL, "token", NewCache()).CallService("lock", "unlock", []string{"lock.a"}, nil)
	if err == nil || !strings.Contains(err.Error(), "bad code") {
		t.Fatalf("err = %v", err)
	}
}
