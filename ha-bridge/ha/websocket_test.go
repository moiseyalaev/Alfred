package ha

import (
	"testing"
	"time"
)

func TestRegistry_retryWaitStartsOverAfterLoading(t *testing.T) {
	f := newFakeHA(t)
	cache := NewRegistryCache()
	rc := NewRegistryClient(f.URL, "token", cache)
	rc.minBackoff = 50 * time.Millisecond
	rc.maxBackoff = time.Minute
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
	for id, typ := range []string{"area", "device", "entity"} {
		conn.expect(id+1, "config/"+typ+"_registry/list")
		conn.send(`{"type":"result","success":true,"result":[]}`)
	}
	eventually(t, "registry available", cache.IsReady)

	conn.ws.Close()
	dropped := time.Now()
	next()
	if waited := time.Since(dropped); waited > time.Second {
		t.Errorf("reconnected after %s, want about %s", waited, rc.minBackoff)
	}
}
