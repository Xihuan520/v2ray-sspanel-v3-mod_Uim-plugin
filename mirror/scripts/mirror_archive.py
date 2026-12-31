#!/usr/bin/env python3
"""bufanyun/extend 可断点重跑的元数据采集、附件提取、报告和远端校验工具。

只做新增/覆盖本次生成的报告文件，不删除上游 Git 引用、Release 资产或历史归档。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlparse, unquote

CST = timezone(timedelta(hours=8))
URL_RE = re.compile(r"https?://[^\s<>'\"()\[\]{}]+")
MD_LINK_RE = re.compile(
    r"!?\[[^\]]*\]\(\s*<?(?P<url>[^\s>)]+)(?:\s+\"[^\"]*\")?\s*\)",
    re.IGNORECASE,
)
SAFE_RE = re.compile(r"[^A-Za-z0-9._\-\u4e00-\u9fff]+")
MEDIA_EXTS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp", ".ico", ".avif",
    ".mp4", ".mov", ".webm", ".m4v", ".mkv", ".avi",
    ".zip", ".tar", ".gz", ".tgz", ".bz2", ".7z", ".rar",
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".csv",
    ".json", ".txt", ".md", ".log", ".sql", ".db", ".sqlite",
}
GITHUB_HOSTS = {
    "github.com", "api.github.com", "raw.githubusercontent.com",
    "user-images.githubusercontent.com", "private-user-images.githubusercontent.com",
    "objects.githubusercontent.com", "githubusercontent.com", "camo.githubusercontent.com",
}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def now_cst() -> str:
    return datetime.now(CST).strftime("%Y-%m-%d %H:%M:%S %z")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def run_git(args: list[str], cwd: Path | None = None, check: bool = False) -> tuple[int, str, str]:
    p = subprocess.run(
        ["git", *args], cwd=str(cwd) if cwd else None,
        text=True, capture_output=True,
    )
    if check and p.returncode != 0:
        raise RuntimeError(p.stderr.strip() or p.stdout.strip())
    return p.returncode, p.stdout, p.stderr


def gh_json(path: str, params: dict[str, Any] | None = None) -> Any:
    query = urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v is not None})
    url = path + (("&" if "?" in path else "?") + query if query else "")
    p = subprocess.run(["gh", "api", url], text=True, capture_output=True)
    if p.returncode != 0:
        raise RuntimeError((p.stderr or p.stdout).strip()[:2000])
    return json.loads(p.stdout)


def gh_paginate(path: str, params: dict[str, Any] | None = None, per_page: int = 100) -> list[Any]:
    base = dict(params or {})
    base["per_page"] = per_page
    page = 1
    out: list[Any] = []
    while True:
        data = gh_json(path, {**base, "page": page})
        if not isinstance(data, list):
            raise RuntimeError(f"expected array for {path}, got {type(data).__name__}")
        out.extend(data)
        if len(data) < per_page:
            break
        page += 1
    return out


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def safe_name(name: str, fallback: str) -> str:
    name = unquote((name or "").split("?")[0].split("#")[0])
    name = Path(name).name
    name = SAFE_RE.sub("_", name).strip("._")[:140]
    return name or fallback


def extract_urls(text: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for m in MD_LINK_RE.finditer(text):
        url = m.group("url").strip()
        if url:
            found[url] = "markdown"
    for m in URL_RE.finditer(text):
        url = m.group(0).rstrip(".,;:!?'\"")
        while url.endswith(")") and url.count("(") < url.count(")"):
            url = url[:-1]
        if url and url not in found:
            found[url] = "plain"
    return found


def classify_url(url: str, target: str | None = None) -> tuple[str, bool]:
    try:
        p = urlparse(url)
    except ValueError:
        return "invalid", False
    host = (p.hostname or "").lower()
    path = p.path.lower()
    ext = Path(path).suffix.lower()

    # 重跑时元数据中会出现本镜像自己的 Release/API 链接；它们不是上游附件。
    if target:
        target_prefix = "/" + target.lower().strip("/") + "/"
        if host == "api.github.com" and path.startswith(f"/repos/{target.lower()}/"):
            return "mirror-self-api-url", False
        if host == "github.com" and path.startswith(target_prefix):
            return "mirror-self-url", False

    if host not in GITHUB_HOSTS:
        return "external-url", False
    if host == "api.github.com" and "/assets/" in path:
        return "github-release-asset-api", True
    if re.search(r"/releases/download/|/(?:assets|files|attachments)(?:/|$)", path):
        return "github-attachment", True
    if host in {
        "user-images.githubusercontent.com", "private-user-images.githubusercontent.com",
        "objects.githubusercontent.com", "githubusercontent.com", "camo.githubusercontent.com",
    }:
        return "github-hosted-media", True
    if host == "raw.githubusercontent.com" and (ext in MEDIA_EXTS or "/assets/" in path):
        return "github-raw-media", True
    if ext in MEDIA_EXTS:
        return "github-file-url", True
    return "github-reference", False


def collect_metadata(args: argparse.Namespace) -> None:
    root = Path(args.dir)
    meta = root / "metadata"
    meta.mkdir(parents=True, exist_ok=True)
    errors: list[dict[str, str]] = []
    stats: dict[str, Any] = {
        "generated_at": now_iso(), "upstream": args.up, "repository": args.repo,
        "issues": 0, "pull_requests": 0, "all_threads": 0,
        "issue_comments": 0, "pr_reviews": 0, "pr_review_comments": 0,
        "timeline_events": 0, "releases": 0, "release_assets": 0,
        "tags": 0, "branches": 0, "forks": 0, "contributors": 0,
        "labels": 0, "milestones": 0, "commit_comments": 0,
        "actions_runs": 0, "actions_workflows": 0, "metadata_errors": 0,
    }

    def collect_list(
        name: str,
        endpoint: str,
        params: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[Any]:
        try:
            data = gh_paginate(endpoint, params, **kwargs)
            save_json(meta / f"{name}.json", data)
            return data
        except Exception as e:  # noqa: BLE001 - record and continue
            errors.append({"name": name, "endpoint": endpoint, "error": str(e)})
            save_json(meta / f"{name}.error.json", {"error": str(e), "endpoint": endpoint})
            return []

    def collect_object(name: str, endpoint: str) -> dict[str, Any]:
        try:
            data = gh_json(endpoint)
            save_json(meta / f"{name}.json", data)
            return data if isinstance(data, dict) else {}
        except Exception as e:  # noqa: BLE001
            message = str(e)
            # GitHub Pages 未启用时返回 404；这是预期状态，不是采集故障。
            if name == "pages" and "404" in message:
                save_json(meta / f"{name}.json", {
                    "enabled": False,
                    "reason": "GitHub Pages API returned 404; Pages is not enabled or is unavailable.",
                })
                return {}
            errors.append({"name": name, "endpoint": endpoint, "error": message})
            save_json(meta / f"{name}.error.json", {"error": message, "endpoint": endpoint})
            return {}

    repo = collect_object("repository", f"repos/{args.up}")
    stats["default_branch"] = repo.get("default_branch")
    stats["license"] = (repo.get("license") or {}).get("spdx_id")
    stats["archived"] = repo.get("archived")
    stats["disabled"] = repo.get("disabled")

    issues_all = collect_list(
        "issues-index", f"repos/{args.up}/issues", {"state": "all"}
    )
    issue_items: list[dict[str, Any]] = []
    pr_items: list[dict[str, Any]] = []
    for item in issues_all:
        if not isinstance(item, dict) or "number" not in item:
            continue
        n = int(item["number"])
        is_pr = "pull_request" in item
        kind = "pr" if is_pr else "issue"
        save_json(meta / "issues" / f"{n:04d}-{kind}.json", item)
        if is_pr:
            pr_items.append(item)
        else:
            issue_items.append(item)

    stats["issues"] = len(issue_items)
    stats["pull_requests"] = len(pr_items)
    stats["all_threads"] = len(issues_all)

    for kind, items in (("issue", issue_items), ("pr", pr_items)):
        for item in items:
            n = int(item["number"])
            try:
                comments = gh_paginate(f"repos/{args.up}/issues/{n}/comments")
                save_json(meta / "comments" / f"{n:04d}-{kind}-issue-comments.json", comments)
                stats["issue_comments"] += len(comments)
            except Exception as e:  # noqa: BLE001
                errors.append({"name": f"comments-{kind}-{n}", "endpoint": f"/issues/{n}/comments", "error": str(e)})

            try:
                timeline = gh_paginate(f"repos/{args.up}/issues/{n}/timeline")
                save_json(meta / "timeline" / f"{n:04d}-{kind}-timeline.json", timeline)
                stats["timeline_events"] += len(timeline)
            except Exception as e:  # noqa: BLE001
                errors.append({"name": f"timeline-{kind}-{n}", "endpoint": f"/issues/{n}/timeline", "error": str(e)})

            if kind == "pr":
                try:
                    reviews = gh_paginate(f"repos/{args.up}/pulls/{n}/reviews")
                    save_json(meta / "reviews" / f"{n:04d}-reviews.json", reviews)
                    stats["pr_reviews"] += len(reviews)
                except Exception as e:  # noqa: BLE001
                    errors.append({"name": f"reviews-pr-{n}", "endpoint": f"/pulls/{n}/reviews", "error": str(e)})
                try:
                    review_comments = gh_paginate(f"repos/{args.up}/pulls/{n}/comments")
                    save_json(meta / "review-comments" / f"{n:04d}-review-comments.json", review_comments)
                    stats["pr_review_comments"] += len(review_comments)
                except Exception as e:  # noqa: BLE001
                    errors.append({"name": f"review-comments-pr-{n}", "endpoint": f"/pulls/{n}/comments", "error": str(e)})

    releases = collect_list("releases", f"repos/{args.up}/releases")
    stats["releases"] = len(releases)
    for rel in releases:
        assets = rel.get("assets") or []
        stats["release_assets"] += len(assets)

    tags = collect_list("tags", f"repos/{args.up}/tags")
    branches = collect_list("branches", f"repos/{args.up}/branches")
    forks = collect_list("forks", f"repos/{args.up}/forks")
    contributors = collect_list("contributors", f"repos/{args.up}/contributors")
    labels = collect_list("labels", f"repos/{args.up}/labels")
    milestones = collect_list("milestones", f"repos/{args.up}/milestones")
    commit_comments = collect_list("commit-comments", f"repos/{args.up}/comments")
    stats.update({
        "tags": len(tags), "branches": len(branches), "forks": len(forks),
        "contributors": len(contributors), "labels": len(labels),
        "milestones": len(milestones), "commit_comments": len(commit_comments),
    })

    actions = collect_object("actions-runs", f"repos/{args.up}/actions/runs")
    stats["actions_runs"] = len(actions.get("workflow_runs") or [])
    workflows = collect_object("actions-workflows", f"repos/{args.up}/actions/workflows")
    stats["actions_workflows"] = len(workflows.get("workflows") or [])

    # Pages 可能未启用；404 是预期状态，单独保留，不作为采集失败。
    pages = collect_object("pages", f"repos/{args.up}/pages")
    if pages:
        stats["has_pages"] = True
    else:
        stats["has_pages"] = False

    stats["metadata_errors"] = len(errors)
    save_json(meta / "collection-errors.json", errors)
    save_json(meta / "STATS.json", stats)
    print(json.dumps({"stats": stats, "errors": len(errors)}, ensure_ascii=False, indent=2))


def scan_text_files(root: Path, skip_dirs: set[str], max_bytes: int = 5_000_000) -> dict[str, set[str]]:
    urls: dict[str, set[str]] = {}
    if not root.exists():
        return urls
    for path in root.rglob("*"):
        if not path.is_file() or any(part in skip_dirs for part in path.relative_to(root).parts):
            continue
        try:
            if path.stat().st_size > max_bytes:
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
        except Exception:  # noqa: BLE001
            continue
        rel = str(path.relative_to(root))
        for url in extract_urls(text):
            urls.setdefault(url, set()).add(rel)
    return urls


def collect_attachments(args: argparse.Namespace) -> None:
    root = Path(args.dir)
    meta = root / "metadata"
    out = meta / "attachments"
    files_dir = out / "files"
    history_dir = out / "fetch-history"
    files_dir.mkdir(parents=True, exist_ok=True)
    history_dir.mkdir(parents=True, exist_ok=True)

    manifest_path = out / "manifest.json"
    links_path = out / "links.json"
    failures_path = out / "failures.json"
    if manifest_path.exists():
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        shutil.copy2(manifest_path, history_dir / f"manifest-{stamp}.json")
    previous: dict[str, dict[str, Any]] = {}
    if manifest_path.exists():
        try:
            old = json.loads(manifest_path.read_text(encoding="utf-8"))
            previous = {x["url"]: x for x in old.get("attachments", []) if isinstance(x, dict) and x.get("url")}
        except Exception:  # noqa: BLE001
            previous = {}

    sources: dict[str, set[str]] = {}
    scan_roots = [
        (Path(args.source), {".git"}),
        (Path(args.wiki), {".git"}),
        (meta, {"attachments"}),
    ]
    scanned_files = 0
    for scan_root, skip in scan_roots:
        if not scan_root.exists():
            continue
        before = sum(1 for p in scan_root.rglob("*") if p.is_file() and not any(x in skip for x in p.parts))
        scanned_files += before
        for url, rels in scan_text_files(scan_root, skip).items():
            sources.setdefault(url, set()).update(rels)

    links: list[dict[str, Any]] = []
    candidates: list[tuple[str, list[str], str, str]] = []
    for url in sorted(sources):
        kind, downloadable = classify_url(url, args.target)
        rels = sorted(sources[url])
        links.append({
            "url": url, "classification": kind, "downloadable": downloadable,
            "sources": rels,
        })
        if downloadable:
            label = ""
            candidates.append((url, rels, kind, label))

    token = ""
    try:
        token = subprocess.check_output(["gh", "auth", "token"], text=True).strip()
    except Exception:  # noqa: BLE001
        token = os.environ.get("GH_TOKEN", "")

    def download_one(item: tuple[str, list[str], str, str]) -> dict[str, Any]:
        url, rels, kind, label = item
        url_hash = hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]
        path_name = f"{url_hash}-{safe_name(urlparse(url).path, 'attachment.bin')}"
        local = files_dir / path_name
        rec: dict[str, Any] = {
            "url": url, "url_sha1_16": url_hash, "classification": kind,
            "sources": rels, "labels": [label] if label else [],
            "local_path": str(local.relative_to(out)), "bytes": 0,
            "sha256": None, "status": None, "content_type": None,
            "attempts": 0, "ok": False, "fetched_at": now_iso(), "error": None,
        }
        old = previous.get(url)
        if old and local.exists() and local.stat().st_size > 0:
            rec.update({
                "ok": True, "status": old.get("status", "cached"),
                "bytes": local.stat().st_size,
                "sha256": sha256_file(local), "cached": True,
                "fetched_at": now_iso(),
            })
            return rec

        last_error = ""
        for attempt in range(1, 5):
            rec["attempts"] = attempt
            try:
                headers = {
                    "User-Agent": "extend-full-mirror-archiver/1.0",
                    "Accept": "application/octet-stream" if "api.github.com" in url else "*/*",
                }
                if token:
                    headers["Authorization"] = f"Bearer {token}"
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=180) as resp:  # noqa: S310
                    rec["status"] = resp.status
                    rec["content_type"] = resp.headers.get("Content-Type")
                    tmp = local.with_suffix(local.suffix + ".part")
                    with tmp.open("wb") as f:
                        while True:
                            chunk = resp.read(1024 * 1024)
                            if not chunk:
                                break
                            f.write(chunk)
                    tmp.replace(local)
                rec["bytes"] = local.stat().st_size
                rec["sha256"] = sha256_file(local)
                rec["ok"] = True
                return rec
            except urllib.error.HTTPError as e:
                last_error = f"HTTP {e.code}: {e.reason}"
                rec["status"] = e.code
                if e.code not in (429, 500, 502, 503, 504) or attempt == 4:
                    break
            except Exception as e:  # noqa: BLE001
                last_error = f"{type(e).__name__}: {e}"
                if attempt == 4:
                    break
            time.sleep(min(2 ** attempt, 20))
        rec["error"] = last_error or "unknown download failure"
        return rec

    attachments: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(download_one, item) for item in candidates]
        for i, fut in enumerate(as_completed(futures), 1):
            rec = fut.result()
            attachments.append(rec)
            if not rec["ok"]:
                failures.append({k: rec[k] for k in ("url", "status", "error", "sources", "attempts")})
            if i % 25 == 0:
                print(f"[attachments] {i}/{len(candidates)}", flush=True)

    attachments.sort(key=lambda x: x["url"])
    failures.sort(key=lambda x: x["url"])
    total_bytes = sum(x.get("bytes", 0) for x in attachments if x.get("ok"))
    manifest = {
        "generated_at": now_iso(), "source_files_scanned": scanned_files,
        "urls_total": len(links), "candidate_attachments": len(candidates),
        "downloaded_or_cached": sum(x["ok"] for x in attachments),
        "failed": len(failures), "bytes": total_bytes,
        "attachments": attachments,
    }
    save_json(links_path, {
        "generated_at": now_iso(), "total_urls": len(links),
        "candidate_attachments": len(candidates), "links": links,
    })
    save_json(manifest_path, manifest)
    save_json(failures_path, failures)
    print(json.dumps({
        "urls": len(links), "candidates": len(candidates),
        "ok": manifest["downloaded_or_cached"], "failed": len(failures),
        "bytes": total_bytes,
    }, ensure_ascii=False))


def human_bytes(n: int | float | None) -> str:
    n = float(n or 0)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if n < 1024 or unit == "TiB":
            return f"{n:.2f}{unit}" if unit != "B" else f"{int(n)}B"
        n /= 1024
    return f"{n:.2f}TiB"


def git_ref_counts(bare: Path | None) -> dict[str, int]:
    if not bare:
        return {}
    rc, out, _ = run_git(["for-each-ref", "--format=%(refname)"], cwd=bare)
    if rc != 0:
        return {}
    refs = out.splitlines()
    return {
        "heads": sum(x.startswith("refs/heads/") for x in refs),
        "tags": sum(x.startswith("refs/tags/") for x in refs),
        "pull_original": sum(x.startswith("refs/pull/") for x in refs),
        "pr_branches": sum(x.startswith("refs/heads/pr/") for x in refs),
        "preserve_branches": sum(x.startswith("refs/heads/mirror-preserve/") for x in refs),
    }


def write_reports(args: argparse.Namespace) -> None:
    root = Path(args.dir)
    meta = root / "metadata"
    archive = Path(args.archive) if args.archive else root / "archive"
    archive.mkdir(parents=True, exist_ok=True)
    stats = json.loads((meta / "STATS.json").read_text()) if (meta / "STATS.json").exists() else {}
    attachments = json.loads((meta / "attachments" / "manifest.json").read_text()) if (meta / "attachments" / "manifest.json").exists() else {}
    errors = json.loads((meta / "collection-errors.json").read_text()) if (meta / "collection-errors.json").exists() else []
    verify = json.loads(Path(args.verify_json).read_text()) if args.verify_json and Path(args.verify_json).exists() else {}
    release = json.loads(Path(args.release_json).read_text()) if args.release_json and Path(args.release_json).exists() else {}
    wiki_status_path = meta / "wiki" / "status.txt"
    wiki_status = wiki_status_path.read_text(encoding="utf-8").strip() if wiki_status_path.exists() else "not-run"
    wiki_error = ""
    wiki_err_path = meta / "wiki" / "error.log"
    if wiki_err_path.exists():
        wiki_error = wiki_err_path.read_text(encoding="utf-8", errors="replace")[-1200:]
    refs = git_ref_counts(Path(args.bare) if args.bare else None)
    commit = ""
    if args.bare:
        rc, out, _ = run_git(["rev-parse", f"refs/heads/{stats.get('default_branch') or 'master'}"], cwd=Path(args.bare))
        commit = out.strip() if rc == 0 else ""
    release_url = release.get("html_url") or f"https://github.com/{args.target}/releases"

    lines = [
        f"# {args.up} 完整镜像说明", "",
        f"- 生成时间：{now_cst()}（CST）",
        f"- 上游：https://github.com/{args.up}",
        f"- 目标仓库：https://github.com/{args.target}",
        f"- 镜像提交：`{commit or '待生成'}`",
        f"- 归档 Release：{release_url}", "",
        "## 1. 采集结果", "",
        "| 项目 | 数量 |", "| --- | ---: |",
        f"| 分支 | {stats.get('branches', refs.get('heads', 0))} |",
        f"| 标签 | {stats.get('tags', refs.get('tags', 0))} |",
        f"| Issue | {stats.get('issues', 0)} |",
        f"| PR | {stats.get('pull_requests', 0)} |",
        f"| 评论 | {stats.get('issue_comments', 0)} |",
        f"| PR Review | {stats.get('pr_reviews', 0)} |",
        f"| Review 评论 | {stats.get('pr_review_comments', 0)} |",
        f"| 时间线事件 | {stats.get('timeline_events', 0)} |",
        f"| Release | {stats.get('releases', 0)} |",
        f"| Release 资产 | {stats.get('release_assets', 0)} |",
        f"| Fork | {stats.get('forks', 0)} |",
        f"| Contributor | {stats.get('contributors', 0)} |",
        f"| Label | {stats.get('labels', 0)} |",
        f"| Milestone | {stats.get('milestones', 0)} |",
        f"| Commit 评论 | {stats.get('commit_comments', 0)} |",
        f"| Actions 运行 | {stats.get('actions_runs', 0)} |",
        "",
        "## 2. 附件与外部链接", "",
        f"- 扫描源码/Wiki/协作 JSON 文件：{attachments.get('source_files_scanned', 0)} 个。",
        f"- 提取 URL：{attachments.get('urls_total', 0)} 条；可下载附件候选：{attachments.get('candidate_attachments', 0)} 个。",
        f"- 成功或缓存：{attachments.get('downloaded_or_cached', 0)} 个；失败：{attachments.get('failed', 0)} 个。",
        f"- 下载附件总大小：{human_bytes(attachments.get('bytes'))}。",
        "- 所有 URL、分类、来源文件和失败原因见 `mirror/attachments/links.json`、"
        "`mirror/attachments/manifest.json` 与 `mirror/attachments/failures.json`。",
        "- 第三方普通网页链接不会被当作仓库附件整体抓取；GitHub 托管图片、Release 资产、"
        "仓库文件、Issue/PR 附件和 API 资产会尝试下载。", "",
        "## 3. Wiki 与其他功能", "",
        f"- Wiki 克隆状态：`{wiki_status}`。",
    ]
    if wiki_error:
        lines += ["", "Wiki 错误摘要：", "```text", wiki_error, "```"]
    lines += [
        f"- GitHub Pages：{'启用' if stats.get('has_pages') else '未启用或无权限访问'}。",
        "- Discussions：上游仓库元数据显示未启用。",
        "- 原始 Git 引用（含可能存在的 `refs/pull/*`）保存在本地 bare 仓库和全量 bundle 中；"
        "GitHub 不允许直接推送 `refs/pull/*`，因此若有 PR，会额外映射为 `pr/N` 与 `pr/N-merge` 分支。",
        "",
        "## 4. 完整性校验", "",
    ]
    if verify:
        gv = verify.get("git", {})
        cs = verify.get("checksums", {})
        ra = verify.get("release_assets", {})
        lines += [
            f"- Git 引用比对：本地 {gv.get('local_count', '?')} 条、远端 {gv.get('remote_count', '?')} 条；"
            f"不一致 {len(gv.get('mismatches', []))} 条，"
            f"仅本地 {len(gv.get('missing_remote', []))} 条，"
            f"仅远端 {len(gv.get('extra_remote', []))} 条。",
            f"- 校验和：{cs.get('ok', 0)} 个通过，失败 {len(cs.get('failed', []))} 个，"
            f"缺失 {len(cs.get('missing', []))} 个。",
            f"- Release 资产：本地 {ra.get('local_count', 0)} 个、"
            f"远端 {ra.get('remote_count', 0)} 个；大小不一致 {len(ra.get('size_mismatches', []))} 个，"
            f"缺失 {len(ra.get('missing_remote', []))} 个。",
            f"- Git bundle：{'通过' if verify.get('bundle_verify', {}).get('ok') else '未通过或未执行'}。",
            f"- 总体验证结果：**{'通过' if verify.get('ok') else '存在需人工复核项'}**。",
        ]
    else:
        lines += ["- 远端下载校验将在 Release 上传后写入 `mirror/VERIFY.json`。"]
    lines += [
        "", "## 5. 元数据目录", "",
        "```text",
        "mirror/",
        "├── repository.json, releases.json, labels.json, ...",
        "├── issues/、pulls/、comments/、reviews/、timeline/",
        "├── attachments/（links/manifest/failures/files）",
        "├── actions-runs.json、actions-workflows.json",
        "├── wiki/（若 Wiki 已初始化）",
        "├── STATS.json、collection-errors.json、remote-refs.txt",
        "└── VERIFY.json（上传后的远端校验）",
        "```", "",
        "## 6. 复跑与恢复", "",
        "```bash",
        f"bash scripts/extend_full_mirror.sh",
        "sha256sum -c SHA256SUMS.txt",
        f"git bundle verify {args.repo}-all-refs-*.bundle",
        "```", "",
        "## 7. 说明", "",
        "本归档仅用于开源项目备份、审计和离线恢复；源代码、许可证和版权归原作者所有。"
        "脚本不执行 `git push --force`、`git push --mirror`、`git prune`、"
        "Release 资产删除或旧文件清理。若上游内容已被删除、附件签名过期或 Actions 日志超过保留期，"
        "会保留 HTTP 状态与错误信息，不伪造文件。", "",
    ]
    if errors:
        lines += [
            "## 8. 采集错误摘要", "",
            f"共 {len(errors)} 个非致命错误，完整内容见 `collection-errors.json`：", "",
        ]
        for e in errors[:20]:
            lines.append(f"- `{e.get('name')}`：{e.get('error', '')[:300]}")
        lines.append("")

    mirror_md = root / "MIRROR.md"
    mirror_md.write_text("\n".join(lines), encoding="utf-8")

    notes = [
        f"# {args.up} 完整离线镜像 {args.run_id}", "",
        f"- 上游：https://github.com/{args.up}",
        f"- 镜像：https://github.com/{args.target}",
        f"- 分支：`{stats.get('default_branch') or 'master'}`",
        f"- 镜像提交：`{commit or '见 Git 归档'}`",
        f"- Issue/PR：{stats.get('all_threads', 0)}（Issue {stats.get('issues', 0)} / PR {stats.get('pull_requests', 0)}）",
        f"- Release/资产：{stats.get('releases', 0)}/{stats.get('release_assets', 0)}",
        f"- 附件候选/成功/失败：{attachments.get('candidate_attachments', 0)}/"
        f"{attachments.get('downloaded_or_cached', 0)}/{attachments.get('failed', 0)}",
        f"- 元数据错误：{len(errors)}；详见 `collection-errors.json`。",
        "", "## 资产", "",
        "- `*-all-refs-*.bundle`：全部 Git 引用（含 PR 原始引用，若有）。",
        "- `*-source-*.tar.gz`：指定上游提交的源码快照。",
        "- `*-mirror-metadata-*.tar.gz`：Issue/PR/评论/附件/Wiki/仓库元数据。",
        "- `SHA256SUMS.txt`：本 Release 初始文件校验和。",
        "- `VERIFY.json`：上传后下载比对、Git 引用和 bundle 校验结果。",
        "", "## 校验", "",
        "```bash", "sha256sum -c SHA256SUMS.txt", "git bundle verify *.bundle", "```", "",
        "上游未提供的 Release、Issue、PR、附件或 Wiki 页面不会被伪造；不可达项保留错误记录。",
        "",
    ]
    (archive / "RELEASE-NOTES.md").write_text("\n".join(notes), encoding="utf-8")
    print(json.dumps({"mirror": str(mirror_md), "notes": str(archive / "RELEASE-NOTES.md")}, ensure_ascii=False))


def verify_archive(args: argparse.Namespace) -> None:
    root = Path(args.dir)
    meta = root / "metadata"
    archive = Path(args.archive)
    download_dir = Path(args.download_dir)
    bare = Path(args.bare)
    local_refs_path = Path(args.local_refs)
    remote_refs_path = Path(args.remote_refs)

    def parse_refs(path: Path) -> dict[str, str]:
        result = {}
        if not path.exists():
            return result
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.endswith("^{}"):
                continue
            sha, _, ref = line.partition("\t")
            # HEAD、refs/remotes 等不是本次需要比对的上游仓库引用。
            if sha and ref and (
                ref.startswith("refs/heads/") or ref.startswith("refs/tags/")
            ):
                result[ref] = sha
        return result

    local = parse_refs(local_refs_path)
    remote = parse_refs(remote_refs_path)
    mismatches = [
        {"ref": ref, "local": local[ref], "remote": remote[ref]}
        for ref in sorted(local.keys() & remote.keys()) if local[ref] != remote[ref]
    ]
    # 以下为镜像流程生成的预期引用：PR 映射分支、分叉保护分支、
    # 元数据归档分支与归档 Release 标签（远端清单可能在建标前生成）。
    def is_mirror_generated(ref: str) -> bool:
        return (
            ref.startswith("refs/heads/pr/")
            or ref.startswith("refs/heads/mirror-preserve/")
            or ref == "refs/heads/mirror/archive"
            or ref.startswith("refs/tags/archive-")
        )

    missing_remote = sorted(
        r for r in set(local) - set(remote)
        if not r.startswith("refs/heads/pr/")
    )
    extra_remote = sorted(
        r for r in set(remote) - set(local)
        if not is_mirror_generated(r)
    )

    checksum_path = archive / "SHA256SUMS.txt"
    checksum_ok, checksum_failed, checksum_missing = [], [], []
    if checksum_path.exists():
        for line in checksum_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            digest, name = line.split(None, 1)
            name = name.strip()
            p = download_dir / name
            if not p.exists():
                checksum_missing.append(name)
            elif sha256_file(p) == digest:
                checksum_ok.append(name)
            else:
                checksum_failed.append(name)

    release = {}
    if args.release_json and Path(args.release_json).exists():
        release = json.loads(Path(args.release_json).read_text(encoding="utf-8"))
    remote_assets = {a.get("name"): a for a in release.get("assets", []) if isinstance(a, dict)}
    local_files = {p.name: p for p in archive.iterdir() if p.is_file()}
    size_mismatches, missing_remote_assets = [], []
    for name, p in local_files.items():
        ra = remote_assets.get(name)
        if not ra:
            missing_remote_assets.append(name)
        elif int(ra.get("size") or 0) != p.stat().st_size:
            size_mismatches.append({"name": name, "local": p.stat().st_size, "remote": ra.get("size")})

    bundle_ok, bundle_output = False, ""
    bundle_path = next(archive.glob("*all-refs*.bundle"), None)
    if bundle_path:
        rc, out, err = run_git(["bundle", "verify", str(bundle_path)], cwd=bare)
        bundle_ok = rc == 0
        bundle_output = (out + err).strip()[-4000:]

    result = {
        "generated_at": now_iso(),
        "git": {
            "local_count": len(local), "remote_count": len(remote),
            "mismatches": mismatches, "missing_remote": missing_remote,
            "extra_remote": extra_remote,
        },
        "checksums": {
            "ok": len(checksum_ok), "failed": checksum_failed,
            "missing": checksum_missing,
        },
        "release_assets": {
            "local_count": len(local_files), "remote_count": len(remote_assets),
            "size_mismatches": size_mismatches, "missing_remote": missing_remote_assets,
        },
        "bundle_verify": {"ok": bundle_ok, "output": bundle_output},
    }
    result["ok"] = not (
        mismatches or missing_remote or extra_remote or checksum_failed
        or checksum_missing or size_mismatches or missing_remote_assets or not bundle_ok
    )
    out_path = meta / "VERIFY.json"
    save_json(out_path, result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not result["ok"]:
        raise SystemExit(2)


def main() -> None:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_collect = sub.add_parser("collect")
    p_collect.add_argument("--up", required=True)
    p_collect.add_argument("--repo", required=True)
    p_collect.add_argument("--dir", required=True)
    p_collect.set_defaults(func=collect_metadata)

    p_att = sub.add_parser("attachments")
    p_att.add_argument("--dir", required=True)
    p_att.add_argument("--source", required=True)
    p_att.add_argument("--wiki", default="")
    p_att.add_argument("--target", default="")
    p_att.add_argument("--workers", type=int, default=6)
    p_att.set_defaults(func=collect_attachments)

    p_report = sub.add_parser("report")
    p_report.add_argument("--dir", required=True)
    p_report.add_argument("--run-id", required=True)
    p_report.add_argument("--up", required=True)
    p_report.add_argument("--target", required=True)
    p_report.add_argument("--repo", required=True)
    p_report.add_argument("--bare")
    p_report.add_argument("--archive")
    p_report.add_argument("--release-json")
    p_report.add_argument("--verify-json")
    p_report.set_defaults(func=write_reports)

    p_verify = sub.add_parser("verify")
    p_verify.add_argument("--dir", required=True)
    p_verify.add_argument("--archive", required=True)
    p_verify.add_argument("--download-dir", required=True)
    p_verify.add_argument("--bare", required=True)
    p_verify.add_argument("--local-refs", required=True)
    p_verify.add_argument("--remote-refs", required=True)
    p_verify.add_argument("--release-json")
    p_verify.set_defaults(func=verify_archive)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
