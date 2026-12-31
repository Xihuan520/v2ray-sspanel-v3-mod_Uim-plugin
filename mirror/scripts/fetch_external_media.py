#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Best-effort 抓取 Issue/文档中引用的第三方直链媒体（非 GitHub 域名）。

仅保存响应类型为 image/video/audio 的直链资源；HTML 页面、超大文件与失败项只记录，
不伪造、不删除已有文件。读取 mirror_archive.py 生成的 attachments/links.json。
"""
import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import urlparse

MEDIA_PREFIX = ("image/", "video/", "audio/")
MEDIA_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp", ".ico",
             ".mp4", ".mov", ".webm", ".m4v", ".mkv", ".mp3", ".wav", ".ogg", ".m4a")
MAX_BYTES = 100 * 1024 * 1024


def safe_name(url: str) -> str:
    p = urlparse(url).path
    base = Path(p).name or "media.bin"
    base = "".join(c if c.isalnum() or c in "._-" else "_" for c in base)[:80]
    h = hashlib.sha1(url.encode()).hexdigest()[:16]
    return f"{h}-{base}"


def main(root: str, workers: int = 6) -> int:
    root = Path(root)
    links_path = root / "metadata" / "attachments" / "links.json"
    out_dir = root / "metadata" / "attachments" / "external-files"
    out_dir.mkdir(parents=True, exist_ok=True)
    if not links_path.exists():
        print(json.dumps({"candidates": 0, "note": "links.json missing"}, ensure_ascii=False))
        return 0
    data = json.loads(links_path.read_text(encoding="utf-8"))
    urls = []
    for item in data.get("links", []):
        if item.get("classification") == "external-url":
            u = item["url"]
            path = urlparse(u).path.lower()
            if any(path.endswith(ext) for ext in MEDIA_EXT):
                urls.append((u, item.get("sources", [])))

    manifest_path = out_dir / "external-manifest.json"
    previous = {}
    if manifest_path.exists():
        try:
            for x in json.loads(manifest_path.read_text()).get("attachments", []):
                previous[x["url"]] = x
        except Exception:
            pass

    def fetch(t):
        url, sources = t
        rec = {"url": url, "sources": sources, "ok": False, "status": None,
               "content_type": None, "bytes": 0, "sha256": None, "local_path": None,
               "error": None, "cached": False}
        old = previous.get(url)
        target = out_dir / safe_name(url)
        if old and old.get("ok") and target.exists() and target.stat().st_size > 0:
            rec.update(old)
            rec["cached"] = True
            return rec
        for attempt in range(1, 4):
            try:
                req = urllib.request.Request(url, headers={
                    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                                  "Chrome/120 Safari/537.36",
                    "Accept": "image/avif,image/webp,*/*",
                })
                with urllib.request.urlopen(req, timeout=60) as resp:
                    ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip()
                    rec["status"] = resp.status
                    rec["content_type"] = ctype
                    if not ctype.startswith(MEDIA_PREFIX) and not any(
                            urlparse(url).path.lower().endswith(e) for e in MEDIA_EXT):
                        rec["error"] = f"not-media content-type={ctype}"
                        return rec
                    tmp = target.with_suffix(target.suffix + ".part")
                    h = hashlib.sha256()
                    n = 0
                    with tmp.open("wb") as f:
                        while True:
                            chunk = resp.read(1024 * 1024)
                            if not chunk:
                                break
                            n += len(chunk)
                            if n > MAX_BYTES:
                                raise RuntimeError("exceeds 100MB cap")
                            f.write(chunk)
                            h.update(chunk)
                    tmp.replace(target)
                rec.update(ok=True, bytes=n, sha256=h.hexdigest(),
                           local_path=str(target.relative_to(root / "metadata")))
                return rec
            except urllib.error.HTTPError as e:
                rec["status"] = e.code
                rec["error"] = f"HTTP {e.code}: {e.reason}"
                if e.code not in (429, 500, 502, 503, 504) or attempt == 3:
                    return rec
            except Exception as e:  # noqa: BLE001
                rec["error"] = f"{type(e).__name__}: {e}"
                if attempt == 3:
                    return rec
            time.sleep(2 * attempt)
        return rec

    results = []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(fetch, x) for x in urls]
        for i, fut in enumerate(as_completed(futs), 1):
            results.append(fut.result())
            if i % 20 == 0:
                print(f"[external-media] {i}/{len(urls)}", flush=True)

    results.sort(key=lambda x: x["url"])
    manifest = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                "candidates": len(urls),
                "ok": sum(x["ok"] for x in results),
                "failed_or_skipped": sum(not x["ok"] for x in results),
                "attachments": results}
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"candidates": len(urls), "ok": manifest["ok"],
                      "failed_or_skipped": manifest["failed_or_skipped"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 6))
