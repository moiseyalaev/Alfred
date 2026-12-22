package ha

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"log"
	"net/http"
	"net/url"
	"time"
)

// settleDelay is how long to wait before reading back an entity that did not
// change during the service call, because some devices report late.
var settleDelay = time.Second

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
	resp, err := c.http.Do(req)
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
	for _, id := range entityIDs {
		if !seen[id] {
			time.Sleep(settleDelay)
			break
		}
	}

	states := make([]Entity, 0, len(entityIDs))
	for _, id := range entityIDs {
		e, err := c.fetchState(id)
		if err != nil {
			// The service call itself worked, so don't report it as failed.
			log.Printf("call service: could not read back %s: %v", id, err)
			continue
		}
		states = append(states, e)
	}
	return states, nil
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
