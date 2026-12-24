package ha

import (
	"io"
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestNotify_reachesOnlyPhonesAndTheSidebar(t *testing.T) {
	var got []string
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body, _ := io.ReadAll(r.Body)
		got = append(got, r.URL.Path+" "+string(body))
		w.Write([]byte("[]"))
	}))
	defer srv.Close()
	c := NewClient(srv.URL, "token", NewCache())

	for _, phone := range []string{"mobile_app_pixel", ""} {
		if err := c.Notify(phone, "spending", "Title", "Text"); err != nil {
			t.Fatal(err)
		}
	}
	for _, phone := range []string{"smtp", "mobile_app_x/../../lock/unlock", "mobile_app_"} {
		if err := c.Notify(phone, "spending", "Title", "Text"); err == nil {
			t.Errorf("%q was accepted", phone)
		}
	}

	want := []string{
		`/api/services/notify/mobile_app_pixel {"message":"Text","title":"Title"}`,
		`/api/services/persistent_notification/create {"message":"Text","notification_id":"spending","title":"Title"}`,
	}
	if len(got) != 2 || got[0] != want[0] || got[1] != want[1] {
		t.Errorf("sent %q", got)
	}
}
