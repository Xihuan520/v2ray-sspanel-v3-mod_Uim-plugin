# bufanyun/v2ray-sspanel-v3-mod_Uim-plugin 完整镜像说明

- 生成时间：2027-01-01 01:54:39 +0800（CST）
- 上游：https://github.com/bufanyun/v2ray-sspanel-v3-mod_Uim-plugin
- 目标仓库：https://github.com/Xihuan520/v2ray-sspanel-v3-mod_Uim-plugin
- 镜像提交：`2d157dd78933c134f1df2313078c406afc291e38`
- 归档 Release：https://github.com/Xihuan520/v2ray-sspanel-v3-mod_Uim-plugin/releases/tag/archive-20270101-015353

## 1. 采集结果

| 项目 | 数量 |
| --- | ---: |
| 分支 | 1 |
| 标签 | 0 |
| Issue | 0 |
| PR | 1 |
| 评论 | 0 |
| PR Review | 0 |
| Review 评论 | 0 |
| 时间线事件 | 18 |
| Release | 0 |
| Release 资产 | 0 |
| Fork | 50 |
| Contributor | 2 |
| Label | 9 |
| Milestone | 0 |
| Commit 评论 | 0 |
| Actions 运行 | 0 |

## 2. 附件与外部链接

- 扫描源码/Wiki/协作 JSON 文件：57 个。
- 提取 URL：2762 条；可下载附件候选：2 个。
- 成功或缓存：0 个；失败：2 个。
- 下载附件总大小：0B。
- 所有 URL、分类、来源文件和失败原因见 `mirror/attachments/links.json`、`mirror/attachments/manifest.json` 与 `mirror/attachments/failures.json`。
- 第三方普通网页链接不会被当作仓库附件整体抓取；GitHub 托管图片、Release 资产、仓库文件、Issue/PR 附件和 API 资产会尝试下载。

## 3. Wiki 与其他功能

- Wiki 克隆状态：`absent-or-disabled`。

Wiki 错误摘要：
```text
Cloning into '/home/user/v2ray-sspanel-v3-mod_Uim-plugin-mirror-20270101/wiki-20270101-015353'...
remote: Repository not found.
fatal: repository 'https://github.com/bufanyun/v2ray-sspanel-v3-mod_Uim-plugin.wiki.git/' not found

```
- GitHub Pages：未启用或无权限访问。
- Discussions：上游仓库元数据显示未启用。
- 原始 Git 引用（含可能存在的 `refs/pull/*`）保存在本地 bare 仓库和全量 bundle 中；GitHub 不允许直接推送 `refs/pull/*`，因此若有 PR，会额外映射为 `pr/N` 与 `pr/N-merge` 分支。

## 4. 完整性校验

- Git 引用比对：本地 3 条、远端 4 条；不一致 0 条，仅本地 0 条，仅远端 0 条。
- 校验和：4 个通过，失败 0 个，缺失 0 个。
- Release 资产：本地 5 个、远端 5 个；大小不一致 0 个，缺失 0 个。
- Git bundle：通过。
- 总体验证结果：**通过**。

## 5. 元数据目录

```text
mirror/
├── repository.json, releases.json, labels.json, ...
├── issues/、pulls/、comments/、reviews/、timeline/
├── attachments/（links/manifest/failures/files）
├── actions-runs.json、actions-workflows.json
├── wiki/（若 Wiki 已初始化）
├── STATS.json、collection-errors.json、remote-refs.txt
└── VERIFY.json（上传后的远端校验）
```

## 6. 复跑与恢复

```bash
bash scripts/extend_full_mirror.sh
sha256sum -c SHA256SUMS.txt
git bundle verify v2ray-sspanel-v3-mod_Uim-plugin-all-refs-*.bundle
```

## 7. 说明

本归档仅用于开源项目备份、审计和离线恢复；源代码、许可证和版权归原作者所有。脚本不执行 `git push --force`、`git push --mirror`、`git prune`、Release 资产删除或旧文件清理。若上游内容已被删除、附件签名过期或 Actions 日志超过保留期，会保留 HTTP 状态与错误信息，不伪造文件。
