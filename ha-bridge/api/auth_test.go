package api

import (
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestKey_matchesTheBackend(t *testing.T) {
	// backend/tests/test_bridge_client.py checks the same value
	if got := Key("test-token"); got != "f9fb0f1b541ce437ece55d2fed393656c20ae0111e475327f2050ae975052471" {
		t.Errorf("got %s", got)
	}
}

func TestRequireKey(t *testing.T) {
	h := RequireKey("secret", http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {}))
	for name, tc := range map[string]struct {
		method, path, auth string
		want               int
	}{
		"no key":        {"POST", "/services", "", 401},
		"wrong key":     {"POST", "/services", "Bearer guess", 401},
		"empty key":     {"POST", "/services", "Bearer ", 401},
		"reads need it": {"GET", "/entities", "", 401},
		"no path trick": {"POST", "/health/../services", "", 401},
		"right key":     {"POST", "/services", "Bearer secret", 200},
		"health check":  {"GET", "/health", "", 200},
	} {
		t.Run(name, func(t *testing.T) {
			r := httptest.NewRequest(tc.method, tc.path, nil)
			if tc.auth != "" {
				r.Header.Set("Authorization", tc.auth)
			}
			rec := httptest.NewRecorder()
			h.ServeHTTP(rec, r)
			if rec.Code != tc.want {
				t.Errorf("got %d, want %d", rec.Code, tc.want)
			}
		})
	}
}
