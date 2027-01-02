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
