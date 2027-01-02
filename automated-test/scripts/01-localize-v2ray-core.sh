#!/usr/bin/env bash
# 把 v2fly/v2ray-core 指定 tag 下载到测试分区并本地化为模块 v2ray.com/core。
# 数据源优先 GitHub codeload（任意 tag 可用），失败再退回 Go 代理 zip。
# 目的：2020 年代工程按旧域名路径 import，且需要 app/router/command 等新包，
# 只能本地统一模块路径，不能跨路径 replace（Go 会拒绝）。
set -euo pipefail

VER="${1:?usage: $0 v4.28.2}"
HERE="$(cd "$(dirname "$0")" && pwd)"
MNT_DIR="$HERE/../test-partition/mnt"
TP="$MNT_DIR/third_party/v2ray-core-$VER"
TMP="$MNT_DIR/third_party/.tmp-$VER"

mkdir -p "$MNT_DIR/third_party"

if [ -d "$TP" ]; then
  echo "already localized: $TP"
  exit 0
fi

rm -rf "$TMP"; mkdir -p "$TMP"
if ! curl -fL --retry 3 -m 300 \
    "https://codeload.github.com/v2fly/v2ray-core/tar.gz/refs/tags/$VER" -o "$TMP/src.tgz"; then
  curl -fL --retry 3 -m 300 \
    "https://goproxy.cn/github.com/v2fly/v2ray-core/v4/@v/$VER.zip" -o "$TMP/src.zip"
fi

if [ -f "$TMP/src.tgz" ]; then
  tar -xzf "$TMP/src.tgz" -C "$TMP"
else
  unzip -q "$TMP/src.zip" -d "$TMP/x"
fi
inner="$(find "$TMP" -maxdepth 2 -type f -name go.mod -printf '%h\n' | head -1)"
[ -n "$inner" ] || { echo "no go.mod found" >&2; exit 1; }
mv "$inner" "$TP"
rm -rf "$TMP"

sed -i 's|^module .*|module v2ray.com/core|' "$TP/go.mod"
# 统一内部 import；同时处理 go.mod 内自引用（若有）
sed -i 's|github.com/v2fly/v2ray-core/v4|v2ray.com/core|g' "$TP/go.mod" || true
while IFS= read -r -d '' f; do
  sed -i 's|github.com/v2fly/v2ray-core/v4|v2ray.com/core|g' "$f"
done < <(grep -rlZ 'github.com/v2fly/v2ray-core/v4' "$TP" --include='*.go')

echo "localized: $TP"
head -1 "$TP/go.mod"
echo "残留旧路径: $(grep -rl 'github.com/v2fly/v2ray-core/v4' "$TP" --include='*.go' | wc -l)"
