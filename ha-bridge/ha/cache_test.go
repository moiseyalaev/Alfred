package ha

import "testing"

func newResolveCache() *RegistryCache {
	rc := NewRegistryCache()
	rc.Set(
		[]Area{{ID: "office", Name: "Office"}},
		[]Device{{ID: "dev1", Name: "Desk Presence", AreaID: "office"}},
		[]EntityMeta{
			{EntityID: "binary_sensor.desk_occupancy", RegistryID: "2b5e", DeviceID: "dev1"},
			{EntityID: "sensor.desk_illuminance", RegistryID: "9f00", DeviceID: "dev1"},
		},
	)
	return rc
}

func TestResolve_registryIDToEntity(t *testing.T) {
	r, ok := newResolveCache().Resolve("2b5e")
	if !ok || r.Type != "entity" || r.EntityID != "binary_sensor.desk_occupancy" {
		t.Fatalf("got %+v ok=%v", r, ok)
	}
	if r.DeviceName != "Desk Presence" || r.AreaName != "Office" {
		t.Errorf("missing device/area: %+v", r)
	}
}

func TestResolve_deviceIDListsItsEntities(t *testing.T) {
	r, ok := newResolveCache().Resolve("dev1")
	if !ok || r.Type != "device" || len(r.EntityIDs) != 2 {
		t.Fatalf("got %+v ok=%v", r, ok)
	}
}

func TestResolve_unknown(t *testing.T) {
	if _, ok := newResolveCache().Resolve("nope"); ok {
		t.Fatal("expected not found")
	}
}

func TestConfigPath_escapesID(t *testing.T) {
	if got := configPath("script", "x/../y?z=1"); got != "/api/config/script/config/x%2F..%2Fy%3Fz=1" {
		t.Errorf("got %s", got)
	}
}
