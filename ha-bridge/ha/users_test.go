package ha

import (
	"slices"
	"testing"
)

func TestFetchUsers_listsPeopleAndWhoIsAdmin(t *testing.T) {
	c := fakeTraceServer(t, func(req map[string]interface{}) map[string]interface{} {
		if req["type"] != "config/auth/list" {
			t.Errorf("unexpected request %v", req)
		}
		return map[string]interface{}{"success": true, "result": []map[string]interface{}{
			{"id": "1", "name": "Ann", "username": "ann", "is_owner": true, "is_active": true, "group_ids": []string{}},
			{"id": "2", "name": "Ben", "username": nil, "is_active": true, "group_ids": []string{"system-admin"}},
			{"id": "3", "name": "Cat", "username": "cat", "is_active": false, "group_ids": []string{"system-users"}},
			{"id": "4", "name": "Supervisor", "is_active": true, "system_generated": true, "group_ids": []string{"system-admin"}},
		}}
	})
	got, err := c.FetchUsers()
	if err != nil {
		t.Fatal(err)
	}
	want := []User{{"1", "Ann", "ann", true, true}, {"2", "Ben", "", true, true}, {"3", "Cat", "cat", false, false}}
	if !slices.Equal(got, want) {
		t.Errorf("got %+v, want %+v", got, want)
	}
}

func TestFetchUsers_failsWithoutAnAdminToken(t *testing.T) {
	c := fakeTraceServer(t, func(map[string]interface{}) map[string]interface{} {
		return map[string]interface{}{"success": false}
	})
	if _, err := c.FetchUsers(); err == nil {
		t.Error("expected an error")
	}
}
