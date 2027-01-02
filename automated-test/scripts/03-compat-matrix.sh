#!/usr/bin/env bash
# 编译兼容矩阵：用多个公开 v2ray-core 版本尝试编译完整工程，记录阻塞点。
# 不修改上游源码，只切换 go.mod 的 replace 目标。
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
MNT="$HERE/../test-partition/mnt"
SRC="$MNT/src"
OUT="$MNT/reports"
mkdir -p "$OUT"

export HOME="$MNT/home" GOPATH="$MNT/gopath" GOMODCACHE="$MNT/gomodcache" \
       GOCACHE="$MNT/gocache" GOTMPDIR="$MNT/tmp" TMPDIR="$MNT/tmp" \
       GOPROXY=https://goproxy.cn,direct GOFLAGS=-mod=mod GOTOOLCHAIN=local

BASE_MOD="$SRC/go.mod.base"
[ -f "$BASE_MOD" ] || cp "$SRC/go.mod" "$BASE_MOD"

for ver in "$@"; do
  tp="$MNT/third_party/v2ray-core-$ver"
  if [ ! -d "$tp" ]; then
    "$HERE/01-localize-v2ray-core.sh" "$ver" >/dev/null 2>&1 || { echo "$ver: 内核获取失败"; continue; }
  fi

  cp "$BASE_MOD" "$SRC/go.mod"
  python3 - "$SRC/go.mod" "$ver" <<'PY'
import sys, re
p, ver = sys.argv[1], sys.argv[2]
s = open(p).read()
s = re.sub(r'replace v2ray\.com/core => .*', f'replace v2ray.com/core => ../third_party/v2ray-core-{ver}', s)
if 'replace v2ray.com/core' not in s:
    s += f'\nreplace v2ray.com/core => ../third_party/v2ray-core-{ver}\n'
open(p, 'w').write(s)
PY

  log="$OUT/build-$ver.log"
  ( cd "$SRC" && go build ./... ) >"$log" 2>&1
  rc=$?
  missing=$(grep -cE 'undefined:|unknown field|cannot use|too many|not enough' "$log" || true)
  pkgs=$(grep -E '^#' "$log" | sed 's/^# //' | grep -v '^github.com/rico93' | sort -u | wc -l)
  printf '%-10s exit=%-3s 错误行=%-4s 涉及包=%-3s\n' "$ver" "$rc" "$missing" "$pkgs"
  grep -E 'undefined:|unknown field' "$log" | sed 's/^/    /' | head -4
done

cp "$BASE_MOD" "$SRC/go.mod"
