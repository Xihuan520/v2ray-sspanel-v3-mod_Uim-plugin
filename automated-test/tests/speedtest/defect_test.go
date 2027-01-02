//go:build knownbug

package speedtest

import (
	"encoding/xml"
	"testing"
)

// TestDefectConfigTimesAttributes 验证 speedtest 官方 <times dlN/ulN> 属性格式解析缺陷。
// 缺陷：UnmarshalXML 使用值接收者 ConfigTimes，内部扩容后重新赋值只改本地副本，
// 调用方的 cfg.Times 仍为 nil，导致下载/上传测速时长始终取默认值。
func TestDefectConfigTimesAttributes(t *testing.T) {
	sample := `<settings>
  <client ip="1.2.3.4" isp="CMCC" isprating="3.7" ispdlavg="51200" ispulavg="10240" rating="0" loggedin="0"/>
  <times dl1="10000000" ul1="1000000" dl2="9000000" ul2="900000"/>
</settings>`
	var cfg Config
	if err := xml.Unmarshal([]byte(sample), &cfg); err != nil {
		t.Fatalf("unmarshal failed: %v", err)
	}
	if len(cfg.Times) != 2 {
		t.Errorf("缺陷3：times want len 2 got %d（值接收者扩容不生效）", len(cfg.Times))
		return
	}
	if cfg.Times[1].Download != 9000000 || cfg.Times[1].Upload != 900000 {
		t.Errorf("times[1] want 9000000/900000 got %+v", cfg.Times[1])
	}
}
