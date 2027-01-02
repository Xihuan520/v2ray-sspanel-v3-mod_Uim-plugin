# automated-test

`v2ray-sspanel-v3-mod_Uim-plugin` 的云主机自动化测试工程。只做**编译、静态检查、单元测试**，不部署、不运行任何代理服务。

## 目录

| 路径 | 内容 |
|---|---|
| `scripts/00-setup-partition.sh` | 建立 bind 挂载的隔离测试分区，还原源码 |
| `scripts/01-localize-v2ray-core.sh` | 下载指定 tag 的 v2ray-core 并统一为 `v2ray.com/core` 模块路径 |
| `scripts/02-build-pure-audit.sh` | 组装可独立编译子集（`model`/`utility`/`speedtest`），替换 v2ray 错误类型桩 |
| `scripts/03-compat-matrix.sh` | 对多个内核版本跑编译兼容矩阵 |
| `scripts/04-run-all.sh` | 一键复跑全部步骤 |
| `tests/` | 新增用例与缺陷用例；`defect_test.go` 带 `knownbug` 构建标签 |
| `logs/`、`reports/` | 本次实测原始输出 |
| `fixes/` | 两个缺陷的统一格式补丁 |
| `TEST_REPORT.md` | 完整结论与证据 |

## 快速开始

```bash
cd scripts
NETWORK=1 ./04-run-all.sh                        # 全量，含外网测速
./04-run-all.sh                                  # 仅离线用例
go test -tags knownbug ./model ./speedtest -run Defect -v   # 单独看缺陷证据（在 audit/pure 下）
```

## 前提

- Go 1.23+、`curl`、`unzip`、`tar`，能访问 `goproxy.cn` 与 `github.com`
- 需要 `mount --bind` 权限（脚本内用 `sudo -n`）；无 loop 设备也可运行

## 边界

- 不执行 `install.sh`/`install-release.sh`，不生成节点配置，不起任何代理进程。
- 完整工程因依赖作者私改内核（`RuleServer` + `XCHACHA20_POLY1305` + `Account.Ota`）无法链接，详见 `TEST_REPORT.md` 第 5 节。
