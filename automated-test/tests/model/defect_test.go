//go:build knownbug

package model

import (
	"encoding/json"
	"testing"
)

// TestDefectNodeInfoJSONTags 记录并验证上游 NodeInfo 反序列化缺陷。
// 缺陷：NodeID 缺少 json:"node_id" 标签；Server_raw(json:"server") 与未加标签的
// Server 字段重名，encoding/json 对同层同名匹配字段会整体忽略，二者均无法赋值。
func TestDefectNodeInfoJSONTags(t *testing.T) {
	raw := `{"node_id":9,"server":"{\"address\":\"1.2.3.4\",\"port\":443}","sort":1}`
	var n NodeInfo
	if err := json.Unmarshal([]byte(raw), &n); err != nil {
		t.Fatalf("unmarshal failed: %v", err)
	}
	if n.NodeID != 9 {
		t.Errorf("缺陷1：NodeID want 9 got %d（字段缺少 json:\"node_id\" 标签）", n.NodeID)
	}
	if n.Server_raw == "" {
		t.Errorf("缺陷2：Server_raw 为空（server 与 Server 字段同名冲突，解析时被整体丢弃）")
	}
	if n.Sort != 1 {
		t.Errorf("Sort want 1 got %d", n.Sort)
	}
}
