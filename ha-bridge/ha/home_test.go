package ha

import (
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestFetchHomeReadsLocationAndTimeZone(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/api/config" {
			t.Errorf("unexpected path %s", r.URL.Path)
		}
		w.Write([]byte(`{"latitude":40.7,"longitude":-74,"elevation":10,"time_zone":"America/New_York","version":"2026.12.3"}`))
	}))
	defer srv.Close()

	home, err := NewClient(srv.URL, "t", NewCache()).FetchHome()
	if err != nil {
		t.Fatal(err)
	}
	if want := (Home{40.7, -74, 10, "America/New_York"}); *home != want {
		t.Errorf("got %+v, want %+v", *home, want)
	}
}
