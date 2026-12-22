package ha

import (
	"encoding/json"
	"fmt"
	"net/http"
)

// Home is where Home Assistant thinks it is. Time and sun triggers depend on it.
type Home struct {
	Latitude  float64 `json:"latitude"`
	Longitude float64 `json:"longitude"`
	Elevation float64 `json:"elevation"`
	TimeZone  string  `json:"time_zone"`
}

// FetchHome returns the location and time zone from HA's /api/config.
func (c *Client) FetchHome() (*Home, error) {
	req, err := c.newRequest("GET", "/api/config", nil)
	if err != nil {
		return nil, err
	}
	resp, err := c.http.Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("HA returned %d on /api/config", resp.StatusCode)
	}
	var home Home
	if err := json.NewDecoder(resp.Body).Decode(&home); err != nil {
		return nil, err
	}
	return &home, nil
}
