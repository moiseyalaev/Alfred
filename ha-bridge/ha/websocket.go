package ha

import (
	"cmp"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"net/http"
	"strings"
	"time"

	"github.com/gorilla/websocket"
)

// RegistryClient connects to HA's WebSocket API to fetch area, device,
// and entity registry data. Registry data changes infrequently, so we
// fetch it on connect and reconnect when Home Assistant says it changed.
//
// Entity states come over a separate connection; see state_stream.go.
type RegistryClient struct {
	haURL string
	token string
	cache *RegistryCache

	timing streamTiming
}

// NewRegistryClient creates a new RegistryClient.
func NewRegistryClient(haURL, token string, cache *RegistryCache) *RegistryClient {
	return &RegistryClient{
		haURL: strings.TrimRight(haURL, "/"),
		token: token,
		cache: cache,

		timing: defaultStreamTiming,
	}
}

// Run is a blocking reconnect loop. It connects to HA WebSocket, authenticates,
// fetches all registries, then waits before reconnecting on failure. The wait
// grows with each failure in a row and starts over once the registries load.
func (rc *RegistryClient) Run() {
	backoff := rc.timing.minBackoff
	for {
		loaded, err := rc.connect()
		if loaded {
			backoff = rc.timing.minBackoff
		}
		if errors.Is(err, errRegistryChanged) {
			// Changes often come many at a time, and in a large home each reading is megabytes for us and for HA
			time.Sleep(rc.timing.settle)
			continue
		}
		log.Printf("registry client: error: %v — retrying in %s", err, backoff)
		time.Sleep(backoff)
		backoff = min(backoff*2, rc.timing.maxBackoff)
	}
}

// wsMessage is a generic WebSocket message envelope.
type wsMessage struct {
	Type    string          `json:"type"`
	ID      int             `json:"id,omitempty"`
	Success bool            `json:"success,omitempty"`
	Result  json.RawMessage `json:"result,omitempty"`
	Error   struct {
		Message string `json:"message"`
	} `json:"error"`
}

var errRegistryChanged = errors.New("a registry changed")

// connect performs one full connection cycle: authenticate + fetch registries,
// then hold the connection until it fails. loaded reports whether the registries
// were fetched.
func (rc *RegistryClient) connect() (loaded bool, err error) {
	conn, err := dialHA(rc.haURL, rc.token)
	if err != nil {
		return false, err
	}
	defer conn.Close()
	log.Printf("registry client: authenticated")

	// Subscribe first, so that a change made while the registries are read isn't missed.
	session := &registrySession{conn: conn, readTimeout: rc.timing.readTimeout}
	for _, registry := range []string{"area", "device", "entity", "floor"} {
		if _, err := session.request("subscribe_events", registry+"_registry_updated"); err != nil {
			return false, fmt.Errorf("subscribe: %w", err)
		}
	}

	if err := session.load(rc.cache); err != nil {
		return false, err
	}

	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	// From here on only pingLoop writes to conn.
	go pingLoop(ctx, conn, rc.timing.pingEvery, session.lastID+1)

	// Hold the connection open until it drops or something is renamed or moved.
	// Reconnecting then reads everything again.
	for !session.changed {
		if _, err := session.read(); err != nil {
			return true, fmt.Errorf("connection lost: %w", err)
		}
	}
	return true, errRegistryChanged
}

// registrySession sends commands on one connection and notes changes that are announced in between.
type registrySession struct {
	conn    *websocket.Conn
	lastID  int
	changed bool
	// How long HA may be silent before the connection is considered dead; 0 leaves the deadline to the caller.
	readTimeout time.Duration
}

func (s *registrySession) read() (wsMessage, error) {
	if s.readTimeout > 0 {
		s.conn.SetReadDeadline(time.Now().Add(s.readTimeout))
	}
	var msg wsMessage
	err := s.conn.ReadJSON(&msg)
	s.changed = s.changed || msg.Type == "event"
	return msg, err
}

func (s *registrySession) request(typ, eventType string) (json.RawMessage, error) {
	var fields map[string]any
	if eventType != "" {
		fields = map[string]any{"event_type": eventType}
	}
	return s.command(typ, fields)
}

// command sends one command and returns its result, or HA's reason for refusing it.
func (s *registrySession) command(typ string, fields map[string]any) (json.RawMessage, error) {
	s.lastID++
	command := map[string]any{"id": s.lastID, "type": typ}
	for name, value := range fields {
		command[name] = value
	}
	if err := s.conn.WriteJSON(command); err != nil {
		return nil, err
	}
	for {
		msg, err := s.read()
		if err != nil {
			return nil, err
		}
		if msg.Type != "result" || msg.ID != s.lastID {
			continue
		}
		if !msg.Success {
			return nil, fmt.Errorf("%s failed: %s", typ, msg.Error.Message)
		}
		return msg.Result, nil
	}
}

// load reads all registries into the cache.
func (s *registrySession) load(cache *RegistryCache) error {
	areas, err := s.fetchAreas()
	if err != nil {
		return fmt.Errorf("fetch areas: %w", err)
	}
	devices, err := s.fetchDevices()
	if err != nil {
		return fmt.Errorf("fetch devices: %w", err)
	}
	entities, err := s.fetchEntities()
	if err != nil {
		return fmt.Errorf("fetch entities: %w", err)
	}
	cache.Set(areas, devices, entities)
	log.Printf("registry client: registry loaded — %d areas, %d devices, %d entities",
		len(areas), len(devices), len(entities))
	return nil
}

// handshakeTimeout bounds each wait for HA during authentication.
const handshakeTimeout = 10 * time.Second

// dialHA opens an authenticated connection to HA's WebSocket API.
func dialHA(haURL, token string) (*websocket.Conn, error) {
	wsURL := toWSURL(haURL) + "/api/websocket"
	log.Printf("ha websocket: connecting to %s", wsURL)

	dialer := websocket.Dialer{Proxy: http.ProxyFromEnvironment, HandshakeTimeout: handshakeTimeout}
	conn, _, err := dialer.Dial(wsURL, nil)
	if err != nil {
		return nil, fmt.Errorf("dial: %w", err)
	}
	if err := authenticate(conn, token); err != nil {
		conn.Close()
		return nil, err
	}
	return conn, nil
}

func authenticate(conn *websocket.Conn, token string) error {
	conn.SetReadDeadline(time.Now().Add(handshakeTimeout))
	defer conn.SetReadDeadline(time.Time{})

	// Step 1: receive auth_required
	var msg wsMessage
	if err := conn.ReadJSON(&msg); err != nil {
		return fmt.Errorf("read auth_required: %w", err)
	}
	if msg.Type != "auth_required" {
		return fmt.Errorf("expected auth_required, got %q", msg.Type)
	}

	// Step 2: send auth
	authMsg := map[string]string{
		"type":         "auth",
		"access_token": token,
	}
	if err := conn.WriteJSON(authMsg); err != nil {
		return fmt.Errorf("write auth: %w", err)
	}

	// Step 3: receive auth_ok
	if err := conn.ReadJSON(&msg); err != nil {
		return fmt.Errorf("read auth_ok: %w", err)
	}
	if msg.Type == "auth_invalid" {
		return fmt.Errorf("authentication failed: auth_invalid")
	}
	if msg.Type != "auth_ok" {
		return fmt.Errorf("expected auth_ok, got %q", msg.Type)
	}
	return nil
}

// fetchFloorLevels returns the level of each floor that has one, by floor id.
func (s *registrySession) fetchFloorLevels() (map[string]*int, error) {
	result, err := s.request("config/floor_registry/list", "")
	if err != nil {
		return nil, err
	}

	var raw []struct {
		FloorID string `json:"floor_id"`
		Level   *int   `json:"level"`
	}
	if err := json.Unmarshal(result, &raw); err != nil {
		return nil, err
	}

	levels := make(map[string]*int, len(raw))
	for _, r := range raw {
		levels[r.FloorID] = r.Level
	}
	return levels, nil
}

// fetchAreas sends the floor and area registry list requests and parses the responses.
func (s *registrySession) fetchAreas() ([]Area, error) {
	levels, err := s.fetchFloorLevels()
	if err != nil {
		return nil, err
	}

	result, err := s.request("config/area_registry/list", "")
	if err != nil {
		return nil, err
	}

	var raw []struct {
		AreaID  string `json:"area_id"`
		Name    string `json:"name"`
		FloorID string `json:"floor_id"`
	}
	if err := json.Unmarshal(result, &raw); err != nil {
		return nil, err
	}

	areas := make([]Area, 0, len(raw))
	for _, r := range raw {
		areas = append(areas, Area{ID: r.AreaID, Name: r.Name, FloorLevel: levels[r.FloorID]})
	}
	return areas, nil
}

// fetchDevices sends the device registry list request and parses the response.
func (s *registrySession) fetchDevices() ([]Device, error) {
	result, err := s.request("config/device_registry/list", "")
	if err != nil {
		return nil, err
	}

	var raw []rawDevice
	if err := json.Unmarshal(result, &raw); err != nil {
		return nil, err
	}
	devices := make([]Device, 0, len(raw))
	for _, r := range raw {
		devices = append(devices, r.device())
	}
	return devices, nil
}

// rawDevice is a device as HA lists it, and as it answers a change.
type rawDevice struct {
	ID           string `json:"id"`
	Name         string `json:"name"`
	NameByUser   string `json:"name_by_user"`
	AreaID       string `json:"area_id"`
	ParentID     string `json:"parent_device_id"`
	Manufacturer string `json:"manufacturer"`
	Model        string `json:"model"`
}

func (r rawDevice) device() Device {
	return Device{
		ID: r.ID, Name: cmp.Or(r.NameByUser, r.Name), AreaID: r.AreaID, ParentID: r.ParentID,
		Manufacturer: r.Manufacturer, Model: r.Model,
	}
}

// fetchEntities sends the entity registry list request and parses the response.
func (s *registrySession) fetchEntities() ([]EntityMeta, error) {
	result, err := s.request("config/entity_registry/list", "")
	if err != nil {
		return nil, err
	}

	var raw []rawEntity
	if err := json.Unmarshal(result, &raw); err != nil {
		return nil, err
	}
	entities := make([]EntityMeta, 0, len(raw))
	for _, r := range raw {
		entities = append(entities, r.meta())
	}
	return entities, nil
}

// rawEntity is an entity as HA lists it, and as it answers a change.
type rawEntity struct {
	ID       string  `json:"id"`
	UniqueID string  `json:"unique_id"`
	EntityID string  `json:"entity_id"`
	DeviceID string  `json:"device_id"`
	AreaID   string  `json:"area_id"`
	Category string  `json:"entity_category"`
	HiddenBy *string `json:"hidden_by"`
}

func (r rawEntity) meta() EntityMeta {
	return EntityMeta{
		EntityID: r.EntityID, RegistryID: r.ID, UniqueID: r.UniqueID, DeviceID: r.DeviceID, AreaID: r.AreaID,
		Category: r.Category, Hidden: r.HiddenBy != nil,
	}
}

// toWSURL converts http:// to ws:// and https:// to wss://.
func toWSURL(u string) string {
	if strings.HasPrefix(u, "https://") {
		return "wss://" + strings.TrimPrefix(u, "https://")
	}
	return "ws://" + strings.TrimPrefix(u, "http://")
}
