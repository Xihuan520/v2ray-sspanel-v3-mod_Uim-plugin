#!/usr/bin/env bash
# 建立隔离测试分区（bind 挂载目录）+ 还原源码 + 生成 go.mod 依赖映射
# 幂等：已挂载则复用；不删除任何已有目录内容。
set -euo pipefail

SRC_REPO="/home/user/Doubao/chats/38463099111583746/v2ray-sspanel-mirror/git/v2ray-sspanel-v3-mod_Uim-plugin.git"
ROOT="/home/user/test-envs/v2ray-sspanel/20270102"
MNT="/mnt/v2ray-test-partition"
MODPATH="github.com/rico93/v2ray-sspanel-v3-mod_Uim-plugin"

mkdir -p "$ROOT" "$MNT"

if ! mountpoint -q "$MNT"; then
  sudo -n mount --bind "$ROOT" "$MNT"
fi

# 隔离的 Go/HOME/TMP，避免污染系统默认缓存
mkdir -p "$MNT"/{src,home,gopath,gocache,gomodcache,tmp,logs,reports,bin}

if [ ! -f "$MNT/src/panel.go" ]; then
  rm -rf "$MNT/src.tmp"
  mkdir -p "$MNT/src.tmp"
  git --git-dir="$SRC_REPO" archive refs/heads/master | tar -x -C "$MNT/src.tmp"
  mv "$MNT/src.tmp" "$MNT/src"
fi

cd "$MNT/src"
if [ ! -f go.mod ]; then
  # 上游是 2020 年的 GOPATH 工程：代码内部 import 使用 rico93 路径，故模块名必须与之一致
  go mod init "$MODPATH" >/dev/null
  cat >> go.mod <<'EOF'

require (
	github.com/imroc/req v1.3.5
	github.com/robfig/cron v1.2.0
	github.com/shirou/gopsutil v2.20.5+incompatible
	google.golang.org/grpc v1.29.1
	v2ray.com/core v4.31.0+incompatible
)

replace v2ray.com/core => github.com/v2fly/v2ray-core/v4 v4.31.0
EOF
fi

echo "partitions:"
df -h "$MNT" | sed -n '1,2p'
mountpoint "$MNT"
echo "src files: $(find "$MNT/src" -name '*.go' | wc -l) go files"
