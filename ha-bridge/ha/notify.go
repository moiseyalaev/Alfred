package ha

import (
	"fmt"
	"log"
	"regexp"
)

// The actions that the Home Assistant app on a phone adds: notify.mobile_app_<name of the phone>.
var phonePattern = regexp.MustCompile(`^mobile_app_[a-z0-9_]+$`)

// Notify sends a message to a phone, or without one to the notifications in HA's sidebar,
// where it replaces an earlier message with the same id.
func (c *Client) Notify(phone, id, title, message string) error {
	if phone == "" {
		log.Printf("notify: in Home Assistant")
		return c.postSlow("/api/services/persistent_notification/create",
			map[string]any{"notification_id": id, "title": title, "message": message})
	}
	if !phonePattern.MatchString(phone) {
		return fmt.Errorf("%q is not a phone", phone)
	}
	log.Printf("notify: %s", phone)
	return c.postSlow("/api/services/notify/"+phone, map[string]any{"title": title, "message": message})
}
