package ha

import (
	"encoding/json"
	"errors"
	"slices"
	"strings"
	"testing"
)

func TestChangeRegistry_takesTheAnswersWithoutReadingEverythingAgain(t *testing.T) {
	c := fakeTraceServer(t, func(req map[string]interface{}) map[string]interface{} {
		var result any
		switch req["type"] {
		case "config/device_registry/update":
			result = map[string]any{"id": "d", "name": "LCT001", "name_by_user": nil, "area_id": req["area_id"]}
		case "config/entity_registry/update":
			result = map[string]any{"entity_entry": map[string]any{
				"id": "abc", "entity_id": "light.x", "device_id": "d", "area_id": nil, "hidden_by": "user"}}
		default:
			t.Errorf("asked for %s", req["type"])
		}
		return map[string]interface{}{"success": true, "result": result}
	})
	cache := NewRegistryCache()
	cache.Set([]Area{{ID: "attic", Name: "Attic"}, {ID: "hall", Name: "Hall"}},
		[]Device{{ID: "d", Name: "Lamp", AreaID: "attic"}, {ID: "part", ParentID: "d"}},
		[]EntityMeta{{EntityID: "light.x", RegistryID: "abc", DeviceID: "d"}, {EntityID: "light.part", DeviceID: "part"}})
	done, err := c.ChangeRegistry([]RegistryChange{
		{"device_registry/update", map[string]any{"device_id": "d", "area_id": "hall"}},
		{"entity_registry/update", map[string]any{"entity_id": "light.x", "hidden_by": "user"}},
	}, cache)
	if done != 2 || err != nil {
		t.Fatalf("got %d, %v", done, err)
	}
	for _, id := range []string{"light.x", "light.part"} { // a part of the device moves with it
		if got := cache.WithRegistry(Entity{EntityID: id}); got.AreaName != "Hall" || got.Hidden != (id == "light.x") {
			t.Errorf("%s: %+v", id, got)
		}
	}
}

func TestFetchRegistry_passesOnOnlyWhatIsNeeded(t *testing.T) {
	c := fakeTraceServer(t, func(req map[string]interface{}) map[string]interface{} {
		result := []map[string]any{{"id": "d", "entity_id": "light.x", "name": nil, "original_name": "Lamp", "area_id": "hall",
			"capabilities": map[string]any{"effects": "many"}, "sw_version": "1"}}
		return map[string]interface{}{"success": true, "result": result}
	})
	registry, err := c.FetchRegistry()
	if err != nil {
		t.Fatal(err)
	}
	devices, _ := json.Marshal(registry.Devices)
	entities, _ := json.Marshal(registry.Entities)
	if want := `[{"id":"d","name":null,"name_by_user":null,"area_id":"hall","parent_device_id":null}]`; string(devices) != want {
		t.Errorf("devices: %s", devices)
	}
	if want := `[{"entity_id":"light.x","device_id":null,"area_id":"hall","name":null,"original_name":"Lamp"}]`; string(entities) != want {
		t.Errorf("entities: %s", entities)
	}
}

func TestChangeRegistry_changesAndReadsAgain(t *testing.T) {
	var asked []string
	c := fakeTraceServer(t, func(req map[string]interface{}) map[string]interface{} {
		typ := req["type"].(string)
		asked = append(asked, typ)
		if req["area_id"] == "gone" {
			return map[string]interface{}{"success": false, "error": map[string]string{"message": "no such area"}}
		}
		result := []map[string]any{}
		if typ == "config/area_registry/list" {
			result = append(result, map[string]any{"area_id": "attic", "name": "Attic"})
		} else if typ == "config/device_registry/list" {
			result = append(result, map[string]any{"id": "d", "name": "LCT001", "name_by_user": "My Lamp", "area_id": "attic"},
				map[string]any{"id": "part", "name": "Part", "parent_device_id": "d"})
		} else if typ == "config/entity_registry/list" {
			result = append(result, map[string]any{"entity_id": "light.x", "device_id": "d"},
				map[string]any{"entity_id": "light.part", "device_id": "part"})
		}
		return map[string]interface{}{"success": true, "result": result}
	})
	move := func(area string) RegistryChange {
		return RegistryChange{"device_registry/update", map[string]any{"device_id": "d", "area_id": area}}
	}
	cache := NewRegistryCache()
	done, err := c.ChangeRegistry([]RegistryChange{move("attic"), move("gone"), move("attic")}, cache)
	if done != 1 || err == nil || !strings.Contains(err.Error(), "no such area") {
		t.Errorf("got %d, %v", done, err)
	}
	if n := len(slices.DeleteFunc(slices.Clone(asked), func(s string) bool { return !strings.HasSuffix(s, "update") })); n != 2 {
		t.Errorf("went on after a refusal: %v", asked)
	}
	if area, device, _, _ := cache.Enrich("light.x"); area != "Attic" || device != "My Lamp" {
		t.Errorf("the cache has %q, %q", area, device)
	}
	if area, _, _, _ := cache.Enrich("light.part"); area != "Attic" {
		t.Errorf("a part of a device is in %q", area)
	}
}

func TestChangeRegistry_onlyDoesWhatIsListed(t *testing.T) {
	c := NewClient("http://127.0.0.1:1", "token", NewCache())
	for _, change := range []RegistryChange{
		{"device_registry/remove_config_entry", nil},
		{"../auth/delete", nil},
		{"entity_registry/update", map[string]any{"entity_id": "light.x", "new_entity_id": "light.y"}},
		{"area_registry/delete", map[string]any{"type": "config/auth/delete"}},
	} {
		if _, err := c.ChangeRegistry([]RegistryChange{change}, NewRegistryCache()); !errors.Is(err, ErrNotARegistryChange) {
			t.Errorf("%s: got %v", change.Command, err)
		}
	}
}
