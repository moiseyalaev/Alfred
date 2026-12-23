package ha

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestRepair_passesOnWhyHomeAssistantRefused(t *testing.T) {
	var path string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		path = r.URL.EscapedPath()
		w.WriteHeader(http.StatusBadRequest)
		w.Write([]byte(`{"message":"The configuration is not valid"}`))
	}))
	defer srv.Close()
	c := NewClient(srv.URL, "token", NewCache())
	if _, err := c.Repair("restart_home_assistant", ""); err == nil || !strings.Contains(err.Error(), "not valid") {
		t.Errorf("got %v", err)
	}
	c.Repair("reload_integration", "../../x?")
	if path != "/api/config/config_entries/entry/..%2F..%2Fx%3F/reload" {
		t.Errorf("a target changed the path: %s", path)
	}
	path = ""
	if _, err := c.Repair("host_shutdown", ""); err == nil || path != "" {
		t.Errorf("an unknown repair was sent: %v %s", err, path)
	}
}
