package ha

import (
	"encoding/json"
	"fmt"
)

// Understand asks HA's own voice assistant what a sentence means, without
// carrying it out. The answer is null when HA can't make anything of it.
func (c *Client) Understand(sentence string) (json.RawMessage, error) {
	answers, err := c.commands(map[string]any{
		"type":      "conversation/agent/homeassistant/debug",
		"sentences": []string{sentence},
	})
	if err != nil {
		return nil, err
	}
	var answer struct {
		Results []json.RawMessage `json:"results"`
	}
	if answers[0] == nil {
		return nil, fmt.Errorf("HA has no Assist, or refused to use it")
	}
	if err := json.Unmarshal(answers[0], &answer); err != nil || len(answer.Results) != 1 {
		return nil, fmt.Errorf("unexpected answer from Assist: %s", answers[0])
	}
	return answer.Results[0], nil
}
