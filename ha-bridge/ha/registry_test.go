package ha

import (
	"errors"
	"slices"
	"strings"
	"testing"
)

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
