package ha

import (
	"errors"
	"net/http"
	"net/http/httptest"
	"slices"
	"testing"
)

// fakeSupervisor notes what is asked of it and answers like the real one.
func fakeSupervisor(t *testing.T) (*Client, *[]string) {
	t.Helper()
	var asked []string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		asked = append(asked, r.Method+" "+r.URL.Path)
		if r.URL.Path == "/addons" {
			w.Write([]byte(`{"result":"ok","data":{"addons":[{"slug":"core_mosquitto","name":"Mosquitto","state":"started","options":{"p":"x"}}]}}`))
			return
		}
		w.Write([]byte("a line\n"))
	}))
	t.Cleanup(srv.Close)
	c := NewClient("http://unused.invalid", "token", NewCache())
	c.UseSupervisor(srv.URL + "/")
	return c, &asked
}

func TestSupervisor_onlyEverReadsLogsAndTheListOfApps(t *testing.T) {
	c, asked := fakeSupervisor(t)
	for _, name := range []string{"core", "supervisor", "host", "app:core_mosquitto"} {
		if text, err := c.FetchLog(name); err != nil || text != "a line\n" {
			t.Errorf("%s: got %q, %v", name, text, err)
		}
	}
	apps, err := c.FetchApps()
	if err != nil || len(apps) != 1 || apps[0].Slug != "core_mosquitto" {
		t.Errorf("got %v, %v", apps, err)
	}
	for _, name := range []string{"", "os", "backups", "core/restart?", "../addons", "app:", "app:x/uninstall?", "app:..", "app:x%2Fstop"} {
		if _, err := c.FetchLog(name); err == nil {
			t.Errorf("%q was not refused", name)
		}
	}
	want := []string{"GET /core/logs", "GET /supervisor/logs", "GET /host/logs", "GET /addons/core_mosquitto/logs", "GET /addons"}
	if !slices.Equal(*asked, want) {
		t.Errorf("asked for %v", *asked)
	}
}

func TestSupervisor_isReachedThroughHomeAssistantElsewhere(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/api/hassio/host/logs" {
			http.NotFound(w, r)
			return
		}
		w.Write([]byte("usb gone"))
	}))
	defer srv.Close()
	c := NewClient(srv.URL, "token", NewCache())
	if text, err := c.FetchLog("host"); err != nil || text != "usb gone" {
		t.Errorf("got %q, %v", text, err)
	}
	if _, err := c.FetchLog("core"); !errors.Is(err, ErrNoSupervisor) {
		t.Errorf("got %v", err)
	}
}

func TestFetchApps_withoutASupervisor(t *testing.T) {
	c := fakeTraceServer(t, func(map[string]interface{}) map[string]interface{} {
		return map[string]interface{}{"success": false}
	})
	if _, err := c.FetchApps(); !errors.Is(err, ErrNoSupervisor) {
		t.Errorf("got %v", err)
	}
}
