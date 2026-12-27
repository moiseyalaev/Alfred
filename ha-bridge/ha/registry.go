package ha

import (
	"encoding/json"
	"errors"
	"fmt"
	"slices"
	"time"
)

// Registry is how the home is organized, unchanged from HA: rooms (areas), floors, and what
// each device and entity is called and which room it is in.
type Registry struct {
	Floors   json.RawMessage `json:"floors"`
	Areas    json.RawMessage `json:"areas"`
	Devices  json.RawMessage `json:"devices"`
	Entities json.RawMessage `json:"entities"`
}

// FetchRegistry reads the registries from HA, not from the cache, for whoever is about to change them.
func (c *Client) FetchRegistry() (Registry, error) {
	answers, err := c.commands(
		command("config/floor_registry/list"), command("config/area_registry/list"),
		command("config/device_registry/list"), command("config/entity_registry/list"),
	)
	if err != nil {
		return Registry{}, err
	}
	if slices.ContainsFunc(answers, func(a json.RawMessage) bool { return a == nil }) {
		return Registry{}, errors.New("HA refused to list its rooms and devices")
	}
	return Registry{answers[0], answers[1], answers[2], answers[3]}, nil
}

// registryFields is everything ChangeRegistry may send, by command. HA would also take a new
// entity id, which breaks automations, or turn a device off.
var registryFields = map[string][]string{
	"device_registry/update": {"device_id", "area_id", "name_by_user"},
	"entity_registry/update": {"entity_id", "area_id", "name", "hidden_by"},
	"area_registry/create":   {"name", "floor_id"},
	"area_registry/update":   {"area_id", "name", "floor_id"},
	"area_registry/delete":   {"area_id"},
	"floor_registry/create":  {"name", "level"},
}

// RegistryChange is one command, such as "device_registry/update", with its fields.
type RegistryChange struct {
	Command string         `json:"command"`
	Fields  map[string]any `json:"fields"`
}

// ErrNotARegistryChange is for a change that ChangeRegistry doesn't do.
var ErrNotARegistryChange = errors.New("not a change of the registry")

// ChangeRegistry makes the changes in order, stops at the first that HA refuses, and returns how
// many were made. The cache has them when it returns, so that the next question about the home is
// answered with the new rooms.
func (c *Client) ChangeRegistry(changes []RegistryChange, cache *RegistryCache) (done int, err error) {
	for _, change := range changes {
		allowed, ok := registryFields[change.Command]
		if !ok {
			return 0, fmt.Errorf("%w: %q", ErrNotARegistryChange, change.Command)
		}
		for field := range change.Fields {
			if !slices.Contains(allowed, field) {
				return 0, fmt.Errorf("%w: %s with %q", ErrNotARegistryChange, change.Command, field)
			}
		}
	}

	conn, err := dialHA(c.baseURL, c.token)
	if err != nil {
		return 0, err
	}
	defer conn.Close()
	conn.SetReadDeadline(time.Now().Add(commandsTimeout))
	session := &registrySession{conn: conn}
	for _, change := range changes {
		if _, err = session.command("config/"+change.Command, change.Fields); err != nil {
			break
		}
		done++
	}
	if done > 0 {
		// The registry client also reads them again, but only after a moment
		if loadErr := session.load(cache); loadErr != nil && err == nil {
			err = fmt.Errorf("changed, but could not read the result: %w", loadErr)
		}
	}
	return done, err
}
