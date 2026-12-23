package ha

import (
	"encoding/json"
	"fmt"
	"slices"
)

// FetchServices returns the names of every action HA offers, by domain.
func (c *Client) FetchServices() (map[string][]string, error) {
	answers, err := c.commands(command("get_services"))
	if err != nil {
		return nil, err
	}
	var byDomain map[string]map[string]json.RawMessage
	if err := json.Unmarshal(answers[0], &byDomain); err != nil {
		return nil, fmt.Errorf("get_services: %w", err)
	}
	names := make(map[string][]string, len(byDomain))
	for domain, services := range byDomain {
		names[domain] = make([]string, 0, len(services))
		for name := range services {
			names[domain] = append(names[domain], name)
		}
		slices.Sort(names[domain])
	}
	return names, nil
}

// CheckConfig asks HA whether it could load these triggers, conditions and
// actions, without saving anything. It answers {part: {valid, error}}.
func (c *Client) CheckConfig(parts map[string]any) (json.RawMessage, error) {
	request := command("validate_config")
	for _, part := range []string{"triggers", "conditions", "actions"} {
		if value, ok := parts[part]; ok {
			request[part] = value
		}
	}
	answers, err := c.commands(request)
	if err != nil {
		return nil, err
	}
	if answers[0] == nil {
		return nil, fmt.Errorf("HA refused to check the config")
	}
	return answers[0], nil
}
