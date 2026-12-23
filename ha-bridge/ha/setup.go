package ha

import (
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"regexp"
)

// HA's step-by-step forms: setting up or signing in to an integration, and fixing a repair.
var flowPaths = map[string]string{
	"config": "/api/config/config_entries/flow",
	"repair": "/api/repairs/issues/fix",
}

var flowID = regexp.MustCompile(`^[A-Za-z0-9]+$`)

// StartFlow opens a form and returns its first step as HA sends it, with the HTTP status.
func (c *Client) StartFlow(kind string, data map[string]any) (int, []byte, error) {
	path, ok := flowPaths[kind]
	if !ok {
		return 0, nil, fmt.Errorf("unknown kind of form %q", kind)
	}
	return c.requestSlow("POST", path, data)
}

// Flow reads (GET), answers (POST) or cancels (DELETE) an open form. The answer can hold a
// password, so nothing here may log it.
func (c *Client) Flow(method, kind, id string, data map[string]any) (int, []byte, error) {
	path, ok := flowPaths[kind]
	if !ok || !flowID.MatchString(id) {
		return 0, nil, errors.New("unknown form")
	}
	return c.requestSlow(method, path+"/"+id, data)
}

// FetchSetupHandlers lists the integrations that can be set up with a form.
func (c *Client) FetchSetupHandlers() (json.RawMessage, error) {
	status, body, err := c.requestSlow("GET", "/api/config/config_entries/flow_handlers", nil)
	if err == nil && status != http.StatusOK {
		err = fmt.Errorf("Home Assistant returned %d", status)
	}
	return body, err
}

// FetchTranslations returns the English texts of an integration's forms, by key.
func (c *Client) FetchTranslations(integration, category string) (json.RawMessage, error) {
	answers, err := c.commands(map[string]any{
		"type": "frontend/get_translations", "language": "en", "category": category,
		"integration": []string{integration}, "config_flow": false,
	})
	if err != nil {
		return nil, err
	}
	var found struct {
		Resources json.RawMessage `json:"resources"`
	}
	if answers[0] != nil {
		if err := json.Unmarshal(answers[0], &found); err != nil {
			return nil, err
		}
	}
	if found.Resources == nil {
		return json.RawMessage("{}"), nil
	}
	return found.Resources, nil
}
