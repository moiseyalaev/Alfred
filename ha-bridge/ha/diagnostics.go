package ha

import (
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strings"
	"time"
)

// tracesTimeout bounds a whole FetchTraces call after authentication.
const tracesTimeout = 15 * time.Second

// FetchTraces returns every stored execution trace of an automation or script,
// as HA's trace/get returns them. HA keeps the last 5 runs by default and only
// serves traces over WebSocket, to admin users. The connection is opened per
// call because traces are only read while the user is debugging something.
// Without an id it returns the runs of the whole domain as trace/list has them:
// when each started, how it ended and its last step, but not the other steps.
func (c *Client) FetchTraces(domain, id string) ([]json.RawMessage, error) {
	conn, err := dialHA(c.baseURL, c.token)
	if err != nil {
		return nil, err
	}
	defer conn.Close()
	conn.SetReadDeadline(time.Now().Add(tracesTimeout))

	nextID := 0
	call := func(msgType, runID string) (json.RawMessage, string, error) {
		nextID++
		req := map[string]interface{}{"id": nextID, "type": msgType, "domain": domain}
		if id != "" {
			req["item_id"] = id
		}
		if runID != "" {
			req["run_id"] = runID
		}
		if err := conn.WriteJSON(req); err != nil {
			return nil, "", fmt.Errorf("%s: %w", msgType, err)
		}
		var msg struct {
			wsMessage
			Error struct {
				Code    string `json:"code"`
				Message string `json:"message"`
			} `json:"error"`
		}
		if err := conn.ReadJSON(&msg); err != nil {
			return nil, "", fmt.Errorf("%s: %w", msgType, err)
		}
		if !msg.Success {
			return nil, msg.Error.Code, fmt.Errorf("%s: HA returned %s: %s", msgType, msg.Error.Code, msg.Error.Message)
		}
		return msg.Result, "", nil
	}

	listed, _, err := call("trace/list", "")
	if err != nil {
		return nil, err
	}
	if id == "" {
		var short []json.RawMessage
		if err := json.Unmarshal(listed, &short); err != nil {
			return nil, fmt.Errorf("trace/list: %w", err)
		}
		return short, nil
	}
	var runs []struct {
		RunID string `json:"run_id"`
	}
	if err := json.Unmarshal(listed, &runs); err != nil {
		return nil, fmt.Errorf("trace/list: %w", err)
	}

	traces := make([]json.RawMessage, 0, len(runs))
	for _, run := range runs {
		trace, code, err := call("trace/get", run.RunID)
		if code == "not_found" {
			continue // a newer run pushed it out since we listed them
		}
		if err != nil {
			return nil, err
		}
		traces = append(traces, trace)
	}
	return traces, nil
}

// FetchLogbook returns HA's logbook entries for the given entities between `since` and `until`.
// Unlike history, each entry names what caused the change, when HA knows it.
func (c *Client) FetchLogbook(entityIDs []string, since, until time.Time) (json.RawMessage, error) {
	q := url.Values{}
	q.Set("entity", strings.Join(entityIDs, ","))
	// Without end_time HA returns only the first day after `since`.
	q.Set("end_time", until.UTC().Format(time.RFC3339))
	req, err := c.newRequest("GET", "/api/logbook/"+since.UTC().Format(time.RFC3339)+"?"+q.Encode(), nil)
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

// FetchActionCalls returns every action HA was asked to do since then, with its data and what
// asked for it. HA offers this since 2026.11, and only to administrators.
func (c *Client) FetchActionCalls(since time.Time) (json.RawMessage, error) {
	request := command("logbook/get_action_calls")
	request["start_time"] = since.UTC().Format(time.RFC3339)
	answers, err := c.commands(request)
	if err != nil {
		return nil, err
	}
	if answers[0] == nil {
		return nil, fmt.Errorf("HA has no action history; it needs version 2026.11 or later and an administrator's token")
	}
	return answers[0], nil
}
