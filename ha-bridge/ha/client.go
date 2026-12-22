package ha

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"log"
	"net/http"
	"net/url"
	"strings"
	"time"
)

// Client manages all communication with Home Assistant.
type Client struct {
	baseURL string
	token   string
	cache   *Cache
	http    *http.Client

	pollInterval    time.Duration // REST refresh while the event stream is down
	refreshInterval time.Duration // REST refresh while the event stream is up
	stream          streamTiming
}

func NewClient(baseURL, token string, cache *Cache) *Client {
	return &Client{
		baseURL: strings.TrimRight(baseURL, "/"),
		token:   token,
		cache:   cache,
		http:    &http.Client{Timeout: 10 * time.Second},

		pollInterval:    10 * time.Second,
		refreshInterval: 5 * time.Minute,
		stream:          defaultStreamTiming,
	}
}

func (c *Client) newRequest(method, path string, body io.Reader) (*http.Request, error) {
	req, err := http.NewRequest(method, c.baseURL+path, body)
	if err != nil {
		return nil, err
	}
	req.Header.Set("Authorization", "Bearer "+c.token)
	if body != nil {
		req.Header.Set("Content-Type", "application/json")
	}
	return req, nil
}

// Run keeps the entity cache current. State changes are pushed over the WebSocket
// stream; a REST refresh covers for it, slowly while the stream is up and at the
// polling rate while it is down.
func (c *Client) Run() {
	c.run(context.Background())
}

func (c *Client) run(ctx context.Context) {
	go c.runStream(ctx)

	c.refresh()
	lastRefresh := time.Now()
	ticker := time.NewTicker(c.pollInterval)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			if c.cache.isLive() && time.Since(lastRefresh) < c.refreshInterval {
				continue
			}
			c.refresh()
			lastRefresh = time.Now()
		}
	}
}

func (c *Client) refresh() {
	snap := c.cache.beginSnapshot()
	defer c.cache.cancelSnapshot(snap)
	states, err := c.fetchStates()
	if err != nil {
		log.Printf("ha refresh error: %v", err)
		return
	}
	c.cache.commitSnapshot(snap, states)
}

func (c *Client) fetchStates() ([]stateRecord, error) {
	req, err := c.newRequest("GET", "/api/states", nil)
	if err != nil {
		return nil, err
	}

	resp, err := c.http.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("HA returned %d", resp.StatusCode)
	}

	var states []stateRecord
	if err := json.NewDecoder(resp.Body).Decode(&states); err != nil {
		return nil, err
	}
	return states, nil
}

// FetchVersion returns the running Home Assistant version string (e.g. "2024.4.1").
func (c *Client) FetchVersion() (string, error) {
	req, err := c.newRequest("GET", "/api/config", nil)
	if err != nil {
		return "", err
	}

	resp, err := c.http.Do(req)
	if err != nil {
		return "", err
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		return "", fmt.Errorf("HA returned %d on /api/config", resp.StatusCode)
	}

	var result struct {
		Version string `json:"version"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&result); err != nil {
		return "", err
	}
	if result.Version == "" {
		return "", fmt.Errorf("HA did not report a version")
	}
	return result.Version, nil
}

// FetchAutomationConfig fetches the full YAML config for an automation from
// HA's config REST API. Returns the parsed JSON as a generic map.
func (c *Client) FetchAutomationConfig(id string) (map[string]interface{}, error) {
	return c.fetchConfig("automation", id)
}

// FetchScriptConfig fetches the full YAML config for a script from HA.
func (c *Client) FetchScriptConfig(id string) (map[string]interface{}, error) {
	return c.fetchConfig("script", id)
}

func (c *Client) fetchConfig(kind, id string) (map[string]interface{}, error) {
	req, err := c.newRequest("GET", configPath(kind, id), nil)
	if err != nil {
		return nil, err
	}
	resp, err := c.http.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()

	if resp.StatusCode == http.StatusNotFound {
		return nil, fmt.Errorf("not found")
	}
	if resp.StatusCode != http.StatusOK {
		body, _ := io.ReadAll(resp.Body)
		return nil, fmt.Errorf("HA returned %d: %s", resp.StatusCode, body)
	}
	var out map[string]interface{}
	if err := json.NewDecoder(resp.Body).Decode(&out); err != nil {
		return nil, err
	}
	if _, ok := out["id"]; !ok {
		out["id"] = id
	}
	return out, nil
}

// WriteAutomation writes an automation to automations.yaml via HA's config REST API
// and triggers a reload. The id is used as the automation's YAML key and becomes
// the entity_id suffix (e.g. id "my-auto" → automation.my_auto).
func (c *Client) WriteAutomation(id string, config map[string]interface{}) error {
	alias, _ := config["alias"].(string)
	log.Printf("write automation: id=%q alias=%q", id, alias)

	body, err := json.Marshal(config)
	if err != nil {
		return fmt.Errorf("failed to encode automation config: %w", err)
	}

	req, err := c.newRequest("POST", configPath("automation", id), bytes.NewReader(body))
	if err != nil {
		return err
	}

	resp, err := c.http.Do(req)
	if err != nil {
		log.Printf("write automation: request failed: %v", err)
		return err
	}
	defer resp.Body.Close()

	respBody, _ := io.ReadAll(resp.Body)
	log.Printf("write automation: HA responded %d — %s", resp.StatusCode, respBody)

	if resp.StatusCode >= 300 {
		return fmt.Errorf("HA returned %d when writing automation %q: %s", resp.StatusCode, id, respBody)
	}

	return c.reloadAutomations()
}

// WriteScript writes a script to HA via /api/config/script/config/{id} and reloads.
func (c *Client) WriteScript(id string, config map[string]interface{}) error {
	alias, _ := config["alias"].(string)
	log.Printf("write script: id=%q alias=%q", id, alias)

	body, err := json.Marshal(config)
	if err != nil {
		return fmt.Errorf("failed to encode script config: %w", err)
	}

	req, err := c.newRequest("POST", configPath("script", id), bytes.NewReader(body))
	if err != nil {
		return err
	}
	resp, err := c.http.Do(req)
	if err != nil {
		log.Printf("write script: request failed: %v", err)
		return err
	}
	defer resp.Body.Close()
	respBody, _ := io.ReadAll(resp.Body)
	log.Printf("write script: HA responded %d — %s", resp.StatusCode, respBody)
	if resp.StatusCode >= 300 {
		return fmt.Errorf("HA returned %d when writing script %q: %s", resp.StatusCode, id, respBody)
	}
	return c.reloadScripts()
}

func (c *Client) reloadScripts() error {
	log.Printf("reloading scripts")
	req, err := c.newRequest("POST", "/api/services/script/reload", nil)
	if err != nil {
		return err
	}
	resp, err := c.http.Do(req)
	if err != nil {
		log.Printf("reload scripts: request failed: %v", err)
		return err
	}
	defer resp.Body.Close()
	respBody, _ := io.ReadAll(resp.Body)
	if resp.StatusCode >= 300 {
		return fmt.Errorf("HA reload returned %d: %s", resp.StatusCode, respBody)
	}
	log.Printf("reload scripts: done (%d)", resp.StatusCode)
	return nil
}

func (c *Client) reloadAutomations() error {
	log.Printf("reloading automations")
	req, err := c.newRequest("POST", "/api/services/automation/reload", nil)
	if err != nil {
		return err
	}

	resp, err := c.http.Do(req)
	if err != nil {
		log.Printf("reload automations: request failed: %v", err)
		return err
	}
	defer resp.Body.Close()

	respBody, _ := io.ReadAll(resp.Body)
	if resp.StatusCode >= 300 {
		log.Printf("reload automations: HA returned %d — %s", resp.StatusCode, respBody)
		return fmt.Errorf("HA reload returned %d: %s", resp.StatusCode, respBody)
	}
	log.Printf("reload automations: done (%d)", resp.StatusCode)
	return nil
}

// FetchHistory returns HA's state history for the given entities since `since`,
// without attributes, exactly as HA's /api/history/period returns it.
func (c *Client) FetchHistory(entityIDs []string, since time.Time) (json.RawMessage, error) {
	q := url.Values{}
	q.Set("filter_entity_id", strings.Join(entityIDs, ","))
	q.Set("minimal_response", "")
	q.Set("no_attributes", "")
	// Without an end, HA returns only the first day after `since`.
	q.Set("end_time", time.Now().UTC().Format(time.RFC3339))
	path := "/api/history/period/" + since.UTC().Format(time.RFC3339) + "?" + q.Encode()
	req, err := c.newRequest("GET", path, nil)
	if err != nil {
		return nil, err
	}
	resp, err := c.http.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(resp.Body)
	if err != nil {
		return nil, err
	}
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("HA returned %d: %s", resp.StatusCode, body)
	}
	return body, nil
}

// configPath builds HA's config URL for an automation or script, escaping the id
// so it can't change the path or add a query string.
func configPath(kind, id string) string {
	return "/api/config/" + kind + "/config/" + url.PathEscape(id)
}
