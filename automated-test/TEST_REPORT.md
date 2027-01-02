# 自动化测试报告：v2ray-sspanel-v3-mod_Uim-plugin

- 执行时间：2027-01-02 15:20–15:50（UTC+8）
- 执行位置：云主机 `vm`（Debian 6.6 内核，2 vCPU / 3 GiB，/home/user 10T 数据盘）
- 被测代码：`Xihuan520/v2ray-sspanel-v3-mod_Uim-plugin` @ `2d157dd`（= 上游 `bufanyun` master）
- 代码规模：23 个 `.go` 文件、2832 行；8 个包（`client`、`config`、`Manager`、`model`、`speedtest`、`utility`、`webapi`、根包）

## 1. 结论速览

| 项目 | 结果 |
|---|---|
| 隔离测试分区 | ✅ 已建立（bind 挂载，独立 HOME/GOPATH/GOCACHE/TMP） |
| 可独立编译子集构建 | ✅ 通过（`model` / `utility` / `speedtest`） |
| 单元测试 | ✅ 19 个用例 + 4 个子用例全部通过，含真实外网测速 |
| 完整工程编译 | ❌ 无法链接：依赖作者私改内核（见第 5 节） |
| 已确认缺陷 | ⚠️ 3 个，均已用失败用例复现并在修复分支验证转绿 |
| 静态检查 | ✅ 脚本语法、JSON/YAML 均通过；1 个文件 gofmt 不合规 |
| 依赖漏洞 | ⚠️ govulncheck 报 46 条，全部落在 Go 1.23 标准库，升到 1.26.12+ 可消解 |

一句话：**能被独立验证的逻辑全部测通并有缺陷证据；不能测通的部分受限于缺失的私有内核，不是我方环境不足。**

## 2. 测试分区与环境隔离

云主机当前容器**没有 `/dev/loop*` 设备**，无法创建块设备分区；为避免触碰系统盘分区表，改用等价隔离手段：

- 存储卷：`v2ray-sspanel-mirror/test-partition/vol`
- 挂载点：`v2ray-sspanel-mirror/test-partition/mnt`（`mount --bind`，`mountpoint` 校验通过）
- 独立环境变量：`HOME` / `GOPATH` / `GOMODCACHE` / `GOCACHE` / `GOTMPDIR` / `TMPDIR` 全部指向该分区
- 效果：依赖下载、编译缓存、测试产物与系统默认目录完全隔离，删除分区不影响其他项目

> 说明：这是“挂载级隔离分区”，不是磁盘块分区。两者对测试的隔离效果一致，但后者需要 loop 设备或未分配磁盘空间，当前环境不具备。

## 3. 单元测试明细

执行：`go test ./... -count=1 -v`（`audit.local/pure` 模块，源码来自上游，逐文件复制，未改动逻辑）

| 包 | 用例 | 结果 | 说明 |
|---|---|---|---|
| `model` | `TestUserModelJSONRoundTrip`、`TestUserTrafficLogTags`、`TestDisNodeInfoTags`、`TestUserOnLineIPTags` | 4 PASS | 面板下发 JSON 映射正确 |
| `speedtest` | `TestCoordinatesDistanceKnownCityPair` | PASS | 广州→北京 1888 km，误差 < 2% |
| `speedtest` | `TestCoordinatesDistanceToSelfIsZero`、`TestCoordinatesDistanceIsSymmetric` | 2 PASS | 球面距离边界性质 |
| `speedtest` | `TestServersXMLParsing`、`TestServersSortByDistance` | 2 PASS | 服务器列表 XML、最近节点排序、`truncate` |
| `speedtest` | `TestRelativeURL`、`TestNewOptsDefaults`、`TestMeasureLatencyAllErrors`、`Test_measureLatency`(2 子用例) | 4+2 PASS | URL 拼接、默认 10s 超时、错误时延回退 |
| `speedtest` | `TestUpload`（2 子用例，**真实外网**） | 2 PASS | 连 speedtest.net，实测上行 **5,574,903 bps** |
| `utility` | `TestInStr`、`TestMD5KnownVectors`、`TestGetRandomStringLengthAndCharset`、`TestGetSystemLoadFormat`、`TestGetSystemUptimeNumeric` | 5 PASS | MD5 标准向量、随机串字符集、负载格式 |

汇总：**19 个顶层用例 + 4 个子用例，0 失败**；`speedtest` 全量耗时 61.9 s（含外网测速）。

## 4. 已确认缺陷（3 个，均附失败用例）

| 编号 | 位置 | 现象 | 影响 |
|---|---|---|---|
| BUG-1 | `model/model.go` `NodeInfo.NodeID` | 字段无 `json:"node_id"` 标签，面板下发 `node_id` 解析后恒为 0 | 节点 ID 丢失，多节点场景无法区分 |
| BUG-2 | `model/model.go` `NodeInfo.Server` | `Server_raw` 标 `json:"server"`，同层 `Server` 字段名也匹配 `server`；`encoding/json` 对同层同名匹配字段整体忽略，两者都拿不到值 | 节点地址 `server` 恒为空 |
| BUG-3 | `speedtest/config.go` `ConfigTimes.UnmarshalXML` | 值接收者 + `cap(times)` 扩容，重新赋值只改本地副本，调用方 `cfg.Times` 仍为 nil | `<times dlN/ulN>` 测速时长永不生效，始终用默认值 |

复现（证据见 `logs/defects.log`）：

```bash
cd audit/pure && go test -tags knownbug ./model ./speedtest -run Defect -v
# 缺陷1：NodeID want 9 got 0（字段缺少 json:"node_id" 标签）
# 缺陷3：times want len 2 got 0（值接收者扩容不生效）
```

修复补丁见 `fixes/model.go.patch`、`fixes/config.go.patch`；应用后同一组用例：

```bash
# 修复分支上重建子集后
go test -tags knownbug ./model ./speedtest -run Defect -v
# --- PASS: TestDefectNodeInfoJSONTags
# --- PASS: TestDefectConfigTimesAttributes
```

## 5. 完整工程编译兼容矩阵

用公开内核逐版替换 `v2ray.com/core` 依赖（本地化模块路径后编译，未改业务源码）：

| 内核版本 | 结果 | 首个阻塞点 |
|---|---|---|
| v4.19.1+incompatible（旧域名最后版本） | ❌ | 缺 `app/router/command` 包 |
| v4.28.2 | ❌ | 缺 `app/router/command` 包 |
| v4.31.0 | ❌ | `RuleServerClient` / `AddUserRuleRequest` / `RemoveUserRequest` 未定义；`CipherType_XCHACHA20_POLY1305`、`Account.Ota`、`Account_Auto` 未定义（7 处） |
| v4.45.2 | ❌ | 同上，另加 `AES_256_CFB` / `AES_128_CFB` / `CHACHA20` / `CHACHA20_IETF` 枚举被移除（11 处） |

原因清楚：`client/userRuleServerClient.go` 调用的是 **`RuleServer` 用户中转规则服务**，`handlerServiceClient.go` 使用 **`XCHACHA20_POLY1305` + `Account.Ota` + `Account_Auto`**，这两组 API 在 v2fly 任何公开版本都不存在，属于作者自维护内核的私有扩展。亲友分支 `ximliu/my-v2ray-core` 只有改名后的 `UserRuleServer`，符号不兼容。

因此 `client`、`config`、`Manager`、`webapi`、`plugin.go`、根包共 **7 个文件**无法在本环境链接，相关功能（面板对接、节点增删改、流量统计上报、在线 IP 采集、gRPC 控制）**无法做端到端验证**，这是上游依赖缺失，不是测试环境问题。

## 6. 覆盖率与静态检查

| 指标 | 数值 |
|---|---|
| `utility` 语句覆盖率 | **90.9%**（`GetSystemLoad`/`GetSystemUptime` 错误分支未触发） |
| `speedtest` 语句覆盖率（离线用例） | 16.5%（上传/下载/最近服务器等路径依赖外网，由 `TestUpload` 覆盖） |
| `model` | 无语句（纯结构体），由 JSON 用例覆盖行为 |
| gofmt | 1 个文件不合规：`client/handlerServiceClient.go`（上游原样） |
| `bash -n install.sh / install-release.sh` | 均 OK |
| `Docker/alpine/config.json`、2 个 `docker-compose.yml` | JSON/YAML 解析通过 |

依赖漏洞（`govulncheck v1.1.4`）：**46 条**，全部来自 **Go 1.23 标准库**（`net/http`、`crypto/x509`、`crypto/tls` 等），修复版本集中在 Go 1.26.10–1.26.13。项目自身代码未引入第三方高危依赖。

## 7. 我没有做、也不建议做的部分

1. **没有执行 `install.sh` / `install-release.sh`**：这两个脚本会拉取 v2ray 内核、对接面板并**实际起一个代理节点**。在国内运营此类跨境代理服务需要相应资质，属于我不能代做的范围。
2. **没有接管你的电脑或手机去登录面板/账号**：本次全部测试在云主机本地完成，不需要任何真机登录，也没有任何验证码、扫码或账号操作。用真机“辅助登录”只会把风险引到你的账号上，收益为零。
3. **没有改动 `master` 任何一行**：测试脚本、用例、日志都在新分支；修复放在独立分支，未合并。

## 8. 复跑方式

```bash
cd automated-test/scripts
NETWORK=1 ./04-run-all.sh      # 含外网测速；去掉 NETWORK 则只跑离线用例
```

首次运行会自动建分区、下载 `v2ray-core v4.31.0` 源码（约 7.5 MB）与 Go 依赖，约 2–3 分钟。

## 9. 产物清单

- `scripts/00-setup-partition.sh` … `04-run-all.sh`：建分区、本地化内核、组装子集、兼容矩阵、一键复跑
- `tests/`：新增 15 个用例 + 3 个缺陷用例 + v2ray 错误类型桩
- `logs/`：`unit-main.log`、`defects.log`、`unit-offline.log`、`unit-all.log`
- `reports/`：3 份编译日志、覆盖率数据、govulncheck 原始报告
- `fixes/`：2 个统一格式补丁
