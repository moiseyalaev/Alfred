package ha

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"regexp"
	"strings"
)

const (
	maxLogLines = "1000"
	maxLogBytes = 4 << 20
)

// ErrNoSupervisor means this Home Assistant has no apps, because it isn't Home Assistant OS.
var ErrNoSupervisor = errors.New("this Home Assistant has no Supervisor, so it has no apps and only its own log")

// App is something installed next to Home Assistant, such as a Zigbee or MQTT server.
type App struct {
	Slug            string `json:"slug"`
	Name            string `json:"name"`
	State           string `json:"state"`
	Version         string `json:"version"`
	UpdateAvailable bool   `json:"update_available"`
}

var appSlug = regexp.MustCompile(`^[a-z0-9][a-z0-9_-]*$`)

// supervisorGet reads one path of the Supervisor. On Home Assistant OS the app has a role that
// could do far more, such as install apps, so this file is the only place that talks to the
// Supervisor, and it only knows the paths of logs and of the list of apps.
func (c *Client) supervisorGet(path, query string) (*http.Response, error) {
	base := c.supervisorURL
	if base == "" {
		base = c.baseURL + "/api/hassio" // Home Assistant passes log requests of administrators on
	}
	req, err := http.NewRequest("GET", base+path+query, nil)
	if err != nil {
		return nil, err
	}
	req.Header.Set("Authorization", "Bearer "+c.token)
	return c.http.Do(req)
}

// FetchLog returns the last lines of a log: "core", "supervisor", "host", or "app:" and a slug.
func (c *Client) FetchLog(name string) (string, error) {
	path := "/" + name + "/logs"
	if slug, isApp := strings.CutPrefix(name, "app:"); isApp {
		if !appSlug.MatchString(slug) {
			return "", fmt.Errorf("%q is not the slug of an app", slug)
		}
		path = "/addons/" + slug + "/logs"
	} else if name != "core" && name != "supervisor" && name != "host" {
		return "", fmt.Errorf("there is no log called %q", name)
	}

	resp, err := c.supervisorGet(path, "?no_colors&lines="+maxLogLines)
	if err != nil {
		return "", err
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(io.LimitReader(resp.Body, maxLogBytes))
	if err != nil {
		return "", err
	}
	if resp.StatusCode == http.StatusNotFound && c.supervisorURL == "" {
		return "", ErrNoSupervisor
	}
	if resp.StatusCode != http.StatusOK {
		return "", fmt.Errorf("the Supervisor returned %d for the %s log", resp.StatusCode, name)
	}
	return string(body), nil
}

// FetchApps lists the installed apps. Their settings stay out: those can hold passwords.
func (c *Client) FetchApps() ([]App, error) {
	var list struct {
		Apps []App `json:"addons"`
	}
	if c.supervisorURL == "" {
		answers, err := c.commands(map[string]any{"type": "supervisor/api", "endpoint": "/addons", "method": "get"})
		if err != nil {
			return nil, err
		}
		if answers[0] == nil {
			return nil, ErrNoSupervisor
		}
		if err := json.Unmarshal(answers[0], &list); err != nil {
			return nil, err
		}
		return list.Apps, nil
	}
	resp, err := c.supervisorGet("/addons", "")
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("the Supervisor returned %d for the list of apps", resp.StatusCode)
	}
	answer := struct {
		Data any `json:"data"`
	}{&list}
	if err := json.NewDecoder(resp.Body).Decode(&answer); err != nil {
		return nil, err
	}
	return list.Apps, nil
}
