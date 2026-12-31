#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""补抓上一轮因中文路径未编码而失败的第三方媒体；对确认为 404/403 的死链尝试 Wayback。"""
import hashlib, json, sys, time, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

MEDIA_PREFIX = ("image/", "video/", "audio/")
MEDIA_EXT = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".bmp", ".ico",
             ".mp4", ".mov", ".webm", ".m4v", ".mkv", ".mp3", ".wav", ".ogg", ".m4a")
MAX_BYTES = 100 * 1024 * 1024


def enc(u: str) -> str:
    p = urllib.parse.urlsplit(u)
    return urllib.parse.urlunsplit((
        p.scheme, p.netloc,
        urllib.parse.quote(p.path, safe="/%"),
        urllib.parse.quote(p.query, safe="=&?/%+"),
        p.fragment))


def safe_name(u: str) -> str:
    base = Path(urllib.parse.urlparse(u).path).name or "media.bin"
    base = "".join(c if c.isalnum() or c in "._-" else "_" for c in base)[:80]
    return f"{hashlib.sha1(u.encode()).hexdigest()[:16]}-{base}"


def fetch(url, timeout=45):
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
        "Accept": "image/avif,image/webp,*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        ctype = (r.headers.get("Content-Type") or "").split(";")[0].strip()
        data = r.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise RuntimeError("exceeds cap")
        return r.status, ctype, data


def wayback(u):
    api = "https://archive.org/wayback/available?" + urllib.parse.urlencode({"url": u})
    status, _, data = fetch(api, timeout=30)
    j = json.loads(data.decode("utf-8", "replace"))
    snap = (j.get("archived_snapshots") or {}).get("closest") or {}
    if snap.get("available") and snap.get("url"):
        return snap["url"]
    return None


def main(root):
    root = Path(root)
    fdir = root / "metadata/attachments/external-files"
    fdir.mkdir(parents=True, exist_ok=True)
    src = fdir / "external-manifest.json"
    old = json.loads(src.read_text(encoding="utf-8"))
    targets = [x for x in old["attachments"] if not x.get("ok")]
    # 明显是 shell 模板变量（如 .../download/$）的不是真实附件，直接归类跳过。
    targets = [x for x in targets if not x["url"].rstrip().endswith("$")
               and "$" not in urllib.parse.urlparse(x["url"]).path.split("/")[-1]]

    def work(rec):
        u = rec["url"]
        out = fdir / safe_name(u)
        r = {"url": u, "sources": rec.get("sources", []), "ok": False, "bytes": 0,
             "sha256": None, "local_path": None, "method": None, "error": None,
             "attempts": 0, "status": rec.get("status")}
        last = None
        for attempt in (1, 2):
            r["attempts"] = attempt
            try:
                status, ctype, data = fetch(enc(u))
                if not (ctype.startswith(MEDIA_PREFIX) or
                        urllib.parse.urlparse(u).path.lower().endswith(MEDIA_EXT)):
                    raise RuntimeError(f"not-media {ctype}")
                out.write_bytes(data)
                r.update(ok=True, bytes=len(data),
                         sha256=hashlib.sha256(data).hexdigest(),
                         local_path=str(out.relative_to(root / "metadata")),
                         status=status, method="direct-encoded")
                return r
            except urllib.error.HTTPError as e:
                last = f"HTTP {e.code}"
                r["status"] = e.code
                if e.code in (404, 403, 410) and attempt == 1:
                    try:
                        wb = wayback(u)
                        if wb:
                            status, ctype, data = fetch(wb)
                            out.write_bytes(data)
                            r.update(ok=True, bytes=len(data),
                                     sha256=hashlib.sha256(data).hexdigest(),
                                     local_path=str(out.relative_to(root / "metadata")),
                                     status=status, method="wayback:" + wb)
                            return r
                    except Exception as e2:  # noqa: BLE001
                        last += f"; wayback failed: {type(e2).__name__}"
                if e.code not in (429, 500, 502, 503, 504):
                    break
            except Exception as e:  # noqa: BLE001
                last = f"{type(e).__name__}: {e}"
            time.sleep(1 + attempt)
        r["error"] = last
        return r

    results = []
    with ThreadPoolExecutor(max_workers=8) as ex:
        futs = [ex.submit(work, x) for x in targets]
        for i, f in enumerate(as_completed(futs), 1):
            results.append(f.result())
            if i % 25 == 0:
                print(f"[retry] {i}/{len(targets)}", flush=True)

    ok = [r for r in results if r["ok"]]
    failed = [r for r in results if not r["ok"]]
    out = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "retried": len(targets), "recovered": len(ok), "still_failed": len(failed),
           "recovered_by": {m: sum(1 for r in ok if r["method"] == m)
                           for m in sorted({r["method"] for r in ok})},
           "attachments": results}
    (fdir / "external-retry-manifest.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: out[k] for k in ("retried", "recovered", "still_failed", "recovered_by")},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
