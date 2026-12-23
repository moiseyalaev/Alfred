package ha

import (
	"reflect"
	"testing"
)

func TestFetchServices_listsNamesByDomain(t *testing.T) {
	c := fakeTraceServer(t, func(req map[string]interface{}) map[string]interface{} {
		if req["type"] != "get_services" {
			t.Errorf("unexpected request %v", req)
		}
		return map[string]interface{}{"success": true, "result": map[string]interface{}{
			"notify": map[string]interface{}{"phone": map[string]string{}, "all": map[string]string{}}}}
	})
	services, err := c.FetchServices()
	if err != nil || !reflect.DeepEqual(services, map[string][]string{"notify": {"all", "phone"}}) {
		t.Errorf("got %v, %v", services, err)
	}
}

func TestCheckConfig_sendsOnlyTheParts(t *testing.T) {
	c := fakeTraceServer(t, func(req map[string]interface{}) map[string]interface{} {
		if _, ok := req["alias"]; ok || req["type"] != "validate_config" || req["triggers"] == nil {
			t.Errorf("unexpected request %v", req)
		}
		return map[string]interface{}{"success": true, "result": map[string]interface{}{"triggers": map[string]bool{"valid": true}}}
	})
	answer, err := c.CheckConfig(map[string]any{"alias": "A", "triggers": []any{}})
	if err != nil || string(answer) != `{"triggers":{"valid":true}}` {
		t.Errorf("got %s, %v", answer, err)
	}
}

func TestCheckConfig_failsWhenHARefuses(t *testing.T) {
	c := fakeTraceServer(t, func(map[string]interface{}) map[string]interface{} {
		return map[string]interface{}{"success": false, "error": map[string]string{"code": "unknown_command"}}
	})
	if _, err := c.CheckConfig(map[string]any{}); err == nil {
		t.Error("expected an error")
	}
	if _, err := c.FetchServices(); err == nil {
		t.Error("expected an error for the services")
	}
}
