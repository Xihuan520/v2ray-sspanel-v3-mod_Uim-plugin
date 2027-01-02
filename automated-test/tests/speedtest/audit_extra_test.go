package speedtest

import (
	"encoding/xml"
	"math"
	"sort"
	"testing"
	"time"
)

// TestCoordinatesDistanceKnownCityPair 用真实城市坐标校验球面距离公式（大圆距离）。
func TestCoordinatesDistanceKnownCityPair(t *testing.T) {
	guangzhou := Coordinates{Latitude: 23.1291, Longitude: 113.2644}
	beijing := Coordinates{Latitude: 39.9042, Longitude: 116.4074}
	// 参考大圆距离约 1888 km，允许 2% 误差
	const wantKM = 1888.0
	got := guangzhou.DistanceTo(beijing)
	if math.Abs(got-wantKM)/wantKM > 0.02 {
		t.Fatalf("distance mismatch: want ~%.0f km, got %.1f km", wantKM, got)
	}
	t.Logf("广州→北京 大圆距离 %.1f km", got)
}

func TestCoordinatesDistanceToSelfIsZero(t *testing.T) {
	p := Coordinates{Latitude: 23.1291, Longitude: 113.2644}
	if d := p.DistanceTo(p); d != 0 {
		t.Fatalf("self distance should be 0, got %v", d)
	}
}

func TestCoordinatesDistanceIsSymmetric(t *testing.T) {
	a := Coordinates{Latitude: 31.2304, Longitude: 121.4737}
	b := Coordinates{Latitude: 22.5431, Longitude: 114.0579}
	if math.Abs(a.DistanceTo(b)-b.DistanceTo(a)) > 1e-6 {
		t.Fatalf("distance not symmetric: %v vs %v", a.DistanceTo(b), b.DistanceTo(a))
	}
}

// TestServersXMLParsing 校验 speedtest 服务端列表 XML 反序列化。
func TestServersXMLParsing(t *testing.T) {
	sample := `<settings>
  <servers>
    <server url="http://s1.example/upload.php" lat="23.1291" lon="113.2644" name="Guangzhou" country="China" cc="CN" sponsor="S1" id="101" url2="http://s1.example/upload2.php" host="s1.example"/>
    <server url="http://s2.example/upload.php" lat="39.9042" lon="116.4074" name="Beijing" country="China" cc="CN" sponsor="S2" id="202"/>
  </servers>
</settings>`

	var servers Servers
	if err := xml.Unmarshal([]byte(sample), &servers); err != nil {
		t.Fatalf("unmarshal failed: %v", err)
	}
	if len(servers.List) != 2 {
		t.Fatalf("want 2 servers, got %d", len(servers.List))
	}
	first := servers.First()
	if first.ID != 101 || first.Name != "Guangzhou" || first.CC != "CN" || first.Sponsor != "S1" {
		t.Fatalf("unexpected first server: %+v", first)
	}
	if first.Latitude != 23.1291 || first.Longitude != 113.2644 {
		t.Fatalf("coordinates not parsed: %+v", first)
	}
	if got := servers.Find(202); got == nil || got.Name != "Beijing" {
		t.Fatalf("Find(202) failed: %+v", got)
	}
	if servers.Find(999) != nil {
		t.Fatal("Find(999) should return nil")
	}
}

func TestServersSortByDistance(t *testing.T) {
	s := &Servers{List: []*Server{
		{ID: 3, Coordinates: Coordinates{Latitude: 39.9, Longitude: 116.4}},
		{ID: 1, Coordinates: Coordinates{Latitude: 23.1, Longitude: 113.3}},
		{ID: 2, Coordinates: Coordinates{Latitude: 31.2, Longitude: 121.5}},
	}}
	origin := Coordinates{Latitude: 23.1, Longitude: 113.3}
	for _, srv := range s.List {
		srv.Distance = origin.DistanceTo(srv.Coordinates)
	}
	sort.Sort(s)
	if s.List[0].ID != 1 {
		t.Fatalf("nearest should be ID 1, got %d (%.1f km)", s.List[0].ID, s.List[0].Distance)
	}
	for i := 1; i < len(s.List); i++ {
		if s.List[i-1].Distance > s.List[i].Distance {
			t.Fatalf("not sorted at index %d: %.2f > %.2f", i, s.List[i-1].Distance, s.List[i].Distance)
		}
	}
	if got := s.truncate(2); len(got.List) != 2 {
		t.Fatalf("truncate(2) want 2, got %d", len(got.List))
	}
	if got := s.truncate(10); len(got.List) != 3 {
		t.Fatalf("truncate(10) must keep 3, got %d", len(got.List))
	}
}

// TestRelativeURL 校验相对路径与服务器 URL 的拼接（上传地址推导）。
func TestRelativeURL(t *testing.T) {
	s := &Server{URL: "http://s1.example/upload.php"}
	if got := s.RelativeURL("/upload2.php"); got != "http://s1.example/upload2.php" {
		t.Fatalf("unexpected resolved URL: %s", got)
	}
}

// TestNewOptsDefaults 校验默认配置项（10 秒超时、静默）。
func TestNewOptsDefaults(t *testing.T) {
	o := NewOpts()
	if o.Timeout != 10*time.Second {
		t.Fatalf("default timeout want 10s got %v", o.Timeout)
	}
	if !o.Quiet {
		t.Fatal("default Quiet should be true")
	}
	if o.Server != 0 || o.Interface != "" {
		t.Fatalf("unexpected defaults: %+v", o)
	}
}

// TestMeasureLatencyAllErrors 校验多次测量时错误时延的汇总逻辑（原有实现仅在最快值上取优）。
func TestMeasureLatencyAllErrors(t *testing.T) {
	s := &Server{client: &latencyErrorClient{}}
	got := s.MeasureLatency(3, DefaultErrorLatency)
	if got != DefaultErrorLatency {
		t.Fatalf("all-error latency should fall back to %v, got %v", DefaultErrorLatency, got)
	}
}
