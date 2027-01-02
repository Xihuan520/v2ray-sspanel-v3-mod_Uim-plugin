#!/usr/bin/env bash
# 组装“可独立编译子集”审计模块：model / utility / speedtest
# 说明：上游 speedtest_thread.go 依赖 v2ray.com/core/common/errors，这里用等价日志桩替换，
#       以便在无私有内核的前提下运行真实单元测试。桩件不参与任何线上运行。
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
MNT="$HERE/../test-partition/mnt"
SRC="${SRC_DIR:-$MNT/src}"
AUD="${AUD_DIR:-$MNT/audit/pure}"

mkdir -p "$AUD"
for pkg in model utility speedtest; do
  rm -rf "$AUD/$pkg"
  mkdir -p "$AUD/$pkg"
  # 复制非 v2ray 依赖文件；speedtest_thread.go 单独用桩替换
  for f in "$SRC/$pkg"/*.go; do
    base="$(basename "$f")"
    [ "$base" = "speedtest_thread.go" ] && continue
    cp "$f" "$AUD/$pkg/$base"
  done
done

cat > "$AUD/speedtest/zz_core_errors_shim.go" <<'EOF'
package speedtest

// 审计桩：替代 v2ray.com/core/common/errors 的最小日志实现，仅用于离线单测。
import (
	"fmt"
	"log"
	"os"
	"time"
)

type shimError struct {
	msg   string
	level string
}

func newError(values ...interface{}) *shimError {
	values = append([]interface{}{"SSPanelPlugin: "}, values...)
	return &shimError{msg: fmt.Sprint(values...), level: "info"}
}

func newErrorf(format string, a ...interface{}) *shimError {
	return newError(fmt.Sprintf(format, a...))
}

func (e *shimError) AtInfo() *shimError    { e.level = "info"; return e }
func (e *shimError) AtWarning() *shimError { e.level = "warning"; return e }
func (e *shimError) AtError() *shimError   { e.level = "error"; return e }

func (e *shimError) WriteToLog() {
	log.Printf("[%s] %s", e.level, e.msg)
}

func fatal(values ...interface{}) {
	newError(values...).AtError().WriteToLog()
	time.Sleep(10 * time.Millisecond)
	os.Exit(-2)
}
EOF

cat > "$AUD/go.mod" <<'EOF'
module audit.local/pure

go 1.23.0

require github.com/shirou/gopsutil v2.20.5+incompatible
EOF

cd "$AUD"
echo "files:"; find . -name '*.go' | sort
