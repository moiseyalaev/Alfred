package ha

import (
	"sort"
	"sync"
	"time"
)

// Entity mirrors the relevant fields from HA's /api/states response.
type Entity struct {
	EntityID    string                 `json:"entity_id"`
	State       string                 `json:"state"`
	Attributes  map[string]interface{} `json:"attributes"`
	LastChanged time.Time              `json:"last_changed"`
}

// stateRecord is an entity state as Home Assistant sends it. LastUpdated is only
// used to order states; it is kept out of Entity so the HTTP API doesn't expose it.
type stateRecord struct {
	Entity
	LastUpdated time.Time `json:"last_updated"`
}

// stateChange is one state_changed event. A nil state means the entity was removed.
type stateChange struct {
	entityID string
	state    *stateRecord
	firedAt  time.Time
}

// Cache holds the entity list with concurrent-read-safe access. It is fresh while
// the live event stream is up, or for ttl after the last full snapshot.
type Cache struct {
	mu       sync.RWMutex
	entities map[string]Entity
	cachedAt time.Time
	ttl      time.Duration
	live     bool

	lastSeq      int                    // sequence number of the newest snapshot begun
	committedSeq int                    // sequence number of the newest snapshot committed
	loading      map[*snapshot]struct{} // snapshots begun but not yet committed or cancelled
}

// snapshot is a full state load in progress. It records the changes that arrive
// while Home Assistant's answer is on its way, so committing can't undo them.
type snapshot struct {
	seq     int
	changes []stateChange
}

func NewCache() *Cache {
	return &Cache{
		entities: make(map[string]Entity),
		ttl:      10 * time.Second,
		loading:  make(map[*snapshot]struct{}),
	}
}

func (c *Cache) Set(entities []Entity) {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.entities = make(map[string]Entity, len(entities))
	for _, e := range entities {
		c.entities[e.EntityID] = e
	}
	c.cachedAt = time.Now()
}

// beginSnapshot must be called before the states are requested. Every snapshot
// must end in commitSnapshot or cancelSnapshot.
func (c *Cache) beginSnapshot() *snapshot {
	c.mu.Lock()
	defer c.mu.Unlock()
	c.lastSeq++
	s := &snapshot{seq: c.lastSeq}
	c.loading[s] = struct{}{}
	return s
}

// cancelSnapshot discards a snapshot. It does nothing after commitSnapshot.
func (c *Cache) cancelSnapshot(s *snapshot) {
	c.mu.Lock()
	defer c.mu.Unlock()
	delete(c.loading, s)
}

// commitSnapshot replaces the cache with the loaded states, then reapplies the
// changes received since beginSnapshot unless the loaded state is newer. It is
// ignored if a snapshot that began later has already been committed.
func (c *Cache) commitSnapshot(s *snapshot, states []stateRecord) {
	c.mu.Lock()
	defer c.mu.Unlock()
	delete(c.loading, s)
	if s.seq < c.committedSeq {
		return
	}
	c.committedSeq = s.seq

	merged := make(map[string]stateRecord, len(states))
	for _, st := range states {
		merged[st.EntityID] = st
	}
	for _, ch := range s.changes {
		loaded, exists := merged[ch.entityID]
		if ch.state == nil {
			if exists && !loaded.LastUpdated.After(ch.firedAt) {
				delete(merged, ch.entityID)
			}
		} else if !exists || !loaded.LastUpdated.After(ch.state.LastUpdated) {
			// Not in the snapshot: the entity was added after it was taken, or
			// removed before, in which case its removal event follows.
			merged[ch.entityID] = *ch.state
		}
	}

	c.entities = make(map[string]Entity, len(merged))
	for id, st := range merged {
		c.entities[id] = st.Entity
	}
	c.cachedAt = time.Now()
}

// applyChange applies one state_changed event.
func (c *Cache) applyChange(ch stateChange) {
	c.mu.Lock()
	defer c.mu.Unlock()
	if ch.state == nil {
		delete(c.entities, ch.entityID)
	} else {
		c.entities[ch.entityID] = ch.state.Entity
	}
	for s := range c.loading {
		s.changes = append(s.changes, ch)
	}
}

// setLive records whether state changes are currently being pushed to the cache.
func (c *Cache) setLive(live bool) {
	c.mu.Lock()
	defer c.mu.Unlock()
	if c.live && !live {
		c.cachedAt = time.Now() // everything up to now was pushed
	}
	c.live = live
}

func (c *Cache) isLive() bool {
	c.mu.RLock()
	defer c.mu.RUnlock()
	return c.live
}

func (c *Cache) All() []Entity {
	c.mu.RLock()
	defer c.mu.RUnlock()
	out := make([]Entity, 0, len(c.entities))
	for _, e := range c.entities {
		out = append(out, e)
	}
	return out
}

func (c *Cache) Get(entityID string) (Entity, bool) {
	c.mu.RLock()
	defer c.mu.RUnlock()
	e, ok := c.entities[entityID]
	return e, ok
}

func (c *Cache) IsStale() bool {
	c.mu.RLock()
	defer c.mu.RUnlock()
	return !c.live && time.Since(c.cachedAt) > c.ttl
}

// ---------------------------------------------------------------------------
// Registry types
// ---------------------------------------------------------------------------

// Area represents a Home Assistant area (room/zone).
type Area struct {
	ID         string
	Name       string
	FloorLevel *int // 0 is the ground floor; nil if the area has no floor, or the floor no level
}

// Device represents a Home Assistant device.
type Device struct {
	ID           string
	Name         string // the user's own name for it, if they gave it one
	AreaID       string // its own; roomOf also looks at the parent's
	ParentID     string // of a part of a bigger device, such as one outlet of a power strip
	Manufacturer string
	Model        string
}

// EntityMeta holds registry metadata for an entity.
// EntityID is used internally by RegistryCache.Set to build the lookup map.
type EntityMeta struct {
	EntityID   string // key — not exported in JSON
	RegistryID string // registry UUID, used by device triggers/conditions in YAML
	UniqueID   string // integration's id; for scripts it is the config key
	DeviceID   string
	AreaID     string // entity-level area; overrides Device.AreaID when set
	Category   string // "config" or "diagnostic" for a device's settings and technical readings
	Hidden     bool   // Home Assistant leaves it out of its own dashboards
}

// EnrichedEntity combines Entity state data with registry metadata.
type EnrichedEntity struct {
	Entity
	RegistryID   string `json:"registry_id,omitempty"` // stays the same when the entity is renamed
	AreaName     string `json:"area_name,omitempty"`
	DeviceName   string `json:"device_name,omitempty"`
	Manufacturer string `json:"manufacturer,omitempty"`
	Model        string `json:"model,omitempty"`
	FloorLevel   *int   `json:"floor_level,omitempty"`
	Category     string `json:"category,omitempty"`
	Hidden       bool   `json:"hidden,omitempty"`
}

// RegistryCache holds area, device, and entity registry data fetched via WebSocket.
type RegistryCache struct {
	mu       sync.RWMutex
	areas    map[string]Area
	devices  map[string]Device
	entities map[string]EntityMeta
	byRegID  map[string]string // registry UUID → entity_id
	ready    bool
}

// NewRegistryCache creates an empty RegistryCache.
func NewRegistryCache() *RegistryCache {
	return &RegistryCache{
		areas:    make(map[string]Area),
		devices:  make(map[string]Device),
		entities: make(map[string]EntityMeta),
	}
}

// Set atomically replaces all registry data and marks the cache as ready.
func (rc *RegistryCache) Set(areas []Area, devices []Device, entities []EntityMeta) {
	areaMap := make(map[string]Area, len(areas))
	for _, a := range areas {
		areaMap[a.ID] = a
	}

	deviceMap := make(map[string]Device, len(devices))
	for _, d := range devices {
		deviceMap[d.ID] = d
	}

	entityMap := make(map[string]EntityMeta, len(entities))
	byRegID := make(map[string]string, len(entities))
	for _, e := range entities {
		entityMap[e.EntityID] = e
		if e.RegistryID != "" {
			byRegID[e.RegistryID] = e.EntityID
		}
	}

	rc.mu.Lock()
	defer rc.mu.Unlock()
	rc.areas = areaMap
	rc.devices = deviceMap
	rc.entities = entityMap
	rc.byRegID = byRegID
	rc.ready = true
}

// SetDevice replaces one device, after a change.
func (rc *RegistryCache) SetDevice(d Device) {
	rc.mu.Lock()
	defer rc.mu.Unlock()
	rc.devices[d.ID] = d
}

// SetEntity replaces one entity, after a change that left its entity id as it was.
func (rc *RegistryCache) SetEntity(e EntityMeta) {
	rc.mu.Lock()
	defer rc.mu.Unlock()
	rc.entities[e.EntityID] = e
}

// roomOf returns the area a device is in: its own, or else that of the device it is a part of.
// The caller holds the lock.
func (rc *RegistryCache) roomOf(d Device) string {
	if d.AreaID == "" && d.ParentID != "" { // a parent has no parent itself
		return rc.devices[d.ParentID].AreaID
	}
	return d.AreaID
}

// IsReady returns true once the first successful registry fetch has completed.
func (rc *RegistryCache) IsReady() bool {
	rc.mu.RLock()
	defer rc.mu.RUnlock()
	return rc.ready
}

// RegistryID returns the id an entity keeps when it is renamed, or "" if it has none.
func (rc *RegistryCache) RegistryID(entityID string) string {
	rc.mu.RLock()
	defer rc.mu.RUnlock()
	return rc.entities[entityID].RegistryID
}

// WithRegistry adds everything the registries know about an entity to its state.
func (rc *RegistryCache) WithRegistry(e Entity) EnrichedEntity {
	out := EnrichedEntity{Entity: e}
	out.AreaName, out.DeviceName, out.Manufacturer, out.Model = rc.Enrich(e.EntityID)

	rc.mu.RLock()
	defer rc.mu.RUnlock()
	meta := rc.entities[e.EntityID]
	out.RegistryID, out.Category, out.Hidden = meta.RegistryID, meta.Category, meta.Hidden
	areaID := meta.AreaID
	if areaID == "" {
		areaID = rc.roomOf(rc.devices[meta.DeviceID])
	}
	out.FloorLevel = rc.areas[areaID].FloorLevel
	return out
}

// Enrich returns area name, device name, manufacturer, and model for an entity.
// Returns empty strings for any data that is missing or unknown.
func (rc *RegistryCache) Enrich(entityID string) (areaName, deviceName, manufacturer, model string) {
	rc.mu.RLock()
	defer rc.mu.RUnlock()

	meta, ok := rc.entities[entityID]
	if !ok {
		return
	}

	// Start with entity-level areaID; fall back to device-level areaID.
	resolvedAreaID := meta.AreaID

	if meta.DeviceID != "" {
		if dev, ok := rc.devices[meta.DeviceID]; ok {
			deviceName = dev.Name
			manufacturer = dev.Manufacturer
			model = dev.Model
			if resolvedAreaID == "" {
				resolvedAreaID = rc.roomOf(dev)
			}
		}
	}

	if resolvedAreaID != "" {
		if area, ok := rc.areas[resolvedAreaID]; ok {
			areaName = area.Name
		}
	}

	return
}

// Resolved describes what an opaque id from automation YAML refers to.
type Resolved struct {
	ID         string   `json:"id"`
	Type       string   `json:"type"` // "entity" or "device"
	EntityID   string   `json:"entity_id,omitempty"`
	EntityIDs  []string `json:"entity_ids,omitempty"`
	DeviceName string   `json:"device_name,omitempty"`
	AreaName   string   `json:"area_name,omitempty"`
}

// Resolve maps an entity registry id or a device id to readable entity ids.
func (rc *RegistryCache) Resolve(id string) (Resolved, bool) {
	rc.mu.RLock()
	entityID, isEntity := rc.byRegID[id]
	_, isDevice := rc.devices[id]
	var deviceEntities []string
	if isDevice {
		for _, e := range rc.entities {
			if e.DeviceID == id {
				deviceEntities = append(deviceEntities, e.EntityID)
			}
		}
	}
	rc.mu.RUnlock()

	switch {
	case isEntity:
		area, device, _, _ := rc.Enrich(entityID)
		return Resolved{ID: id, Type: "entity", EntityID: entityID, DeviceName: device, AreaName: area}, true
	case isDevice:
		sort.Strings(deviceEntities)
		rc.mu.RLock()
		dev := rc.devices[id]
		area := rc.areas[rc.roomOf(dev)].Name
		rc.mu.RUnlock()
		return Resolved{ID: id, Type: "device", EntityIDs: deviceEntities, DeviceName: dev.Name, AreaName: area}, true
	}
	return Resolved{}, false
}

// UniqueID returns the registry unique_id for an entity, or "" if unknown.
func (rc *RegistryCache) UniqueID(entityID string) string {
	rc.mu.RLock()
	defer rc.mu.RUnlock()
	return rc.entities[entityID].UniqueID
}
