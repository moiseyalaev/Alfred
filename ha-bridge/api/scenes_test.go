package api

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/moiseyalaev/ha-bridge/ha"
)

func TestListScenes_onlyEditableOnes(t *testing.T) {
	h := newTestHandler([]ha.Entity{
		{EntityID: "scene.movie_time", Attributes: map[string]interface{}{"friendly_name": "Movie Time", "id": "171"}},
		{EntityID: "scene.hue_relax", Attributes: map[string]interface{}{"friendly_name": "Relax"}},
		{EntityID: "light.kitchen", Attributes: map[string]interface{}{"id": "9"}},
	})
	rec := httptest.NewRecorder()
	h.ListScenes(rec, httptest.NewRequest("GET", "/scenes/list", nil))
	var got []map[string]interface{}
	if err := json.NewDecoder(rec.Body).Decode(&got); err != nil {
		t.Fatal(err)
	}
	if len(got) != 1 || got[0]["id"] != "171" || got[0]["alias"] != "Movie Time" {
		t.Errorf("got %v", got)
	}
}

// The next request may turn the scene on, and the cache decides if that needs a yes.
func TestWriteScene_reloadsAndRefreshesTheCache(t *testing.T) {
	var calls []string
	hass := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		calls = append(calls, r.Method+" "+r.URL.Path)
		if r.URL.Path == "/api/states" {
			w.Write([]byte(`[{"entity_id": "scene.night", "state": "unknown", "attributes": {"id": "7", "entity_id": ["lock.front"]}}]`))
			return
		}
		w.Write([]byte(`{}`))
	}))
	defer hass.Close()
	cache := ha.NewCache()
	h := NewHandler(cache, ha.NewRegistryCache(), ha.NewClient(hass.URL, "token", cache))

	rec := httptest.NewRecorder()
	h.WriteScene(rec, httptest.NewRequest("POST", "/scenes",
		strings.NewReader(`{"id": "7", "config": {"name": "Night", "entities": {"lock.front": "locked"}}}`)))
	if rec.Code != http.StatusOK {
		t.Fatalf("got %d: %s", rec.Code, rec.Body)
	}
	want := "POST /api/config/scene/config/7, POST /api/services/scene/reload, GET /api/states"
	if got := strings.Join(calls, ", "); got != want {
		t.Errorf("got %s, want %s", got, want)
	}
	if scene, ok := cache.Get("scene.night"); !ok || scene.Attributes["entity_id"] == nil {
		t.Errorf("the cache doesn't have the scene's devices: %v", scene)
	}
}
