package ha

import (
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestFetchVersion_readsItFromConfig(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/api/config" {
			w.Write([]byte(`{"version":"2026.12.3","state":"RUNNING"}`))
			return
		}
		w.Write([]byte(`{"message":"API running."}`)) // what HA answers on /api/
	}))
	defer srv.Close()

	version, err := NewClient(srv.URL, "token", NewCache()).FetchVersion()
	if err != nil || version != "2026.12.3" {
		t.Fatalf("got %q, %v", version, err)
	}
}
