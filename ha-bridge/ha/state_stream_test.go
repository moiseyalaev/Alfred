package ha

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/gorilla/websocket"
)

var t0 = time.Date(2026, 1, 1, 12, 0, 0, 0, time.UTC)

func at(sec int) time.Time { return t0.Add(time.Duration(sec) * time.Second) }

// stateJSON is a state object as HA sends it, last updated sec seconds after t0.
func stateJSON(id, state string, sec int) string {
	ts := at(sec).Format(time.RFC3339Nano)
	return fmt.Sprintf(`{"entity_id":%q,"state":%q,"attributes":{"friendly_name":%q},
		"last_changed":%q,"last_reported":%q,"last_updated":%q,
		"context":{"id":"c1","parent_id":null,"user_id":null}}`, id, state, id, ts, ts, ts)
}

// fakeHA serves HA's WebSocket API and GET /api/states. Tests drive each WebSocket
// connection themselves, through conns.
type fakeHA struct {
	*httptest.Server
	conns     chan *fakeConn
	restCalls atomic.Int32

	mu   sync.Mutex
	rest string // body of /api/states; "" answers 500
}

type fakeConn struct {
	t  *testing.T
	ws *websocket.Conn
}

func newFakeHA(t *testing.T) *fakeHA {
	f := &fakeHA{conns: make(chan *fakeConn, 10)}
	mux := http.NewServeMux()
	mux.HandleFunc("/api/states", func(w http.ResponseWriter, r *http.Request) {
		f.restCalls.Add(1)
		f.mu.Lock()
		defer f.mu.Unlock()
		if f.rest == "" {
			http.Error(w, "unavailable", http.StatusInternalServerError)
			return
		}
		fmt.Fprint(w, f.rest)
	})
	mux.HandleFunc("/api/websocket", func(w http.ResponseWriter, r *http.Request) {
		up := websocket.Upgrader{}
		ws, err := up.Upgrade(w, r, nil)
		if err != nil {
			return
		}
		ws.WriteJSON(map[string]string{"type": "auth_required", "ha_version": "2026.1.0"})
		var auth map[string]string
		if ws.ReadJSON(&auth) != nil || auth["type"] != "auth" || auth["access_token"] != "token" {
			ws.WriteJSON(map[string]string{"type": "auth_invalid"})
			ws.Close()
			return
		}
		ws.WriteJSON(map[string]string{"type": "auth_ok"})
		f.conns <- &fakeConn{t: t, ws: ws}
	})
	f.Server = httptest.NewServer(mux)
	t.Cleanup(f.Close)
	return f
}

func (f *fakeHA) setREST(body string) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.rest = body
}

// accept waits for the client's next connection and its two opening commands.
func (f *fakeHA) accept(t *testing.T) *fakeConn {
	t.Helper()
	select {
	case fc := <-f.conns:
		t.Cleanup(func() { fc.ws.Close() })
		fc.expect(subscribeID, "subscribe_events")
		fc.expect(getStatesID, "get_states")
		return fc
	case <-time.After(5 * time.Second):
		t.Fatal("client did not connect")
		return nil
	}
}

func (fc *fakeConn) expect(id int, typ string) {
	fc.t.Helper()
	fc.ws.SetReadDeadline(time.Now().Add(5 * time.Second))
	var cmd struct {
		ID        int    `json:"id"`
		Type      string `json:"type"`
		EventType string `json:"event_type"`
	}
	if err := fc.ws.ReadJSON(&cmd); err != nil {
		fc.t.Fatalf("waiting for %s: %v", typ, err)
	}
	if cmd.ID != id || cmd.Type != typ {
		fc.t.Fatalf("got command %+v, want id %d type %s", cmd, id, typ)
	}
	if typ == "subscribe_events" && cmd.EventType != "state_changed" && !strings.HasSuffix(cmd.EventType, "_registry_updated") {
		fc.t.Fatalf("subscribed to %q", cmd.EventType)
	}
}

func (fc *fakeConn) send(msg string) {
	fc.t.Helper()
	if err := fc.ws.WriteMessage(websocket.TextMessage, []byte(msg)); err != nil {
		fc.t.Fatalf("send: %v", err)
	}
}

func (fc *fakeConn) confirmSubscription() {
	fc.send(`{"id":1,"type":"result","success":true,"result":null}`)
}

func (fc *fakeConn) sendStates(states string) {
	fc.send(`{"id":2,"type":"result","success":true,"result":` + states + `}`)
}

func (fc *fakeConn) sendChange(id, newState string, sec int) {
	fc.send(fmt.Sprintf(`{"id":1,"type":"event","event":{"event_type":"state_changed",
		"data":{"entity_id":%q,"old_state":null,"new_state":%s},
		"origin":"LOCAL","time_fired":%q,"context":{"id":"c1","parent_id":null,"user_id":null}}}`,
		id, newState, at(sec).Format(time.RFC3339Nano)))
}

// startClient runs a client whose REST refreshes are too rare to matter, unless
// configure changes that.
func startClient(t *testing.T, f *fakeHA, configure func(*Client)) *Cache {
	cache := NewCache()
	c := NewClient(f.URL, "token", cache)
	c.pollInterval = time.Hour
	c.stream.minBackoff = 10 * time.Millisecond
	if configure != nil {
		configure(c)
	}
	ctx, cancel := context.WithCancel(context.Background())
	done := make(chan struct{})
	go func() { c.run(ctx); close(done) }()
	t.Cleanup(func() { cancel(); <-done })
	return cache
}

func eventually(t *testing.T, what string, cond func() bool) {
	t.Helper()
	deadline := time.Now().Add(5 * time.Second)
	for !cond() {
		if time.Now().After(deadline) {
			t.Fatalf("timed out waiting for: %s", what)
		}
		time.Sleep(2 * time.Millisecond)
	}
}

func waitState(t *testing.T, c *Cache, id, want string) {
	t.Helper()
	eventually(t, id+" = "+want, func() bool { return stateOf(c, id) == want })
}

// stateOf returns "" for an entity that isn't cached.
func stateOf(c *Cache, id string) string {
	e, _ := c.Get(id)
	return e.State
}

func TestStream_updateAddRemove(t *testing.T) {
	f := newFakeHA(t)
	cache := startClient(t, f, nil)
	fc := f.accept(t)
	fc.confirmSubscription()
	fc.sendStates("[" + stateJSON("light.a", "off", 0) + "," + stateJSON("light.b", "off", 0) + "]")
	waitState(t, cache, "light.b", "off")

	fc.sendChange("light.a", stateJSON("light.a", "on", 1), 1)
	waitState(t, cache, "light.a", "on")
	e, _ := cache.Get("light.a")
	if !e.LastChanged.Equal(at(1)) || e.Attributes["friendly_name"] != "light.a" {
		t.Errorf("event fields not applied: %+v", e)
	}

	fc.sendChange("light.new", stateJSON("light.new", "on", 2), 2)
	waitState(t, cache, "light.new", "on")

	// An event the client can't use must not break the stream.
	fc.send(`{"id":1,"type":"event","event":{"event_type":"state_changed","data":{"entity_id":"light.a"}}}`)

	fc.sendChange("light.b", "null", 3)
	eventually(t, "light.b removed", func() bool { _, ok := cache.Get("light.b"); return !ok })
	if got := len(cache.All()); got != 2 {
		t.Errorf("got %d entities, want 2", got)
	}
	if stateOf(cache, "light.a") != "on" {
		t.Error("malformed event changed light.a")
	}
}

func TestStream_eventsDuringSnapshotAreKept(t *testing.T) {
	f := newFakeHA(t)
	cache := startClient(t, f, nil)
	fc := f.accept(t)
	fc.confirmSubscription()
	fc.sendChange("light.newer_event", stateJSON("light.newer_event", "on", 5), 5)
	fc.sendChange("light.older_event", stateJSON("light.older_event", "on", 1), 1)
	fc.sendChange("light.added", stateJSON("light.added", "on", 5), 5)
	fc.sendChange("light.removed", "null", 5)
	fc.sendChange("light.readded", "null", 1)
	fc.sendStates("[" + stateJSON("light.newer_event", "off", 3) + "," +
		stateJSON("light.older_event", "off", 3) + "," +
		stateJSON("light.removed", "off", 3) + "," +
		stateJSON("light.readded", "off", 3) + "]")

	eventually(t, "stream live", cache.isLive)
	want := map[string]string{
		"light.newer_event": "on",
		"light.older_event": "off",
		"light.added":       "on",
		"light.removed":     "",
		"light.readded":     "off",
	}
	for id, state := range want {
		if got := stateOf(cache, id); got != state {
			t.Errorf("%s = %q, want %q", id, got, state)
		}
	}
}

func TestStream_reconnectResyncs(t *testing.T) {
	f := newFakeHA(t)
	cache := startClient(t, f, nil)
	fc := f.accept(t)
	fc.confirmSubscription()
	fc.sendStates("[" + stateJSON("light.a", "off", 0) + "," + stateJSON("light.gone", "on", 0) + "]")
	eventually(t, "stream live", cache.isLive)

	fc.ws.Close()
	eventually(t, "stream down", func() bool { return !cache.isLive() })
	if stateOf(cache, "light.a") != "off" {
		t.Error("cache was dropped while disconnected")
	}

	// While disconnected, light.a changed, light.gone was removed, light.new added.
	fc = f.accept(t)
	fc.confirmSubscription()
	fc.sendChange("light.new", stateJSON("light.new", "on", 9), 9) // before the snapshot arrives
	fc.sendStates("[" + stateJSON("light.a", "on", 5) + "," + stateJSON("light.new", "off", 6) + "]")
	eventually(t, "stream live again", cache.isLive)
	if a, n := stateOf(cache, "light.a"), stateOf(cache, "light.new"); a != "on" || n != "on" {
		t.Errorf("after resync light.a=%q light.new=%q, want on, on", a, n)
	}
	if _, ok := cache.Get("light.gone"); ok {
		t.Error("light.gone survived the resync")
	}

	fc.sendChange("light.a", stateJSON("light.a", "off", 10), 10)
	waitState(t, cache, "light.a", "off")
}

func TestStream_silentConnectionIsReplaced(t *testing.T) {
	f := newFakeHA(t)
	cache := startClient(t, f, func(c *Client) {
		c.stream.pingEvery = 50 * time.Millisecond
		c.stream.readTimeout = 400 * time.Millisecond
	})
	fc := f.accept(t)
	fc.confirmSubscription()
	fc.sendStates("[]")

	// Answered pings keep the connection up well past readTimeout.
	for id := firstPingID; id < firstPingID+16; id++ {
		fc.expect(id, "ping")
		fc.send(fmt.Sprintf(`{"id":%d,"type":"pong"}`, id))
	}
	if !cache.isLive() {
		t.Fatal("connection dropped although pings were answered")
	}

	// Then HA goes silent without closing the connection.
	eventually(t, "stream down", func() bool { return !cache.isLive() })
	f.accept(t)
}

func TestStream_pollsRESTWhileDown(t *testing.T) {
	f := newFakeHA(t)
	f.setREST("[" + stateJSON("light.a", "off", 0) + "]")
	cache := startClient(t, f, func(c *Client) { c.pollInterval = 10 * time.Millisecond })
	fc := f.accept(t)
	fc.send(`{"id":1,"type":"result","success":false,"error":{"code":"unauthorized","message":"no"}}`)
	waitState(t, cache, "light.a", "off")
	f.setREST("[" + stateJSON("light.a", "on", 1) + "]")
	waitState(t, cache, "light.a", "on")

	// Once the stream is up, polling stops until refreshInterval has passed.
	fc = f.accept(t)
	fc.confirmSubscription()
	fc.sendStates("[" + stateJSON("light.a", "on", 1) + "]")
	eventually(t, "stream live", cache.isLive)
	time.Sleep(50 * time.Millisecond) // let a poll already under way finish
	before := f.restCalls.Load()
	time.Sleep(200 * time.Millisecond)
	if got := f.restCalls.Load(); got != before {
		t.Errorf("%d REST refreshes while live, want 0", got-before)
	}
}

func TestStream_refreshesRESTWhileLive(t *testing.T) {
	f := newFakeHA(t)
	cache := startClient(t, f, func(c *Client) {
		c.pollInterval = 10 * time.Millisecond
		c.refreshInterval = 30 * time.Millisecond
	})
	fc := f.accept(t)
	fc.confirmSubscription()
	fc.sendStates("[" + stateJSON("light.a", "off", 0) + "]")
	eventually(t, "stream live", cache.isLive)
	f.setREST("[" + stateJSON("light.a", "on", 1) + "]")
	waitState(t, cache, "light.a", "on")
}

func TestCache_olderSnapshotIsIgnored(t *testing.T) {
	c := NewCache()
	older, newer := c.beginSnapshot(), c.beginSnapshot()
	c.commitSnapshot(newer, []stateRecord{{Entity: Entity{EntityID: "light.a", State: "on"}}})
	c.commitSnapshot(older, []stateRecord{{Entity: Entity{EntityID: "light.a", State: "off"}}})
	if got := stateOf(c, "light.a"); got != "on" {
		t.Errorf("light.a = %q, want on", got)
	}
	if len(c.loading) != 0 {
		t.Errorf("%d snapshots still recording", len(c.loading))
	}
}

func TestCache_notStaleWhileLive(t *testing.T) {
	c := NewCache()
	c.ttl = 0
	if !c.IsStale() {
		t.Error("an empty cache should be stale")
	}
	c.setLive(true)
	if c.IsStale() {
		t.Error("a live cache should not be stale")
	}
	c.setLive(false)
	if !c.IsStale() {
		t.Error("should be stale once the stream has been down for ttl")
	}
}

// The bridge's HTTP API encodes Entity, so its fields must not change.
func TestEntity_jsonFieldsUnchanged(t *testing.T) {
	var st stateRecord
	if err := json.Unmarshal([]byte(stateJSON("light.a", "on", 1)), &st); err != nil {
		t.Fatal(err)
	}
	b, _ := json.Marshal(st.Entity)
	want := `{"entity_id":"light.a","state":"on","attributes":{"friendly_name":"light.a"},"last_changed":"2026-01-01T12:00:01Z"}`
	if string(b) != want {
		t.Errorf("got  %s\nwant %s", b, want)
	}
}
