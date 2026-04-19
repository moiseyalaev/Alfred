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
		{EntityID: "automation.sunset_lights", State: "on", Attributes: map[string]interface{}{"friendly_name": "Sunset Lights"}, LastChanged: now},
		{EntityID: "automation.bedtime", State: "on", Attributes: map[string]interface{}{"friendly_name": "Bedtime"}, LastChanged: now},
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
