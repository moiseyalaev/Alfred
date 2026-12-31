package ha

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"log"
	"net/http"
	"net/url"
	"reflect"
	"time"
)

// Some devices report their new state only after the service call has returned.
// settleTimeout is how long to wait for one, looking again every settlePoll.
// switchTimeout is for one that has yet to turn on or off. A room of Hue lights reports it
// more than a second after its lamps, and saying too early that it didn't work is wrong.
var (
	settleTimeout = time.Second
	switchTimeout = 5 * time.Second
	settlePoll    = 100 * time.Millisecond
)

// The state these services lead to. A device already in it has nothing left to report.
var expectedState = map[string]string{"turn_on": "on", "turn_off": "off"}

// Domains with no other states than those. A heater that was turned on may say "heat".
var onOffDomains = map[string]bool{
	"light": true, "switch": true, "input_boolean": true, "fan": true, "siren": true, "humidifier": true,
}

// CallService calls a Home Assistant service on the given entities and returns
// their states read live afterwards, not from the cache.
func (c *Client) CallService(domain, service string, entityIDs []string, data map[string]interface{}) ([]Entity, error) {
	payload := make(map[string]interface{}, len(data)+1)
	for k, v := range data {
		payload[k] = v
	}
	payload["entity_id"] = entityIDs
	body, err := json.Marshal(payload)
	if err != nil {
		return nil, fmt.Errorf("failed to encode service data: %w", err)
	}
	// The data is not logged: it can hold an alarm or lock code.
	log.Printf("call service: %s.%s on %v", domain, service, entityIDs)

	path := "/api/services/" + url.PathEscape(domain) + "/" + url.PathEscape(service)
	req, err := c.newRequest("POST", path, bytes.NewReader(body))
	if err != nil {
		return nil, err
	}
	resp, err := c.slow.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	respBody, err := io.ReadAll(resp.Body)
	if err != nil {
		return nil, err
	}
	if resp.StatusCode >= 300 {
		// This text is shown to the user, so prefer HA's own explanation.
		var answer struct {
			Message string `json:"message"`
		}
		if json.Unmarshal(respBody, &answer) == nil && answer.Message != "" {
			return nil, fmt.Errorf("Home Assistant said: %s", answer.Message)
		}
		return nil, fmt.Errorf("Home Assistant returned %d: %s", resp.StatusCode, respBody)
	}

	// HA answers with the states that changed during the call.
	var changed []Entity
	if err := json.Unmarshal(respBody, &changed); err != nil {
		log.Printf("call service: unexpected answer from HA: %v", err)
	}
	seen := make(map[string]bool, len(changed))
	for _, e := range changed {
		seen[e.EntityID] = true
	}
	// With options, such as a brightness, the right on/off state doesn't show it is finished.
	expected := ""
	if len(data) == 0 {
		expected = expectedState[service]
	}

	mustMatch := expected != "" && onOffDomains[domain]
	timeout := settleTimeout
	if mustMatch {
		timeout = switchTimeout
	}
	deadline := time.Now().Add(timeout)
	states := make([]Entity, 0, len(entityIDs))
	for _, id := range entityIDs {
		e, err := c.fetchState(id)
		// A group may report another change first, such as its brightness while its lamps go out
		if err == nil && (!seen[id] || mustMatch && e.State != expected) {
			e, err = c.waitForChange(e, expected, mustMatch, deadline)
		}
		if err != nil {
			// The service call itself worked, so don't report it as failed.
			log.Printf("call service: could not read back %s: %v", id, err)
			continue
		}
		states = append(states, e)
	}
	return states, nil
}

// waitForChange reads an entity until it has settled in a new state or the deadline
// passes, and returns what it read last. An empty expected state means any change
// counts; that change may come in steps, so it has settled once two reads agree.
// With mustMatch, only the expected state counts.
func (c *Client) waitForChange(before Entity, expected string, mustMatch bool, deadline time.Time) (Entity, error) {
	now := before
	settled := expected != "" && now.State == expected
	for !settled && time.Now().Before(deadline) {
		time.Sleep(settlePoll)
		last := now
		var err error
		if now, err = c.fetchState(before.EntityID); err != nil {
			return now, err
		}
		if mustMatch {
			settled = now.State == expected
		} else if expected != "" {
			settled = now.State != before.State
		} else {
			settled = !reflect.DeepEqual(now, before) && reflect.DeepEqual(now, last)
		}
	}
	return now, nil
}

func (c *Client) fetchState(entityID string) (Entity, error) {
	var e Entity
	req, err := c.newRequest("GET", "/api/states/"+url.PathEscape(entityID), nil)
	if err != nil {
		return e, err
	}
	resp, err := c.http.Do(req)
	if err != nil {
		return e, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return e, fmt.Errorf("HA returned %d", resp.StatusCode)
	}
	return e, json.NewDecoder(resp.Body).Decode(&e)
}
