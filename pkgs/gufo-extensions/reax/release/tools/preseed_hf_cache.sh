#!/usr/bin/env bash
# Pre-seed a Hugging Face hub cache with already-staged REAX-1.4 files so that
# `gufo model install reax-1.4` finds them and downloads nothing.
#
# Gufo (extension_manager transfer/download.rs, reuse()) looks for
#   $HF_HUB_CACHE/models--decisionmodels--REAX-1.4/blobs/<sha256>
# (HF_HUB_CACHE, else $HF_HOME/hub, else ~/.cache/huggingface/hub), requires the
# size to match, hard-links it into the model store and re-verifies the SHA-256.
# Only blobs/ is read by Gufo; refs/ and snapshots/ are written as well so the
# cache is also valid for huggingface_hub tools.
#
# usage: preseed_hf_cache.sh [--verify] [--dry-run] SOURCE_DIR LOCK CACHE_DIR
#   SOURCE_DIR  directory laid out like the repository (part-karpo/..., LICENSE, ...)
#   LOCK        models.lock.json of the extension
#   CACHE_DIR   the hub cache (value for HF_HUB_CACHE); must be on the SAME
#               filesystem as SOURCE_DIR and as the Gufo model directory
#   --verify    also recompute every SHA-256 (slow for 135 GB; Gufo re-checks anyway)
#   --dry-run   print what would be linked
# Files of the lock that are missing from SOURCE_DIR are skipped and listed.
# A file whose size differs from the lock is an error. Nothing is ever copied:
# if a hard link is impossible the script stops.
set -euo pipefail

verify=0 dry=0
while [ $# -gt 0 ]; do
  case $1 in
    --verify) verify=1 ;;
    --dry-run) dry=1 ;;
    --) shift; break ;;
    -*) echo "unknown option $1" >&2; exit 2 ;;
    *) break ;;
  esac
  shift
done
[ $# -eq 3 ] || { sed -n '2,/^set -euo/p' "$0" | sed '$d' >&2; exit 2; }
src=$1 lock=$2 cache=$3

plan=$(python3 -I - "$lock" <<'PY'
import json, sys
lock = json.load(open(sys.argv[1]))
for model in lock["models"].values():
    for comp in model.values():
        repo = comp["source"]["hf"]; rev = comp["source"]["revision"]
        for f in comp["files"]:
            print("\t".join([repo, rev, f["sha256"], str(f["size"]), f["path"]]))
PY
)

linked=0 skipped=0 present=0 bytes=0
while IFS=$'\t' read -r repo rev sha size path; do
  file=$src/$path
  if [ ! -f "$file" ]; then
    echo "skip (not staged): $path" >&2; skipped=$((skipped + 1)); continue
  fi
  actual=$(stat -c %s -- "$file")
  [ "$actual" = "$size" ] || { echo "size mismatch: $path is $actual, lock says $size" >&2; exit 1; }
  if [ $verify = 1 ]; then
    got=$(sha256sum -- "$file" | cut -d' ' -f1)
    [ "$got" = "$sha" ] || { echo "sha256 mismatch: $path" >&2; exit 1; }
  fi
  repodir=$cache/models--${repo/\//--}
  blob=$repodir/blobs/$sha
  snap=$repodir/snapshots/$rev/$path
  if [ $dry = 1 ]; then echo "would link $path -> $blob"; continue; fi
  mkdir -p "$repodir/blobs" "$repodir/refs" "$(dirname "$snap")"
  if [ -e "$blob" ]; then
    [ "$(stat -c %s -- "$blob")" = "$size" ] || { echo "existing blob has wrong size: $blob" >&2; exit 1; }
    present=$((present + 1))
  else
    ln -- "$file" "$blob" || { echo "cannot hard-link $file (different filesystem?); not copying" >&2; exit 1; }
    linked=$((linked + 1)); bytes=$((bytes + size))
  fi
  # relative symlink snapshots/<rev>/<path> -> blobs/<sha256>
  depth=$(awk -F/ '{print NF-1}' <<<"$path")
  up=../..; for _ in $(seq 1 "$depth"); do up=$up/..; done
  ln -sfn -- "$up/blobs/$sha" "$snap"
  printf '%s' "$rev" > "$repodir/refs/main"
done <<<"$plan"
echo "linked $linked blobs ($bytes bytes), already present $present, not staged $skipped"
