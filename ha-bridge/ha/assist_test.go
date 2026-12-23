package ha

import "testing"

func TestUnderstand_onlyAsks(t *testing.T) {
	c := fakeTraceServer(t, func(req map[string]interface{}) map[string]interface{} {
		if req["type"] != "conversation/agent/homeassistant/debug" {
			t.Errorf("unexpected command %v", req["type"])
		}
		sentence := req["sentences"].([]interface{})[0]
		return map[string]interface{}{"success": true, "result": map[string]interface{}{"results": []interface{}{sentence}}}
	})
	got, err := c.Understand("lamp on")
	if err != nil || string(got) != `"lamp on"` {
		t.Errorf("got %s, %v", got, err)
	}
}

func TestUnderstand_failsWithoutAssist(t *testing.T) {
	c := fakeTraceServer(t, func(map[string]interface{}) map[string]interface{} {
		return map[string]interface{}{"success": false}
	})
	if _, err := c.Understand("lamp on"); err == nil {
		t.Error("expected an error")
	}
}
