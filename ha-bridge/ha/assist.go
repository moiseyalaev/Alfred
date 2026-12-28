package ha

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"time"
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

// alfredIntegration is the part of this repository that is installed in HA
// itself, in custom_components.
const alfredIntegration = "alfred"

// errAlfredInstalled ends a connection that waited for the integration.
var errAlfredInstalled = errors.New("the Alfred integration has just been set up")

// ListenToAssist receives what people say to Alfred through HA's voice assistant,
// until ctx is done or the connection fails. Without the integration in HA it
// waits for it to be set up.
func (c *Client) ListenToAssist(ctx context.Context, onQuestion func(json.RawMessage) error) error {
	conn, err := dialHA(c.baseURL, c.token)
	if err != nil {
		return err
	}
	defer conn.Close()

	ctx, cancel := context.WithCancel(ctx)
	defer cancel()
	stop := context.AfterFunc(ctx, func() { conn.Close() }) // unblocks the read below
	defer stop()

	const loadedID, listenID = 1, 2
	if err := conn.WriteJSON(map[string]any{
		"id": loadedID, "type": "subscribe_events", "event_type": "component_loaded",
	}); err != nil {
		return err
	}
	if err := conn.WriteJSON(map[string]any{
		"id": listenID, "type": "alfred/listen", "on_home_assistant": c.supervisorURL != "",
	}); err != nil {
		return err
	}
	// From here on only pingLoop writes to conn.
	go pingLoop(ctx, conn, c.stream.pingEvery, firstPingID)

	for {
		conn.SetReadDeadline(time.Now().Add(c.stream.readTimeout))
		var msg streamMessage
		if err := conn.ReadJSON(&msg); err != nil {
			return fmt.Errorf("connection lost: %w", err)
		}
		switch {
		case msg.Type == "result" && !msg.Success && msg.Error.Code == "unknown_command":
			log.Printf("assist: the Alfred integration isn't set up in Home Assistant, so voice assistants can't use Alfred")
		case msg.Type == "result" && !msg.Success:
			return fmt.Errorf("command %d failed: %s: %s", msg.ID, msg.Error.Code, msg.Error.Message)
		case msg.Type == "result" && msg.ID == listenID:
			log.Printf("assist: listening")
		case msg.Type == "event" && msg.ID == listenID:
			if err := onQuestion(msg.Event); err != nil {
				return err
			}
		case msg.Type == "event" && msg.ID == loadedID:
			var event struct {
				Data struct {
					Component string `json:"component"`
				} `json:"data"`
			}
			if json.Unmarshal(msg.Event, &event) == nil && event.Data.Component == alfredIntegration {
				return errAlfredInstalled
			}
		}
	}
}

// AnswerAssist sends the reply to a question from ListenToAssist.
func (c *Client) AnswerAssist(questionID, text string, expectsReply bool) error {
	answers, err := c.commands(map[string]any{
		"type": "alfred/answer", "question_id": questionID, "text": text, "expects_reply": expectsReply,
	})
	if err != nil {
		return err
	}
	if answers[0] == nil {
		return errors.New("Home Assistant no longer waits for this answer")
	}
	return nil
}
