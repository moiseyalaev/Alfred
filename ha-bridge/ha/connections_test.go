package ha

import "testing"

func TestFetchConnections_leavesOutWhatHADoesNotHave(t *testing.T) {
	c := fakeTraceServer(t, func(req map[string]interface{}) map[string]interface{} {
		if req["type"] == "repairs/list_issues" {
			return map[string]interface{}{"success": false}
		}
		return map[string]interface{}{"success": true, "result": []string{req["type"].(string)}}
	})
	got, err := c.FetchConnections()
	if err != nil {
		t.Fatal(err)
	}
	if string(got.Entries) != `["config_entries/get"]` || string(got.Entities) != `["config/entity_registry/list"]` {
		t.Errorf("got %s and %s", got.Entries, got.Entities)
	}
	if got.Issues != nil {
		t.Errorf("expected no issues, got %s", got.Issues)
	}
}

func TestFetchConnectionsAndErrors_failWithoutAnAdminToken(t *testing.T) {
	c := fakeTraceServer(t, func(map[string]interface{}) map[string]interface{} {
		return map[string]interface{}{"success": false}
	})
	if _, err := c.FetchConnections(); err == nil {
		t.Error("expected an error for the integrations")
	}
	if _, err := c.FetchErrors(); err == nil {
		t.Error("expected an error for the log")
	}
}
