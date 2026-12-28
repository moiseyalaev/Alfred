package ha

import (
	"fmt"
	"testing"
	"time"
)

func TestRegistry_retryWaitStartsOverAfterLoading(t *testing.T) {
	f := newFakeHA(t)
	cache := NewRegistryCache()
	rc := NewRegistryClient(f.URL, "token", cache)
	rc.timing.minBackoff = 50 * time.Millisecond
	rc.timing.maxBackoff = time.Minute
	go rc.Run()

	next := func() *fakeConn {
		t.Helper()
		select {
		case conn := <-f.conns:
			t.Cleanup(func() { conn.ws.Close() })
			return conn
		case <-time.After(5 * time.Second):
			t.Fatal("client did not connect")
			return nil
		}
	}

	// Five failures in a row push the next wait past 1.5s.
	for range 5 {
		next().ws.Close()
	}

	conn := next()
	conn.sendRegistries("[]")
	eventually(t, "registry available", cache.IsReady)

	conn.ws.Close()
	dropped := time.Now()
	next()
	if waited := time.Since(dropped); waited > time.Second {
		t.Errorf("reconnected after %s, want about %s", waited, rc.timing.minBackoff)
	}
}

// sendRegistries answers what the registry client asks on every connection.
func (fc *fakeConn) sendRegistries(entities string) {
	fc.t.Helper()
	for id, ask := range []string{"subscribe_events", "subscribe_events", "subscribe_events", "subscribe_events",
		"config/floor_registry/list", "config/area_registry/list", "config/device_registry/list", "config/entity_registry/list"} {
		fc.expect(id+1, ask)
		result := "[]"
		if ask == "config/entity_registry/list" {
			result = entities
		}
		fc.send(fmt.Sprintf(`{"id":%d,"type":"result","success":true,"result":%s}`, id+1, result))
	}
}

func TestRegistry_readsAgainAfterAChange(t *testing.T) {
	const changed = `{"id":3,"type":"event","event":{"event_type":"entity_registry_updated"}}`
	f := newFakeHA(t)
	cache := NewRegistryCache()
	rc := NewRegistryClient(f.URL, "token", cache)
	rc.timing.minBackoff = 10 * time.Millisecond
	go rc.Run()

	next := func() *fakeConn {
		t.Helper()
		select {
		case conn := <-f.conns:
			t.Cleanup(func() { conn.ws.Close() })
			return conn
		case <-time.After(5 * time.Second):
			t.Fatal("client did not connect")
			return nil
		}
	}
	hasID := func(entityID string) func() bool {
		return func() bool { return cache.RegistryID(entityID) == "abc" }
	}

	conn := next()
	conn.sendRegistries(`[{"id":"abc","entity_id":"switch.first"}]`)
	eventually(t, "the first name", hasID("switch.first"))
	conn.send(changed)

	conn = next()
	conn.send(changed) // announced while the registries are still being read
	conn.sendRegistries(`[{"id":"abc","entity_id":"switch.second"}]`)

	next().sendRegistries(`[{"id":"abc","entity_id":"switch.third"}]`)
	eventually(t, "the last name", hasID("switch.third"))
	if hasID("switch.first")() {
		t.Error("the old name still has a registry id")
	}
}

func TestRegistry_reconnectsWhenHomeAssistantGoesSilent(t *testing.T) {
	f := newFakeHA(t)
	cache := NewRegistryCache()
	rc := NewRegistryClient(f.URL, "token", cache)
	rc.timing = streamTiming{
		minBackoff: 10 * time.Millisecond, maxBackoff: time.Second,
		pingEvery: 50 * time.Millisecond, readTimeout: 300 * time.Millisecond,
	}
	go rc.Run()

	conn := <-f.conns
	defer conn.ws.Close()
	conn.sendRegistries("[]")
	conn.expect(9, "ping") // answered never, as when HA hangs

	select {
	case again := <-f.conns:
		again.ws.Close()
	case <-time.After(3 * time.Second):
		t.Fatal("still waiting on a dead connection")
	}
}
