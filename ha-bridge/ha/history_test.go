package ha

import (
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

func TestFetchHistory_asksForEverythingUpToNow(t *testing.T) {
	var end string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		end = r.URL.Query().Get("end_time")
		w.Write([]byte(`[]`))
	}))
	defer srv.Close()

	c := NewClient(srv.URL, "token", NewCache())
	if _, err := c.FetchHistory([]string{"light.desk"}, time.Now().Add(-48*time.Hour)); err != nil {
		t.Fatal(err)
	}
	got, err := time.Parse(time.RFC3339, end)
	if err != nil || time.Since(got) > time.Minute {
		t.Fatalf("end_time = %q, want now", end)
	}
}
