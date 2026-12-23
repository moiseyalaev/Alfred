package ha

import (
	"encoding/json"
	"fmt"
	"time"
)

// commandsTimeout bounds one call of commands after authentication.
const commandsTimeout = 20 * time.Second

// Connections is what HA knows about its integrations, unchanged. A part is null when HA
// doesn't have it, such as repairs in a minimal installation.
type Connections struct {
	Entries  json.RawMessage `json:"entries"`  // integrations that are set up, without their settings
	Flows    json.RawMessage `json:"flows"`    // discovered devices, and integrations that need a new sign-in
	Issues   json.RawMessage `json:"issues"`   // Settings > Repairs
	Devices  json.RawMessage `json:"devices"`  // device registry
	Entities json.RawMessage `json:"entities"` // entity registry
}

// FetchConnections reads the state of every integration. HA only serves some of this over
// WebSocket, and only to admin users.
func (c *Client) FetchConnections() (Connections, error) {
	var found Connections
	answers, err := c.commands(
		command("config_entries/get"), command("config_entries/flow/progress"), command("repairs/list_issues"),
		command("config/device_registry/list"), command("config/entity_registry/list"),
	)
	if err != nil {
		return found, err
	}
	found = Connections{answers[0], answers[1], answers[2], answers[3], answers[4]}
	if found.Entries == nil {
		return found, fmt.Errorf("HA refused to list its integrations; the token must belong to an administrator")
	}
	return found, nil
}

// FetchErrors returns the warnings and errors HA has logged since it started. HA groups
// repeated ones and keeps the last 50.
func (c *Client) FetchErrors() (json.RawMessage, error) {
	answers, err := c.commands(command("system_log/list"))
	if err != nil {
		return nil, err
	}
	if answers[0] == nil {
		return nil, fmt.Errorf("HA has no error log, or refused to show it")
	}
	return answers[0], nil
}

// command is a WebSocket command without parameters.
func command(typ string) map[string]any {
	return map[string]any{"type": typ}
}

// commands runs WebSocket commands on one connection and returns their
// results in the same order, nil for each that HA refused or doesn't know.
func (c *Client) commands(requests ...map[string]any) ([]json.RawMessage, error) {
	conn, err := dialHA(c.baseURL, c.token)
	if err != nil {
		return nil, err
	}
	defer conn.Close()
	conn.SetReadDeadline(time.Now().Add(commandsTimeout))

	results := make([]json.RawMessage, len(requests))
	for i, request := range requests {
		typ := request["type"]
		request["id"] = i + 1
		if err := conn.WriteJSON(request); err != nil {
			return nil, fmt.Errorf("%v: %w", typ, err)
		}
		var msg wsMessage
		if err := conn.ReadJSON(&msg); err != nil {
			return nil, fmt.Errorf("%v: %w", typ, err)
		}
		if msg.Success {
			results[i] = msg.Result
		}
	}
	return results, nil
}
