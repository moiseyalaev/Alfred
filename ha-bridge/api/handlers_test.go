package api

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/moiseyalaev/ha-bridge/ha"
)

func newTestHandler(entities []ha.Entity) *Handler {
	cache := ha.NewCache()
	cache.Set(entities)
	regCache := ha.NewRegistryCache()
	return NewHandler(cache, regCache, nil)
}

func TestListAutomations_filtersToAutomationDomain(t *testing.T) {
	now := time.Now()
	h := newTestHandler([]ha.Entity{
		{EntityID: "automation.sunset_lights", State: "on", Attributes: map[string]interface{}{"friendly_name": "Sunset Lights", "id": "111"}, LastChanged: now},
		{EntityID: "automation.bedtime", State: "on", Attributes: map[string]interface{}{"friendly_name": "Bedtime", "id": "222"}, LastChanged: now},
		{EntityID: "light.kitchen", State: "on", Attributes: map[string]interface{}{}, LastChanged: now},
	})

	req := httptest.NewRequest("GET", "/automations/list", nil)
	rec := httptest.NewRecorder()
	h.ListAutomations(rec, req)

	if rec.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", rec.Code)
	}

	var got []map[string]interface{}
	if err := json.NewDecoder(rec.Body).Decode(&got); err != nil {
		t.Fatalf("decode: %v", err)
	}
	if len(got) != 2 {
		t.Fatalf("expected 2 automations, got %d", len(got))
	}
	for _, item := range got {
		if _, ok := item["id"]; !ok {
			t.Errorf("missing id field: %v", item)
		}
		if _, ok := item["alias"]; !ok {
			t.Errorf("missing alias field: %v", item)
		}
		if _, ok := item["state"]; !ok {
			t.Errorf("missing state field: %v", item)
		}
		if _, ok := item["last_modified"]; !ok {
			t.Errorf("missing last_modified field: %v", item)
		}
	}
}

func TestAutomationByID_404WhenMissing(t *testing.T) {
	h := newTestHandler(nil)
	req := httptest.NewRequest("GET", "/automations/nope", nil)
	rec := httptest.NewRecorder()
	h.AutomationByID(rec, req)
	if rec.Code != http.StatusBadGateway && rec.Code != http.StatusNotFound {
		t.Fatalf("expected 404 or 502 (no client), got %d", rec.Code)
	}
}

func TestListScripts_filtersToScriptDomain(t *testing.T) {
	now := time.Now()
	h := newTestHandler([]ha.Entity{
		{EntityID: "script.announce_weather", State: "off", Attributes: map[string]interface{}{"friendly_name": "Announce Weather"}, LastChanged: now},
		{EntityID: "automation.sunset", State: "on", Attributes: map[string]interface{}{"friendly_name": "Sunset"}, LastChanged: now},
	})
	req := httptest.NewRequest("GET", "/scripts/list", nil)
	rec := httptest.NewRecorder()
	h.ListScripts(rec, req)
	if rec.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", rec.Code)
	}
	var got []map[string]interface{}
	if err := json.NewDecoder(rec.Body).Decode(&got); err != nil {
		t.Fatalf("decode: %v", err)
	}
	if len(got) != 1 {
		t.Fatalf("expected 1 script, got %d", len(got))
	}
	if got[0]["id"] != "announce_weather" {
		t.Errorf("expected id 'announce_weather', got %v", got[0]["id"])
	}
}

func TestScriptByID_RoutesToScriptConfig(t *testing.T) {
	h := newTestHandler(nil)
	req := httptest.NewRequest("GET", "/scripts/announce_weather", nil)
	rec := httptest.NewRecorder()
	h.ScriptByID(rec, req)
	if rec.Code != http.StatusBadGateway && rec.Code != http.StatusNotFound {
		t.Fatalf("expected 404 or 502 (no client), got %d", rec.Code)
	}
}

// HA's config API keys automations by the internal `id` attribute, not the
// entity name. Automations without one (e.g. YAML without id) can't be edited.
func TestListAutomations_usesConfigIDAttribute(t *testing.T) {
	now := time.Now()
	h := newTestHandler([]ha.Entity{
		{EntityID: "automation.bulb_lights", State: "on", Attributes: map[string]interface{}{"friendly_name": "Bulb", "id": "1703633239529"}, LastChanged: now},
		{EntityID: "automation.yaml_only", State: "on", Attributes: map[string]interface{}{"friendly_name": "No ID"}, LastChanged: now},
	})

	rec := httptest.NewRecorder()
	h.ListAutomations(rec, httptest.NewRequest("GET", "/automations/list", nil))

	var got []map[string]interface{}
	if err := json.NewDecoder(rec.Body).Decode(&got); err != nil {
		t.Fatalf("decode: %v", err)
	}
	if len(got) != 1 {
		t.Fatalf("expected 1 editable automation, got %d: %v", len(got), got)
	}
	if got[0]["id"] != "1703633239529" {
		t.Errorf("expected config id, got %v", got[0]["id"])
	}
}

func TestResolve_returnsEntityForRegistryID(t *testing.T) {
	reg := ha.NewRegistryCache()
	reg.Set(nil, nil, []ha.EntityMeta{{EntityID: "binary_sensor.desk", RegistryID: "2b5e"}})
	h := NewHandler(ha.NewCache(), reg, nil)

	rec := httptest.NewRecorder()
	h.Resolve(rec, httptest.NewRequest("GET", "/resolve/2b5e", nil))
	if rec.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", rec.Code)
	}
	var got ha.Resolved
	json.NewDecoder(rec.Body).Decode(&got)
	if got.EntityID != "binary_sensor.desk" {
		t.Errorf("got %+v", got)
	}

	rec = httptest.NewRecorder()
	h.Resolve(rec, httptest.NewRequest("GET", "/resolve/unknown", nil))
	if rec.Code != http.StatusNotFound {
		t.Errorf("expected 404, got %d", rec.Code)
	}
}

func TestHistory_requiresEntityID(t *testing.T) {
	h := newTestHandler(nil)
	rec := httptest.NewRecorder()
	h.History(rec, httptest.NewRequest("GET", "/history?hours=24", nil))
	if rec.Code != http.StatusBadRequest {
		t.Errorf("expected 400, got %d", rec.Code)
	}
}

func TestHistory_nilClientReturns502(t *testing.T) {
	h := newTestHandler(nil)
	rec := httptest.NewRecorder()
	h.History(rec, httptest.NewRequest("GET", "/history?entity_id=binary_sensor.x", nil))
	if rec.Code != http.StatusBadGateway {
		t.Errorf("expected 502, got %d", rec.Code)
	}
}

// A renamed script keeps its config key as the registry unique_id.
func TestListScripts_usesRegistryUniqueID(t *testing.T) {
	cache := ha.NewCache()
	cache.Set([]ha.Entity{{EntityID: "script.wake_up", Attributes: map[string]interface{}{"friendly_name": "Wake"}}})
	reg := ha.NewRegistryCache()
	reg.Set(nil, nil, []ha.EntityMeta{{EntityID: "script.wake_up", UniqueID: "morning_routine"}})
	h := NewHandler(cache, reg, nil)

	rec := httptest.NewRecorder()
	h.ListScripts(rec, httptest.NewRequest("GET", "/scripts/list", nil))
	var got []map[string]interface{}
	json.NewDecoder(rec.Body).Decode(&got)
	if len(got) != 1 || got[0]["id"] != "morning_routine" {
		t.Errorf("got %v", got)
	}
}

func TestTraces_rejectsOtherDomains(t *testing.T) {
	h := newTestHandler(nil)
	for _, q := range []string{"", "?domain=light&id=1"} {
		rec := httptest.NewRecorder()
		h.Traces(rec, httptest.NewRequest("GET", "/traces"+q, nil))
		if rec.Code != http.StatusBadRequest {
			t.Errorf("%q: expected 400, got %d", q, rec.Code)
		}
	}
}

func TestLogbook_requiresEntityID(t *testing.T) {
	h := newTestHandler(nil)
	rec := httptest.NewRecorder()
	h.Logbook(rec, httptest.NewRequest("GET", "/logbook?hours=24", nil))
	if rec.Code != http.StatusBadRequest {
		t.Errorf("expected 400, got %d", rec.Code)
	}
}

func TestLookback(t *testing.T) {
	for query, want := range map[string]time.Duration{
		"": 24 * time.Hour, "hours=48": 48 * time.Hour, "hours=0.5": 30 * time.Minute,
		"hours=-1": 24 * time.Hour, "hours=NaN": 24 * time.Hour, "hours=Inf": 10 * 24 * time.Hour,
	} {
		got := time.Since(lookback(httptest.NewRequest("GET", "/logbook?"+query, nil)))
		if got < want || got > want+time.Second {
			t.Errorf("%q: looks back %s, want %s", query, got, want)
		}
	}
}
