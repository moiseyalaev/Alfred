package ha

import (
	"encoding/json"
	"fmt"
	"time"
)

const (
	templateSeconds  = 3 // for one template, as on HA's own template page
	templatesTimeout = 20 * time.Second
)

// Rendered is what a template gives on the current states, or why it gives nothing.
type Rendered struct {
	Result   json.RawMessage `json:"result,omitempty"`
	Error    string          `json:"error,omitempty"`
	Warnings []string        `json:"warnings,omitempty"`
}

// RenderTemplates has HA render templates on the current states, with the variables an
// automation would have. It changes nothing. The answers are in the order of the templates.
func (c *Client) RenderTemplates(templates []string, variables map[string]any) ([]Rendered, error) {
	conn, err := dialHA(c.baseURL, c.token)
	if err != nil {
		return nil, err
	}
	defer conn.Close()
	conn.SetReadDeadline(time.Now().Add(templatesTimeout))

	answers := make([]Rendered, len(templates))
	for i, template := range templates {
		request := map[string]any{
			"id": i + 1, "type": "render_template", "template": template,
			"timeout": templateSeconds, "report_errors": true,
		}
		if variables != nil {
			request["variables"] = variables
		}
		if err := conn.WriteJSON(request); err != nil {
			return nil, fmt.Errorf("render_template: %w", err)
		}
		if answers[i], err = readRendered(conn.ReadJSON, i+1); err != nil {
			return nil, fmt.Errorf("render_template: %w", err)
		}
	}
	return answers, nil
}

// readRendered reads up to the answer to one request. HA tries a template before it says that
// the request succeeded, so what it reports until then comes again.
func readRendered(read func(any) error, id int) (Rendered, error) {
	var rendered Rendered
	accepted := false
	for {
		var msg struct {
			wsMessage
			Error struct {
				Message string `json:"message"`
			} `json:"error"`
			Event struct {
				Result json.RawMessage `json:"result"`
				Error  string          `json:"error"`
				Level  string          `json:"level"`
			} `json:"event"`
		}
		if err := read(&msg); err != nil {
			return rendered, err
		}
		switch {
		case msg.ID != id: // an earlier template again, because a state changed
		case msg.Type == "result" && !msg.Success:
			return Rendered{Error: msg.Error.Message}, nil
		case msg.Type == "result":
			accepted = true
		case !accepted:
		case msg.Event.Error == "":
			rendered.Result = msg.Event.Result
			return rendered, nil
		case msg.Event.Level == "ERROR":
			return Rendered{Error: msg.Event.Error}, nil
		default:
			rendered.Warnings = append(rendered.Warnings, msg.Event.Error)
		}
	}
}
