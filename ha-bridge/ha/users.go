package ha

import (
	"encoding/json"
	"fmt"
	"slices"
	"time"
)

// User is someone who can sign in to Home Assistant.
type User struct {
	ID       string `json:"id"`
	Name     string `json:"name"`
	Username string `json:"username"` // empty if they sign in some other way
	IsActive bool   `json:"is_active"`
	IsAdmin  bool   `json:"is_admin"`
}

// adminGroup is the id of HA's built-in Administrators group.
const adminGroup = "system-admin"

// FetchUsers returns the people in HA's user list, without the accounts HA made for
// itself. HA only serves the list over WebSocket, to admin users.
func (c *Client) FetchUsers() ([]User, error) {
	conn, err := dialHA(c.baseURL, c.token)
	if err != nil {
		return nil, err
	}
	defer conn.Close()
	conn.SetReadDeadline(time.Now().Add(handshakeTimeout))

	if err := conn.WriteJSON(map[string]interface{}{"id": 1, "type": "config/auth/list"}); err != nil {
		return nil, err
	}
	var msg wsMessage
	if err := conn.ReadJSON(&msg); err != nil {
		return nil, err
	}
	if !msg.Success {
		return nil, fmt.Errorf("HA refused to list its users; the token must belong to an administrator")
	}
	var raw []struct {
		ID              string   `json:"id"`
		Name            *string  `json:"name"`
		Username        *string  `json:"username"`
		IsOwner         bool     `json:"is_owner"`
		IsActive        bool     `json:"is_active"`
		SystemGenerated bool     `json:"system_generated"`
		GroupIDs        []string `json:"group_ids"`
	}
	if err := json.Unmarshal(msg.Result, &raw); err != nil {
		return nil, err
	}

	users := make([]User, 0, len(raw))
	for _, r := range raw {
		if r.SystemGenerated {
			continue
		}
		u := User{ID: r.ID, IsActive: r.IsActive, IsAdmin: r.IsOwner || slices.Contains(r.GroupIDs, adminGroup)}
		if r.Name != nil {
			u.Name = *r.Name
		}
		if r.Username != nil {
			u.Username = *r.Username
		}
		users = append(users, u)
	}
	return users, nil
}
