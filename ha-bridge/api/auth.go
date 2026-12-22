package api

import (
	"crypto/hmac"
	"crypto/sha256"
	"encoding/hex"
	"net/http"
)

// Key returns what callers must present to the bridge. It is derived from the Home
// Assistant token, which the backend has too, so there is nothing extra to set up
// and the token itself never travels to the bridge. backend/bridge_client.py does the same.
func Key(haToken string) string {
	mac := hmac.New(sha256.New, []byte(haToken))
	mac.Write([]byte("ha-bridge"))
	return hex.EncodeToString(mac.Sum(nil))
}

// RequireKey rejects every request without the key, except health checks. The bridge can
// change devices and automations without the backend's confirm step, so being on the same
// machine isn't enough: any website open in a browser there can send requests to localhost.
func RequireKey(key string, next http.Handler) http.Handler {
	want := []byte("Bearer " + key)
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/health" && !hmac.Equal([]byte(r.Header.Get("Authorization")), want) {
			http.Error(w, "missing or wrong bridge key: the backend and the bridge need the same HA_TOKEN",
				http.StatusUnauthorized)
			return
		}
		next.ServeHTTP(w, r)
	})
}
