package ha

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"time"

	"github.com/gorilla/websocket"
)

// Command ids on the state stream. HA requires them to increase; pings continue
// from firstPingID.
const (
	subscribeID = 1
	getStatesID = 2
	firstPingID = 3
)

type streamTiming struct {
	minBackoff time.Duration
	maxBackoff time.Duration
	pingEvery  time.Duration
	// readTimeout is how long the connection may be silent before it is considered
	// dead. It must exceed pingEvery, since a quiet HA still answers pings.
	readTimeout time.Duration
	// settle is how long to wait before reading the registries again after a change.
	settle time.Duration
}

var defaultStreamTiming = streamTiming{
	minBackoff:  time.Second,
	maxBackoff:  60 * time.Second,
	pingEvery:   20 * time.Second,
	readTimeout: 45 * time.Second,
	settle:      3 * time.Second,
}

// streamMessage is any message HA sends on the state stream.
type streamMessage struct {
	wsMessage
	Event json.RawMessage `json:"event"`
	Error struct {
		Code    string `json:"code"`
		Message string `json:"message"`
	} `json:"error"`
}

// runStream keeps a state_changed subscription open, reconnecting with backoff,
// until ctx is done.
func (c *Client) runStream(ctx context.Context) {
	backoff := c.stream.minBackoff
	for {
		synced, err := c.streamStates(ctx)
		if ctx.Err() != nil {
			return
		}
		if synced {
			backoff = c.stream.minBackoff
		}
		log.Printf("state stream: %v — retrying in %s", err, backoff)

		select {
		case <-ctx.Done():
			return
		case <-time.After(backoff):
		}
		backoff = min(backoff*2, c.stream.maxBackoff)
	}
}

// streamStates runs one connection: subscribe to state_changed, load all states,
// then apply events until the connection fails. Subscribing comes first so that no
// change can fall between the snapshot and the first event. synced reports whether
// the snapshot was loaded.
func (c *Client) streamStates(ctx context.Context) (synced bool, err error) {
	conn, err := dialHA(c.baseURL, c.token)
	if err != nil {
		return false, err
	}
	defer conn.Close()

	ctx, cancel := context.WithCancel(ctx)
	defer cancel()
	stop := context.AfterFunc(ctx, func() { conn.Close() }) // unblocks the read below
	defer stop()

	snap := c.cache.beginSnapshot()
	defer c.cache.cancelSnapshot(snap)
	defer c.cache.setLive(false)

	if err := conn.WriteJSON(map[string]any{
		"id": subscribeID, "type": "subscribe_events", "event_type": "state_changed",
	}); err != nil {
		return false, fmt.Errorf("subscribe: %w", err)
	}
	if err := conn.WriteJSON(map[string]any{"id": getStatesID, "type": "get_states"}); err != nil {
		return false, fmt.Errorf("get_states: %w", err)
	}
	// From here on only pingLoop writes to conn.
	go pingLoop(ctx, conn, c.stream.pingEvery, firstPingID)

	subscribed := false
	for {
		conn.SetReadDeadline(time.Now().Add(c.stream.readTimeout))
		var msg streamMessage
		if err := conn.ReadJSON(&msg); err != nil {
			return synced, fmt.Errorf("connection lost: %w", err)
		}

		switch {
		case msg.Type == "event" && msg.ID == subscribeID:
			change, err := parseStateChange(msg.Event)
			if err != nil {
				log.Printf("state stream: ignoring event: %v", err)
				continue
			}
			c.cache.applyChange(change)

		case msg.Type == "result" && !msg.Success:
			return synced, fmt.Errorf("command %d failed: %s: %s", msg.ID, msg.Error.Code, msg.Error.Message)

		case msg.Type == "result" && msg.ID == subscribeID:
			subscribed = true

		case msg.Type == "result" && msg.ID == getStatesID:
			if !subscribed {
				return false, errors.New("states arrived before the subscription was confirmed")
			}
			var states []stateRecord
			if err := json.Unmarshal(msg.Result, &states); err != nil {
				return false, fmt.Errorf("decode states: %w", err)
			}
			c.cache.commitSnapshot(snap, states)
			c.cache.setLive(true)
			synced = true
			log.Printf("state stream: live, %d entities loaded", len(states))
		}
	}
}

// pingLoop keeps traffic flowing so that a dead connection hits the read timeout.
func pingLoop(ctx context.Context, conn *websocket.Conn, every time.Duration, firstID int) {
	ticker := time.NewTicker(every)
	defer ticker.Stop()
	for id := firstID; ; id++ {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			conn.SetWriteDeadline(time.Now().Add(every))
			if err := conn.WriteJSON(map[string]any{"id": id, "type": "ping"}); err != nil {
				conn.Close()
				return
			}
		}
	}
}

func parseStateChange(raw json.RawMessage) (stateChange, error) {
	var event struct {
		TimeFired time.Time `json:"time_fired"`
		Data      struct {
			EntityID string `json:"entity_id"`
			// Raw, to tell null (entity removed) from a missing field.
			NewState json.RawMessage `json:"new_state"`
		} `json:"data"`
	}
	if err := json.Unmarshal(raw, &event); err != nil {
		return stateChange{}, err
	}
	if event.Data.EntityID == "" || event.Data.NewState == nil {
		return stateChange{}, errors.New("missing entity_id or new_state")
	}
	change := stateChange{entityID: event.Data.EntityID, firedAt: event.TimeFired}
	if err := json.Unmarshal(event.Data.NewState, &change.state); err != nil {
		return stateChange{}, fmt.Errorf("%s: %w", event.Data.EntityID, err)
	}
	return change, nil
}
