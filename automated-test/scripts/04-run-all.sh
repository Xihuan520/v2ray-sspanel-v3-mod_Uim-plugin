#!/usr/bin/env bash
# 一键复跑：建立测试分区 → 本地化内核 → 组装可编译子集 → 跑单测/覆盖率/兼容矩阵/静态检查
# 用法：
#   ./04-run-all.sh                 # 离线用例（跳过 speedtest.net 外网测速）
#   NETWORK=1 ./04-run-all.sh       # 含外网测速用例（约 60-120 秒）
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
MNT="$HERE/../test-partition/mnt"
LOG="$MNT/logs"; REP="$MNT/reports"
mkdir -p "$LOG" "$REP"

echo "== 1/6 建立隔离测试分区 =="
bash "$HERE/00-setup-partition.sh"

echo "== 2/6 本地化 v2ray-core（v4.31.0，仅作为编译依赖）=="
bash "$HERE/01-localize-v2ray-core.sh" v4.31.0

echo "== 3/6 组装可独立编译子集 + 审计用例 =="
bash "$HERE/02-build-pure-audit.sh"

export HOME="$MNT/home" GOPATH="$MNT/gopath" GOMODCACHE="$MNT/gomodcache" \
       GOCACHE="$MNT/gocache" GOTMPDIR="$MNT/tmp" TMPDIR="$MNT/tmp" \
       GOPROXY=https://goproxy.cn,direct GOFLAGS=-mod=mod GOTOOLCHAIN=local

cd "$MNT/audit/pure"
echo "== 4/6 单元测试 =="
if [ "${NETWORK:-0}" = "1" ]; then
  go test ./... -count=1 -v > "$LOG/unit-main.log" 2>&1
else
  go test ./... -count=1 -v -run '^Test(UserModel|UserTraffic|DisNode|UserOnLineIP|Coordinates|Servers|RelativeURL|NewOptsDefaults|MeasureLatency|_measureLatency|InStr|MD5|GetRandomString|GetSystem)' \
    > "$LOG/unit-offline.log" 2>&1
fi
rc_main=$?
tail -3 "$LOG/unit-main.log" 2>/dev/null || tail -3 "$LOG/unit-offline.log"

echo "== 5/6 覆盖率 =="
go test ./model ./utility ./speedtest -count=1 -short \
  -run '^(Test(UserModel|UserTraffic|DisNode|UserOnLineIP|Coordinates|Servers|RelativeURL|NewOptsDefaults|MeasureLatency|_measureLatency|InStr|MD5|GetRandomString|GetSystem))' \
  -coverprofile="$REP/cover.out" >/dev/null 2>&1
go tool cover -func="$REP/cover.out" | tail -3

echo "== 6/6 编译兼容矩阵 + 静态检查 =="
bash "$HERE/03-compat-matrix.sh" v4.28.2 v4.31.0 v4.45.2 2>&1 | tee "$REP/compat-matrix.txt"
{
  echo "gofmt 不合规文件："
  gofmt -l "$MNT/src" | sed "s|$MNT/||"
  echo "shell 语法检查："
  for f in "$MNT/src/install.sh" "$MNT/src/install-release.sh"; do
    printf '%s: ' "$(basename "$f")"; bash -n "$f" && echo OK || echo FAIL
  done
} | tee "$REP/static-checks.txt"

echo
echo "完成。日志：$LOG ；报告：$REP"
exit $rc_main
