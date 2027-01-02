package model

import (
	"encoding/json"
	"testing"
)

// TestUserModelJSONRoundTrip 校验面板下发的用户 JSON 能正确映射到结构体。
func TestUserModelJSONRoundTrip(t *testing.T) {
	raw := `{"id":42,"uuid":"b831381d-6324-4d53-ad4f-8cda48b30811","email":"42@example.com","passwd":"pass1234","method":"aes-128-gcm","port":10086}`
	var u UserModel
	if err := json.Unmarshal([]byte(raw), &u); err != nil {
		t.Fatalf("unmarshal failed: %v", err)
	}
	if u.UserID != 42 || u.Uuid == "" || u.Email != "42@example.com" || u.Method != "aes-128-gcm" || u.Port != 10086 {
		t.Fatalf("unexpected user model: %+v", u)
	}
	out, err := json.Marshal(u)
	if err != nil {
		t.Fatalf("marshal failed: %v", err)
	}
	var back map[string]interface{}
	if err := json.Unmarshal(out, &back); err != nil {
		t.Fatalf("re-unmarshal failed: %v", err)
	}
	for _, k := range []string{"id", "uuid", "email", "passwd", "method", "port"} {
		if _, ok := back[k]; !ok {
			t.Fatalf("json key %q missing in %s", k, out)
		}
	}
}

func TestUserTrafficLogTags(t *testing.T) {
	raw := `{"user_id":7,"u":1024,"d":2048}`
	var l UserTrafficLog
	if err := json.Unmarshal([]byte(raw), &l); err != nil {
		t.Fatalf("unmarshal failed: %v", err)
	}
	if l.UserID != 7 || l.Uplink != 1024 || l.Downlink != 2048 {
		t.Fatalf("unexpected traffic log: %+v", l)
	}
}

func TestDisNodeInfoTags(t *testing.T) {
	raw := `{"dist_node_server":"{\"address\":\"5.6.7.8\"}","dist_node_sort":2,"port":8443,"user_id":11}`
	var d DisNodeInfo
	if err := json.Unmarshal([]byte(raw), &d); err != nil {
		t.Fatalf("unmarshal failed: %v", err)
	}
	if d.Sort != 2 || d.Port != 8443 || d.UserId != 11 || d.Server_raw == "" {
		t.Fatalf("unexpected dis node info: %+v", d)
	}
}

func TestUserOnLineIPTags(t *testing.T) {
	var o UserOnLineIP
	if err := json.Unmarshal([]byte(`{"user_id":3,"ip":"8.8.8.8"}`), &o); err != nil {
		t.Fatalf("unmarshal failed: %v", err)
	}
	if o.UserId != 3 || o.Ip != "8.8.8.8" {
		t.Fatalf("unexpected online ip: %+v", o)
	}
}
