package ha

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"log"
	"math"
	"net/http"
	"net/url"
	"reflect"
	"slices"
	"time"
)

// Some devices report their new state only after the service call has returned.
// settleTimeout is how long to wait for one when it isn't known what it will report,
// looking again every settlePoll.
var (
	settleTimeout = time.Second
	settlePoll    = 100 * time.Millisecond
)

// Expectation is what the entities should report once they have followed. The backend
// decides what that is, in expected.py.
type Expectation struct {
	States    []string `json:"states"`     // one of these, if there are any
	NotStates []string `json:"not_states"` // and none of these
	Attribute string   `json:"attribute"`  // and this number, if named
	Value     float64  `json:"value"`
	Within    float64  `json:"within"`
	Loose     bool     `json:"loose"`   // any other change of the entity will do for the number
	Seconds   float64  `json:"seconds"` // how long to wait for it
}

func (x *Expectation) stateMet(e Entity) bool {
	return (len(x.States) == 0 || slices.Contains(x.States, e.State)) && !slices.Contains(x.NotStates, e.State)
}

func (x *Expectation) met(e Entity) bool {
	if !x.stateMet(e) || x.Attribute == "" {
		return x.stateMet(e)
	}
	value, isNumber := e.Attributes[x.Attribute].(float64)
	return isNumber && math.Abs(value-x.Value) <= x.Within
}

// CallService calls a Home Assistant service on the given entities and returns
// their states read live afterwards, not from the cache. It waits until they report what
// is expected; without an expectation, for a short time until they report any change.
func (c *Client) CallService(domain, service string, entityIDs []string, data map[string]interface{}, expect *Expectation) ([]Entity, error) {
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
	start := time.Now()
	states := make([]Entity, 0, len(entityIDs))
	for _, id := range entityIDs {
		e, err := c.fetchState(id)
		if err == nil {
			e, err = c.waitUntilSettled(e, seen[id], expect, len(data) > 0, start)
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

// waitUntilSettled reads an entity until it has settled or the time since start is up, and
// returns what it read last. A change may come in steps, so it has settled once two reads agree.
// hasChanged: Home Assistant already reported a change. That needn't be the end: a group can
// report the brightness of its lamps before it reports that it is off.
func (c *Client) waitUntilSettled(before Entity, hasChanged bool, expect *Expectation, hasData bool, start time.Time) (Entity, error) {
	var last *Entity
	for now := before; ; {
		// Whether its options, such as a brightness, show too
		changed := hasChanged || last != nil && !reflect.DeepEqual(now, before) && reflect.DeepEqual(now, *last)
		wait := settleTimeout
		if expect == nil {
			if changed {
				return now, nil
			}
		} else if expect.met(now) && (!hasData || expect.Attribute != "" || changed) {
			return now, nil
		} else if expect.Loose && expect.stateMet(now) && changed {
			return now, nil
		} else if !expect.met(now) {
			wait = time.Duration(expect.Seconds * float64(time.Second))
		}
		if time.Since(start) >= wait {
			return now, nil
		}
		time.Sleep(settlePoll)
		previous := now
		last = &previous
		var err error
		if now, err = c.fetchState(before.EntityID); err != nil {
			return now, err
		}
	}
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
