package ha

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"time"
)

// repairTimeout is long because HA answers only after the integration or app has started.
const repairTimeout = 90 * time.Second

// Repaired is how an integration or app is doing after a repair.
type Repaired struct {
	State  string `json:"state"`
	Reason string `json:"reason"`
}

// Repair does one repair and returns the state afterwards. Whether it may happen is decided by
// the backend, which asks the user first.
func (c *Client) Repair(action, target string) (Repaired, error) {
	switch action {
	case "reload_integration":
		if err := c.postSlow("/api/config/config_entries/entry/"+url.PathEscape(target)+"/reload", nil); err != nil {
			return Repaired{}, err
		}
		return c.entryState(target)
	case "enable_integration":
		answers, err := c.commands(map[string]any{"type": "config_entries/disable", "entry_id": target, "disabled_by": nil})
		if err != nil {
			return Repaired{}, err
		}
		if answers[0] == nil {
			return Repaired{}, errors.New("Home Assistant refused to turn the integration on")
		}
		return c.entryState(target)
	case "restart_app":
		// Through Home Assistant, which works the same everywhere
		if err := c.postSlow("/api/services/hassio/addon_restart", map[string]any{"addon": target}); err != nil {
			return Repaired{}, err
		}
		apps, err := c.FetchApps()
		if err != nil {
			return Repaired{}, err
		}
		for _, app := range apps {
			if app.Slug == target {
				return Repaired{State: app.State}, nil
			}
		}
		return Repaired{}, fmt.Errorf("there is no app %q", target)
	case "pair_zigbee":
		return Repaired{State: "pairing"}, c.postSlow("/api/services/zha/permit", map[string]any{"duration": 120})
	case "restart_home_assistant":
		// HA checks its configuration first and refuses if it wouldn't start again
		return Repaired{State: "restarting"}, c.postSlow("/api/services/homeassistant/restart", nil)
	}
	return Repaired{}, fmt.Errorf("unknown repair %q", action)
}

func (c *Client) entryState(entryID string) (Repaired, error) {
	answers, err := c.commands(map[string]any{"type": "config_entries/get_single", "entry_id": entryID})
	if err != nil {
		return Repaired{}, err
	}
	var found struct {
		Entry Repaired `json:"config_entry"`
	}
	if answers[0] == nil {
		return Repaired{}, errors.New("the integration is gone")
	}
	err = json.Unmarshal(answers[0], &found)
	return found.Entry, err
}

// postSlow sends JSON to HA, waits long for the answer and turns a refusal into HA's own words.
func (c *Client) postSlow(path string, data map[string]any) error {
	status, answer, err := c.requestSlow("POST", path, data)
	if err != nil || status < 300 {
		return err
	}
	var said struct {
		Message string `json:"message"`
	}
	if json.Unmarshal(answer, &said) == nil && said.Message != "" {
		return fmt.Errorf("Home Assistant said: %s", said.Message)
	}
	return fmt.Errorf("Home Assistant returned %d", status)
}

// requestSlow is for what HA answers only once something has connected or started.
func (c *Client) requestSlow(method, path string, data map[string]any) (int, []byte, error) {
	var body io.Reader
	if method == "POST" {
		if data == nil {
			data = map[string]any{}
		}
		encoded, err := json.Marshal(data)
		if err != nil {
			return 0, nil, err
		}
		body = bytes.NewReader(encoded)
	}
	req, err := c.newRequest(method, path, body)
	if err != nil {
		return 0, nil, err
	}
	resp, err := (&http.Client{Timeout: repairTimeout}).Do(req)
	if err != nil {
		return 0, nil, err
	}
	defer resp.Body.Close()
	answer, err := io.ReadAll(resp.Body)
	return resp.StatusCode, answer, err
}
