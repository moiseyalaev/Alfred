package ha

import (
	"net/http"
	"net/http/httptest"
	"slices"
	"testing"
)

func TestFlow_reachesOnlyForms(t *testing.T) {
	var asked []string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		asked = append(asked, r.Method+" "+r.URL.Path)
		w.Write([]byte(`{}`))
	}))
	defer srv.Close()
	c := NewClient(srv.URL, "token", NewCache())
	c.StartFlow("config", map[string]any{"handler": "hue"})
	c.Flow("POST", "repair", "abc123", nil)
	for _, wrong := range [][2]string{{"other", "abc"}, {"config", ""}, {"config", "../entry/x"}, {"config", "a/b"}} {
		if _, _, err := c.Flow("DELETE", wrong[0], wrong[1], nil); err == nil {
			t.Errorf("%v was not refused", wrong)
		}
	}
	want := []string{"POST /api/config/config_entries/flow", "POST /api/repairs/issues/fix/abc123"}
	if !slices.Equal(asked, want) {
		t.Errorf("asked for %v", asked)
	}
}
