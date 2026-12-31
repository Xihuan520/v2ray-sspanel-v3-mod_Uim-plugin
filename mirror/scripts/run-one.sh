#!/usr/bin/env bash
# 单个 bufanyun 仓库的全量离线镜像驱动（幂等、只增不删、可断点重跑）。
# 用法: run-one.sh <UP_OWNER> <UP_REPO> [RUN_ID]
# 不使用 git push --force / --mirror / prune / 删除 Release 资产或本地历史目录。
set -uo pipefail
export GIT_TERMINAL_PROMPT=0
export PYTHONUNBUFFERED=1

UP_OWNER="${1:?need owner}"
UP_REPO="${2:?need repo}"
RUN_ID="${3:-$(date +%Y%m%d-%H%M%S)}"
UP="${UP_OWNER}/${UP_REPO}"
TGT_OWNER="Xihuan520"
TGT="${TGT_OWNER}/${UP_REPO}"
UP_URL="https://github.com/${UP}.git"
UP_WIKI_URL="https://github.com/${UP}.wiki.git"
TGT_URL="https://github.com/${TGT}.git"

ROOT="/home/user/${UP_REPO}-mirror-20270101"
BIN="/home/user/mirror-batch-20270101/bin"
SCRIPT_DIR="${ROOT}/scripts"
BARE="${ROOT}/bare"
WORK="${ROOT}/work"
META="${ROOT}/metadata"
ARCHIVE_ROOT="${ROOT}/archive"
ARCHIVE="${ARCHIVE_ROOT}/${RUN_ID}"
LOG_DIR="${ROOT}/logs"
VERIFY_ROOT="${ROOT}/verify"
CHAT_DIR="/home/user/Doubao/chats/38463071924941826"
DELIVER="${CHAT_DIR}/mirror-deliverables/${UP_REPO}"
LOG="${LOG_DIR}/${UP_REPO}-${RUN_ID}.log"

mkdir -p "$ROOT" "$SCRIPT_DIR" "$META" "$ARCHIVE" "$LOG_DIR" "$VERIFY_ROOT" "$DELIVER"
cp -f "$BIN/mirror_archive.py" "$SCRIPT_DIR/mirror_archive.py"
cp -f "$BIN/fetch_external_media.py" "$SCRIPT_DIR/fetch_external_media.py"
cp -f "$BIN/retry_external_media.py" "$SCRIPT_DIR/retry_external_media.py" 2>/dev/null || true
cp -f "$0" "$SCRIPT_DIR/run-one.sh"

# 单仓库并发锁：同一仓库的第二个实例直接退出，避免互相覆盖。
exec 9>"${ROOT}/.run.lock"
if command -v flock >/dev/null 2>&1; then
  flock -n 9 || { echo "[${UP_REPO}] another instance is running; exit 3"; exit 3; }
fi

FAILURES=()
WARNINGS=()
START_TS="$(date +%s)"
trap 'rc=$?; if [ $rc -ne 0 ]; then echo "[${UP_REPO}] FAILED rc=${rc} at $(date -Is) log=${LOG}"; fi' EXIT

log() { echo "[${UP_REPO} $(date -u +%H:%M:%SZ)] $*"; }
stage() { echo; echo "==================== $* ===================="; }
optional() { # name cmd... （全局未开启 errexit，无需切换）
  local name="$1"; shift
  "$@"
  local rc=$?
  if [ "$rc" -eq 0 ]; then log "OK ${name}"; else
    log "WARN ${name} rc=${rc}"; WARNINGS+=("${name}=${rc}")
  fi
}

exec > >(tee -a "$LOG") 2>&1
log "RUN_ID=${RUN_ID} up=${UP} target=${TGT}"

# 0. 上游默认分支 ------------------------------------------------------------
DEFAULT_BRANCH="$(gh api "repos/${UP}" --jq '.default_branch // "master"' 2>/dev/null || echo master)"
log "default branch: ${DEFAULT_BRANCH}"

# 1. 目标仓库（已存在则复用，绝不重建/删除） -----------------------------------
stage "ensure target repository"
gh auth setup-git >/dev/null 2>&1 || true
if gh repo view "$TGT" >/dev/null 2>&1; then
  log "target exists: ${TGT}"
else
  gh repo create "$TGT" --public \
    --description "Full offline mirror/archive of ${UP}: Git refs, issues/PRs, comments, attachments, wiki and checksums." \
    2>&1 | tail -3
  sleep 3
fi
gh api -X PATCH "repos/${TGT}" \
  -f description="Full offline mirror/archive of ${UP}: Git refs, issues/PRs, comments, attachments, wiki and checksums." \
  -f homepage="https://github.com/${UP}" >/dev/null 2>&1 || true
# 同步 topics（best-effort，不影响主流程）
TOPICS_JSON="$(gh api "repos/${UP}" --jq '[.topics[]?]' 2>/dev/null || echo '[]')"
if [ "$TOPICS_JSON" != "[]" ] && [ -n "$TOPICS_JSON" ]; then
  python3 - "$TGT" "$TOPICS_JSON" <<'PY' || true
import json, subprocess, sys
repo, topics = sys.argv[1], json.loads(sys.argv[2])
# gh 2.4 的 -f 会把 JSON 数组当成字符串；通过 stdin 传真正的 JSON body。
subprocess.run(["gh","api","-X","PUT",f"repos/{repo}/topics","--input","-"],
               input=json.dumps({"names": topics}), text=True, check=False)
PY
fi

# 2. 裸仓库引用（不 prune、不 force 已有 head/tag） -----------------------------
stage "clone/fetch all git references"
if [ -d "${BARE}/objects" ] && [ -f "${BARE}/HEAD" ]; then
  git --git-dir="$BARE" remote remove origin 2>/dev/null || true
  git --git-dir="$BARE" remote add origin "$UP_URL"
  git --git-dir="$BARE" fetch origin \
    '+refs/heads/*:refs/heads/*' \
    '+refs/tags/*:refs/tags/*' 2>&1 | tail -4 || true
  # PR 原始引用（若有）
  if git ls-remote origin 'refs/pull/*/head' 2>/dev/null | grep -q .; then
    git --git-dir="$BARE" fetch origin \
      '+refs/pull/*/head:refs/pull/*/head' \
      '+refs/pull/*/merge:refs/pull/*/merge' 2>&1 | tail -3 || true
  fi
else
  if [ -e "$BARE" ]; then
    # 目录已存在但不是有效裸库：初始化为裸库后抓取（不删除任何文件）。
    log "existing dir is not a valid bare repo; git init --bare then fetch"
    git init --bare "$BARE" >/dev/null
    git --git-dir="$BARE" remote add origin "$UP_URL"
  else
    git clone --mirror "$UP_URL" "$BARE" 2>&1 | tail -4
  fi
  git --git-dir="$BARE" fetch origin \
    '+refs/heads/*:refs/heads/*' '+refs/tags/*:refs/tags/*' 2>&1 | tail -4 || true
  if git ls-remote origin 'refs/pull/*/head' 2>/dev/null | grep -q .; then
    git --git-dir="$BARE" fetch origin \
      '+refs/pull/*/head:refs/pull/*/head' \
      '+refs/pull/*/merge:refs/pull/*/merge' 2>&1 | tail -3 || true
  fi
fi
git --git-dir="$BARE" remote remove target 2>/dev/null || true
git --git-dir="$BARE" remote add target "$TGT_URL"

stage "push heads/tags (no force for branches/tags)"
while IFS=$'\t' read -r sha ref; do
  [ -n "${sha:-}" ] || continue
  case "$ref" in
    refs/heads/*|refs/tags/*)
      if git --git-dir="$BARE" push target "${ref}:${ref}" 2>&1 | grep -E 'error|reject|failed|non-fast' | head -3; then
        log "WARN push issue for ${ref} (preserving remote and continuing)"
        WARNINGS+=("push-${ref}")
      fi ;;
  esac
done < <(git --git-dir="$BARE" for-each-ref --format='%(objectname)%09%(refname)' refs/heads refs/tags)

# PR 引用 GitHub 禁止直接推送：映射为 pr/N 与 pr/N-merge；分叉时保留旧远端 SHA。
while IFS= read -r prref; do
  [ -n "$prref" ] || continue
  rest="${prref#refs/pull/}"
  num="${rest%%/*}"; kind="${rest##*/}"
  if [ "$kind" = "head" ]; then dst="refs/heads/pr/${num}"; else dst="refs/heads/pr/${num}-merge"; fi
  local_sha="$(git --git-dir="$BARE" rev-parse "$prref" 2>/dev/null || true)"
  [ -n "$local_sha" ] || continue
  remote_sha="$(git --git-dir="$BARE" ls-remote target "$dst" 2>/dev/null | awk '{print $1}')"
  if [ -z "$remote_sha" ]; then
    git --git-dir="$BARE" push target "${prref}:${dst}" 2>&1 | grep -E '\[new|error|reject' | tail -2 || true
  elif [ "$remote_sha" = "$local_sha" ]; then
    :
  elif git --git-dir="$BARE" merge-base --is-ancestor "$remote_sha" "$local_sha" 2>/dev/null; then
    git --git-dir="$BARE" push target "${prref}:${dst}" 2>&1 | grep -E 'forced|error|reject' | tail -2 || true
  else
    preserve="refs/heads/mirror-preserve/pr-${num}-${kind}-${remote_sha:0:12}"
    log "divergent PR ref; preserve ${remote_sha:0:12} as ${preserve}"
    git --git-dir="$BARE" push target "${remote_sha}:${preserve}" 2>&1 | tail -1 || true
    git --git-dir="$BARE" push target "${prref}:${dst}" 2>&1 | grep -E 'forced|error|reject' | tail -2 || true
  fi
done < <(git --git-dir="$BARE" for-each-ref --format='%(refname)' refs/pull)

gh api -X PATCH "repos/${TGT}" -f default_branch="$DEFAULT_BRANCH" >/dev/null 2>&1 || \
  log "WARN could not set default branch=${DEFAULT_BRANCH}"

# 3. 工作树 / Wiki ------------------------------------------------------------
stage "prepare work tree"
if [ ! -d "${WORK}/.git" ]; then
  git clone "$UP_URL" "$WORK" 2>&1 | tail -3
else
  git -C "$WORK" remote remove origin 2>/dev/null || true
  git -C "$WORK" remote add origin "$UP_URL"
  git -C "$WORK" fetch origin '+refs/heads/*:refs/heads/*' '+refs/tags/*:refs/tags/*' 2>&1 | tail -3 || true
fi
git -C "$WORK" remote remove target 2>/dev/null || true
git -C "$WORK" remote add target "$TGT_URL"
git -C "$WORK" checkout "$DEFAULT_BRANCH" 2>&1 | tail -2 || true
git -C "$WORK" merge --ff-only "origin/${DEFAULT_BRANCH}" 2>&1 | tail -2 || \
  log "WARN work tree ff merge skipped (local state retained)"

WIKI_ARG="${ROOT}/.no-wiki"
WIKI_STATUS="not-run"
stage "wiki"
mkdir -p "$META/wiki"
if [ -d "${ROOT}/wiki/.git" ]; then
  if git -C "${ROOT}/wiki" fetch origin '+refs/heads/*:refs/heads/*' 2>>"$META/wiki/error.log"; then
    WIKI="${ROOT}/wiki"; WIKI_STATUS="ok"
  else WIKI_STATUS="fetch-failed"; fi
else
  WIKI="${ROOT}/wiki-${RUN_ID}"
  if git clone "$UP_WIKI_URL" "$WIKI" >"$META/wiki/clone.log" 2>&1; then
    if [ -n "$(git -C "$WIKI" ls-files 2>/dev/null)" ]; then WIKI_STATUS="ok"; else WIKI_STATUS="empty"; fi
  else
    WIKI_STATUS="absent-or-disabled"
    WIKI=""; cp -f "$META/wiki/clone.log" "$META/wiki/error.log" 2>/dev/null || true
  fi
fi
echo "$WIKI_STATUS" > "$META/wiki/status.txt"
if [ -n "$WIKI" ] && [ -d "$WIKI" ]; then
  mkdir -p "$META/wiki-pages"
  # 仅复制页面文件（不含 .git），供元数据包归档；失败不影响主流程。
  ( cd "$WIKI" && tar --exclude='.git' -cf - . 2>/dev/null ) | \
    tar -xf - -C "$META/wiki-pages" 2>/dev/null || true
fi
[ -n "$WIKI" ] && WIKI_ARG="$WIKI"
log "wiki status=${WIKI_STATUS}"

# 4. 元数据 + 附件 ------------------------------------------------------------
stage "collect metadata"
optional metadata python3 "$SCRIPT_DIR/mirror_archive.py" collect \
  --up "$UP" --repo "$UP_REPO" --dir "$ROOT"

stage "download GitHub-hosted attachments"
optional attachments python3 "$SCRIPT_DIR/mirror_archive.py" attachments \
  --dir "$ROOT" --source "$WORK" --wiki "$WIKI_ARG" --target "$TGT" --workers 6

stage "best-effort third-party direct media"
optional external-media python3 "$SCRIPT_DIR/fetch_external_media.py" "$ROOT" 6
optional external-retry python3 "$SCRIPT_DIR/retry_external_media.py" "$ROOT" 2>/dev/null || true

# 5. 引用清单 / 离线包 / 初始校验 ---------------------------------------------
stage "refs manifests and archives"
git --git-dir="$BARE" for-each-ref \
  --format='%(objectname)%09%(refname)' | sort > "$META/local-refs.txt"
git ls-remote "$TGT_URL" 2>/dev/null | sort > "$META/remote-refs.txt"

# 校验用清单：把 refs/pull/N/{head,merge} 映射成目标端的 pr/N[-merge] 分支。
{
  cat "$META/local-refs.txt"
  git --git-dir="$BARE" for-each-ref refs/pull \
    --format='%(objectname)%09%(refname)' 2>/dev/null | \
  awk -F'\t' '{
    split($2,a,"/"); num=a[3]; kind=a[4];
    dst=(kind=="head" ? "refs/heads/pr/" num : "refs/heads/pr/" num "-merge");
    print $1 "\t" dst
  }'
} | sort -u > "$META/local-refs-for-verify.txt"

SHA="$(git --git-dir="$BARE" rev-parse "refs/heads/${DEFAULT_BRANCH}" 2>/dev/null || true)"
[ -n "$SHA" ] || SHA="$(git -C "$WORK" rev-parse HEAD)"
BUNDLE="${ARCHIVE}/${UP_REPO}-all-refs-${RUN_ID}.bundle"
SOURCE_TGZ="${ARCHIVE}/${UP_REPO}-source-${RUN_ID}.tar.gz"
META_TGZ="${ARCHIVE}/${UP_REPO}-mirror-metadata-${RUN_ID}.tar.gz"
META_FINAL_TGZ="${ARCHIVE}/${UP_REPO}-mirror-metadata-final-${RUN_ID}.tar.gz"

# 初次报告（含基础统计），随后生成源码/元数据/校验。
optional report-initial python3 "$SCRIPT_DIR/mirror_archive.py" report \
  --dir "$ROOT" --run-id "$RUN_ID" --up "$UP" --target "$TGT" --repo "$UP_REPO" \
  --bare "$BARE" --archive "$ARCHIVE"

BUNDLE_REFS=(--branches --tags)
while IFS= read -r r; do [ -n "$r" ] && BUNDLE_REFS+=("$r"); done \
  < <(git --git-dir="$BARE" for-each-ref --format='%(refname)' refs/pull)
git --git-dir="$BARE" bundle create "$BUNDLE" "${BUNDLE_REFS[@]}" 2>&1 | tail -2 || \
  { log "ERROR bundle create failed"; FAILURES+=("bundle"); }

git -C "$WORK" archive --format=tar.gz --prefix="${UP_REPO}-${SHA}/" \
  -o "$SOURCE_TGZ" "$SHA" 2>&1 | tail -2 || { log "ERROR source archive failed"; FAILURES+=("source"); }

META_ITEMS=(metadata scripts)
[ -f "$ROOT/MIRROR.md" ] && META_ITEMS+=(MIRROR.md)
tar czf "$META_TGZ" -C "$ROOT" "${META_ITEMS[@]}" 2>/dev/null || \
  { log "ERROR metadata tar failed"; FAILURES+=("meta-tar"); }

( cd "$ARCHIVE" && find . -maxdepth 1 -type f \
    \( -name '*.bundle' -o -name '*.tar.gz' -o -name 'RELEASE-NOTES.md' \) -print0 \
    | sort -z | xargs -0 sha256sum > SHA256SUMS.txt )

# 6. Release（同名覆盖上传；历史 Release/资产不删除） -------------------------
TAG="archive-${RUN_ID}"
stage "release ${TAG}"
RELEASE_FILES=()
for f in "$BUNDLE" "$SOURCE_TGZ" "$META_TGZ" "$ARCHIVE/RELEASE-NOTES.md" "$ARCHIVE/SHA256SUMS.txt"; do
  [ -s "$f" ] && RELEASE_FILES+=("$f")
done
if gh release view "$TAG" --repo "$TGT" >/dev/null 2>&1; then
  gh release upload "$TAG" "${RELEASE_FILES[@]}" --repo "$TGT" --clobber 2>&1 | tail -3
else
  gh release create "$TAG" "${RELEASE_FILES[@]}" --repo "$TGT" --target "$SHA" \
    --title "${UP_REPO} full mirror archive ${RUN_ID}" \
    --notes-file "$ARCHIVE/RELEASE-NOTES.md" 2>&1 | tail -3
fi
gh api "repos/${TGT}/releases/tags/${TAG}" > "$META/release.json" 2>/dev/null || true
RELEASE_ID="$(python3 -c 'import json;print(json.load(open("'$META'/release.json")).get("id",""))' 2>/dev/null || true)"
RELEASE_URL="$(python3 -c 'import json;print(json.load(open("'$META'/release.json")).get("html_url",""))' 2>/dev/null || echo "")"

# 7. 下载远端资产并独立校验（失败则用 API 逐资产补下载） ----------------------
stage "download + verify"
DL="${VERIFY_ROOT}/download-${RUN_ID}"
mkdir -p "$DL"
# gh 2.4 的 download 不支持 --clobber；每个 RUN_ID 使用全新下载目录。
gh release download "$TAG" --repo "$TGT" --dir "$DL" 2>&1 | tail -2 || true
if [ -s "$META/release.json" ]; then
  while IFS=$'\t' read -r aid aname; do
    [ -n "$aid" ] || continue
    if [ ! -s "$DL/$aname" ]; then
      gh api -H "Accept: application/octet-stream" \
        "repos/${TGT}/releases/assets/${aid}" > "$DL/$aname" 2>/dev/null || true
    fi
  done < <(python3 -c 'import json;d=json.load(open("'$META'/release.json"));[print(a["id"]+"\t"+a["name"]) for a in d.get("assets",[])]' 2>/dev/null)
fi

VERIFY_RC=0
python3 "$SCRIPT_DIR/mirror_archive.py" verify \
  --dir "$ROOT" --archive "$ARCHIVE" --download-dir "$DL" \
  --bare "$BARE" \
  --local-refs "$META/local-refs-for-verify.txt" \
  --remote-refs "$META/remote-refs.txt" \
  --release-json "$META/release.json" || VERIFY_RC=$?
[ "$VERIFY_RC" -eq 0 ] || WARNINGS+=("verify=${VERIFY_RC}")

# 8. 最终报告 + 最终元数据包 + 二次校验清单 ----------------------------------
stage "finalize reports"
python3 "$SCRIPT_DIR/mirror_archive.py" report \
  --dir "$ROOT" --run-id "$RUN_ID" --up "$UP" --target "$TGT" --repo "$UP_REPO" \
  --bare "$BARE" --archive "$ARCHIVE" \
  --release-json "$META/release.json" \
  --verify-json "$META/VERIFY.json" || true

# 最终元数据包（含 VERIFY、附件清单、最终报告）
FINAL_ITEMS=(metadata scripts)
[ -f "$ROOT/MIRROR.md" ] && FINAL_ITEMS+=(MIRROR.md)
( cd "$ROOT" && tar czf "$META_FINAL_TGZ" "${FINAL_ITEMS[@]}" 2>/dev/null ) || \
  { log "WARN final metadata tar failed"; WARNINGS+=("meta-final-tar"); }

cp -f "$ROOT/MIRROR.md" "$ARCHIVE/MIRROR-FINAL.md"
cp -f "$ARCHIVE/RELEASE-NOTES.md" "$ARCHIVE/RELEASE-NOTES-final.md"
[ -f "$META/VERIFY.json" ] && cp -f "$META/VERIFY.json" "$ARCHIVE/VERIFY.json"
( cd "$ARCHIVE" && find . -maxdepth 1 -type f \
    \( -name 'MIRROR-FINAL.md' -o -name 'RELEASE-NOTES-final.md' -o -name 'VERIFY.json' \
       -o -name "$(basename "$META_FINAL_TGZ")" \) -print0 \
  | sort -z | xargs -0 sha256sum > SHA256SUMS-FINAL.txt )

gh release upload "$TAG" \
  "$ARCHIVE/MIRROR-FINAL.md" \
  "$ARCHIVE/RELEASE-NOTES-final.md" \
  "$ARCHIVE/VERIFY.json" \
  "$META_FINAL_TGZ" \
  "$ARCHIVE/SHA256SUMS-FINAL.txt" \
  --repo "$TGT" --clobber 2>&1 | tail -3 || WARNINGS+=("final-upload")

if [ -n "$RELEASE_ID" ]; then
  gh api -X PATCH "repos/${TGT}/releases/${RELEASE_ID}" \
    -f body="$(cat "$ARCHIVE/RELEASE-NOTES-final.md")" >/dev/null 2>&1 || true
fi

# 9. 元数据提交到 mirror/archive 分支，并把默认分支快进合并（不强制） -----------
stage "commit metadata to mirror/archive and default branch"
mkdir -p "$WORK/mirror/scripts" "$WORK/mirror/wiki"
cp -a "$META/." "$WORK/mirror/" 2>/dev/null || true
cp -f "$ROOT/MIRROR.md" "$WORK/MIRROR.md"
cp -f "$SCRIPT_DIR"/*.py "$WORK/mirror/scripts/" 2>/dev/null || true
cp -f "$0" "$WORK/mirror/scripts/run-one.sh" 2>/dev/null || true
if [ -n "${WIKI:-}" ] && [ -d "$WIKI" ]; then
  tar --exclude='.git' -cf - -C "$WIKI" . 2>/dev/null | tar -xf - -C "$WORK/mirror/wiki" 2>/dev/null || true
fi

git -C "$WORK" fetch target '+refs/heads/*:refs/remotes/target/*' 2>&1 | tail -2 || true
if git -C "$WORK" show-ref --verify --quiet refs/heads/mirror/archive; then
  git -C "$WORK" checkout mirror/archive 2>&1 | tail -2
  if git -C "$WORK" rev-parse --verify target/mirror/archive >/dev/null 2>&1; then
    git -C "$WORK" merge --no-edit target/mirror/archive 2>&1 | tail -2 || {
      git -C "$WORK" merge --abort 2>/dev/null || true
      WARNINGS+=("mirror-branch-merge")
    }
  fi
else
  git -C "$WORK" checkout -b mirror/archive "$DEFAULT_BRANCH" 2>&1 | tail -2
fi
git -C "$WORK" add MIRROR.md mirror 2>/dev/null || true
if git -C "$WORK" diff --cached --quiet; then
  log "no metadata changes on mirror/archive"
else
  git -C "$WORK" -c user.name="Xihuan520" -c user.email="624015796@qq.com" \
    commit -m "chore(mirror): archive ${UP} metadata, attachments and verification (${RUN_ID})" 2>&1 | tail -3
fi
git -C "$WORK" push target mirror/archive 2>&1 | tail -3 || WARNINGS+=("push-mirror-branch")

# 让默认分支也包含归档说明（快进；若有分叉则生成合并提交，绝不 force）。
git -C "$WORK" checkout "$DEFAULT_BRANCH" 2>&1 | tail -1 || true
if git -C "$WORK" rev-parse --verify "target/${DEFAULT_BRANCH}" >/dev/null 2>&1; then
  git -C "$WORK" merge --no-edit "target/${DEFAULT_BRANCH}" 2>&1 | tail -2 || \
    { git -C "$WORK" merge --abort 2>/dev/null || true; WARNINGS+=("default-sync-merge"); }
fi
if git -C "$WORK" merge --ff-only mirror/archive 2>&1 | tail -2; then
  :
else
  git -C "$WORK" merge --no-edit mirror/archive 2>&1 | tail -3 || WARNINGS+=("default-merge-commit")
fi
git -C "$WORK" push target "$DEFAULT_BRANCH" 2>&1 | tail -3 || WARNINGS+=("push-default")

# 10. 结果 JSON + 交付到当前对话项目目录 ---------------------------------------
STATS_JSON="$META/STATS.json"
[ -f "$STATS_JSON" ] || echo '{}' > "$STATS_JSON"
python3 - "$ROOT" "$UP" "$TGT" "$RUN_ID" "$DEFAULT_BRANCH" "$SHA" \
  "$TAG" "$RELEASE_URL" "$VERIFY_RC" "$(printf '%s,' "${FAILURES[@]}")" \
  "$(printf '%s,' "${WARNINGS[@]}")" <<'PY'
import json, sys, pathlib
(root, up, tgt, run, branch, sha, tag, url, vrc, fails, warns) = sys.argv[1:12]
root = pathlib.Path(root)
def load(p, d=None):
    try: return json.loads((root/p).read_text(encoding="utf-8"))
    except Exception: return d if d is not None else {}
stats = load("metadata/STATS.json", {})
verify = load("metadata/VERIFY.json", {})
attach = load("metadata/attachments/manifest.json", {})
result = {
  "upstream": up, "target": tgt, "run_id": run, "default_branch": branch,
  "mirror_sha": sha, "tag": tag, "release_url": url,
  "verify_rc": int(vrc or 0), "verify_ok": bool(verify.get("ok")),
  "failures": [x for x in fails.split(",") if x],
  "warnings": [x for x in warns.split(",") if x],
  "stats": {k: stats.get(k) for k in (
      "branches","tags","issues","pull_requests","issue_comments","pr_reviews",
      "pr_review_comments","timeline_events","releases","release_assets","forks",
      "contributors","labels","actions_runs","metadata_errors","has_pages","license")},
  "attachments": {k: attach.get(k) for k in (
      "urls_total","candidate_attachments","downloaded_or_cached","failed","bytes")},
}
result["status"] = "ok" if not result["failures"] and result["verify_ok"] and not result["warnings"] \
  else ("failed" if result["failures"] or result["verify_rc"] not in (0,2) else "complete-with-warnings")
(root/"RESULT.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps(result, ensure_ascii=False, indent=2))
PY

mkdir -p "$DELIVER"
for f in MIRROR.md RESULT.json; do [ -f "$ROOT/$f" ] && cp -f "$ROOT/$f" "$DELIVER/"; done
for f in "$ARCHIVE"/RELEASE-NOTES-final.md "$ARCHIVE"/SHA256SUMS.txt "$ARCHIVE"/SHA256SUMS-FINAL.txt \
         "$META/VERIFY.json" "$META/STATS.json" "$META/release.json" \
         "$ARCHIVE"/*metadata-final*.tar.gz; do
  [ -f "$f" ] && cp -f "$f" "$DELIVER/" 2>/dev/null || true
done
cp -f "$LOG" "$DELIVER/last-run.log" 2>/dev/null || true

ELAPSED=$(( $(date +%s) - START_TS ))
log "DONE elapsed=${ELAPSED}s status=$(python3 -c 'import json;print(json.load(open("'$ROOT'/RESULT.json"))["status"])' 2>/dev/null || echo unknown)"
log "release=${RELEASE_URL}"
exit 0
