package ha

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"
)

func TestCallService_targetsOnlyGivenEntitiesAndReadsBackLiveState(t *testing.T) {
	settleTimeout = 0
	defer func() { settleTimeout = time.Second }()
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
		map[string]interface{}{"brightness_pct": 40, "entity_id": "lock.front_door"}, nil)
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
	_, err := NewClient(srv.URL, "token", NewCache()).CallService("lock", "unlock", []string{"lock.a"}, nil, nil)
	if err == nil || !strings.Contains(err.Error(), "bad code") {
		t.Fatalf("err = %v", err)
	}
}

// lateLamp answers like Home Assistant for a lamp that shows each of its states for one read.
func lateLamp(t *testing.T, reads ...string) *Client {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method == "POST" {
			w.Write([]byte(`[]`))
			return
		}
		w.Write([]byte(reads[0]))
		if len(reads) > 1 {
			reads = reads[1:]
		}
	}))
	t.Cleanup(srv.Close)
	return NewClient(srv.URL, "token", NewCache())
}

func TestCallService_waitsOnlyUntilTheDeviceReports(t *testing.T) {
	settlePoll = time.Millisecond
	defer func() { settlePoll = 100 * time.Millisecond }()
	const (
		off    = `{"entity_id":"light.desk","state":"off"}`
		on     = `{"entity_id":"light.desk","state":"on"}`
		dim    = `{"entity_id":"light.desk","state":"on","attributes":{"brightness":20}}`
		bright = `{"entity_id":"light.desk","state":"on","attributes":{"brightness":200}}`
	)
	for name, tc := range map[string]struct {
		data       map[string]interface{}
		reads      []string
		brightness interface{}
	}{
		"reports late":        {nil, []string{off, off, on}, nil},
		"was already on":      {nil, []string{on}, nil},
		"reaches it in steps": {map[string]interface{}{"brightness_pct": 78}, []string{off, dim, bright}, 200.0},
	} {
		t.Run(name, func(t *testing.T) {
			start := time.Now()
			states, err := lateLamp(t, tc.reads...).CallService("light", "turn_on", []string{"light.desk"}, tc.data, &Expectation{States: []string{"on"}, Seconds: 5})
			if err != nil || len(states) != 1 || states[0].State != "on" {
				t.Fatalf("states = %+v, err = %v", states, err)
			}
			if states[0].Attributes["brightness"] != tc.brightness {
				t.Errorf("brightness = %v", states[0].Attributes["brightness"])
			}
			if took := time.Since(start); took > settleTimeout/2 {
				t.Errorf("took %v", took)
			}
		})
	}
}

func TestCallService_givesUpOnADeviceThatNeverReports(t *testing.T) {
	settlePoll = time.Millisecond
	defer func() { settlePoll = 100 * time.Millisecond }()
	c := lateLamp(t, `{"entity_id":"light.desk","state":"off"}`)
	expect := &Expectation{States: []string{"on"}, Seconds: 0.02}
	states, err := c.CallService("light", "turn_on", []string{"light.desk"}, nil, expect)
	if err != nil || len(states) != 1 || states[0].State != "off" {
		t.Fatalf("states = %+v, err = %v", states, err)
	}
}

// Longer than settleTimeout, and past any other change on the way: a room of Hue lights reports
// the brightness of its lamps before it reports that it is off.
func TestCallService_waitsForWhatIsExpected(t *testing.T) {
	settleTimeout, settlePoll = 5*time.Millisecond, 2*time.Millisecond
	defer func() { settleTimeout, settlePoll = time.Second, 100*time.Millisecond }()
	for name, tc := range map[string]struct {
		expect      Expectation
		during, end string
	}{
		"a state":     {Expectation{States: []string{"off"}}, `{"entity_id":"x.y","state":"on"}`, `{"entity_id":"x.y","state":"off"}`},
		"not a state": {Expectation{NotStates: []string{"off"}}, `{"entity_id":"x.y","state":"off"}`, `{"entity_id":"x.y","state":"heat"}`},
		"a number":    {Expectation{Attribute: "temperature", Value: 21, Within: 1}, `{"entity_id":"x.y","state":"heat","attributes":{"temperature":18}}`, `{"entity_id":"x.y","state":"heat","attributes":{"temperature":21.5}}`},
	} {
		t.Run(name, func(t *testing.T) {
			start := time.Now()
			srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				switch {
				case r.Method == "POST":
					w.Write([]byte("[" + tc.during + "]"))
				case time.Since(start) < 50*time.Millisecond:
					w.Write([]byte(tc.during))
				default:
					w.Write([]byte(tc.end))
				}
			}))
			defer srv.Close()
			tc.expect.Seconds = 5
			states, err := NewClient(srv.URL, "token", NewCache()).CallService("x", "do", []string{"x.y"}, nil, &tc.expect)
			if err != nil || len(states) != 1 || !tc.expect.met(states[0]) {
				t.Fatalf("states = %+v, err = %v", states, err)
			}
		})
	}
}
