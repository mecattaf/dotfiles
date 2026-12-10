#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Repeat, on the compute host, everything a registry reviewer will do with an exported REAX
# tree, without creating anything public and without touching global git configuration.
#
#   verify_release.sh EXPORT_DIR [options]
#
# EXPORT_DIR   output of release/export_release.py (the standalone repository tree)
# --tag TAG        tag to create in the local bare remote (default v0.1.0)
# --owner NAME     account part of the public URL that is redirected for the one command (default mecattaf)
# --work DIR       scratch directory (default /tmp/reax-release/verify-<tag>-<utc>); must be new
# --registry DIR   read-only clone source of gufo-org/gufo-extension (default /tmp/reax-plan/ext/gufo-extension)
# --gufo PATH      gufo binary (default: gufo from PATH)
# --sdk DIR        extension SDK for builds (GUFO_SDK_DIR; default: the environment value, else none)
# --model-src DIR  staged official release directory (default /tmp/reax-release/REAX-1.4)
# --preseed FILE   release/tools/preseed_hf_cache.sh (default: next to this script)
# --lock FILE      models.lock.json (default: EXPORT_DIR/models.lock.json)
# --test-build DIR a configured Gufo build tree with the extension's test targets (enables STEP tests)
# --no-build       do not build; stop after the steps that need no module
# --help
#
# Steps (S1..S10). A step that cannot run on the current export is recorded PENDING-RC with the
# reason; it is wired and runs unchanged on the release candidate. Every step appends one JSON line
# to WORK/steps.jsonl and the script ends with a summary table. Exit status: 0 when no step FAILED
# (PENDING-RC does not fail), 1 otherwise.
#
# Rules kept: builds hold a build slot (flock build-0, else build-1) and use
# CMAKE_BUILD_PARALLEL_LEVEL=4; runtime-sensitive commands run under runtime-test; the only
# global state touched is under WORK; the registry clone is read-only (a private copy is edited).
set -uo pipefail

SELF=$(readlink -f "$0"); HERE=$(dirname "$SELF")
TAG=v0.1.0 OWNER=mecattaf WORK= REGISTRY=/tmp/reax-plan/ext/gufo-extension GUFO=gufo SDK=${GUFO_SDK_DIR:-}
MODEL_SRC=/tmp/reax-release/REAX-1.4 PRESEED=$HERE/tools/preseed_hf_cache.sh LOCK= TEST_BUILD= NO_BUILD=0
RUNTIME_TEST=${RUNTIME_TEST:-$HOME/.local/bin/runtime-test}
FLAGS=${FLAGS:-/tmp/reax-gpu-qualification/flags}

usage() { sed -n '2,/^set -uo/p' "$SELF" | sed '$d' | sed 's/^# \{0,1\}//'; }
[ $# -ge 1 ] || { usage >&2; exit 2; }
case $1 in -h|--help) usage; exit 0 ;; esac
EXPORT=$(readlink -f "$1"); shift
while [ $# -gt 0 ]; do
  case $1 in
    --tag) TAG=$2; shift ;; --owner) OWNER=$2; shift ;; --work) WORK=$2; shift ;;
    --registry) REGISTRY=$2; shift ;; --gufo) GUFO=$2; shift ;; --sdk) SDK=$2; shift ;; --model-src) MODEL_SRC=$2; shift ;;
    --preseed) PRESEED=$2; shift ;; --lock) LOCK=$2; shift ;; --test-build) TEST_BUILD=$2; shift ;;
    --no-build) NO_BUILD=1 ;; -h|--help) usage; exit 0 ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
  shift
done
[ -f "$EXPORT/extension.json" ] || { echo "not an exported tree: $EXPORT" >&2; exit 2; }
[ -n "$LOCK" ] || LOCK=$EXPORT/models.lock.json
[ -n "$WORK" ] || WORK=/tmp/reax-release/verify-$TAG-$(date -u +%Y%m%dT%H%M%SZ)
[ ! -e "$WORK" ] || { echo "work dir exists: $WORK" >&2; exit 2; }
mkdir -p "$WORK"/{home,store,logs}
WORK=$(readlink -f "$WORK")
PUBLIC_URL=https://github.com/$OWNER/reax-gufo-extension
BARE=$WORK/reax-gufo-extension.git
STEPS=$WORK/steps.jsonl
: >"$STEPS"
FAILED=0

# ----------------------------------------------------------------------------------------- helpers
jstr() { python3 -I -c 'import json,sys; print(json.dumps(sys.argv[1]))' "$1"; }
record() {  # record STEP STATUS DETAIL
  local step=$1 status=$2 detail=$3
  printf '{"step":%s,"status":%s,"detail":%s,"at":"%s"}\n' "$(jstr "$step")" "$(jstr "$status")" \
    "$(jstr "$detail")" "$(date -u +%FT%TZ)" >>"$STEPS"
  printf '%-10s %-12s %s\n' "$step" "$status" "$detail"
  [ "$status" = FAIL ] && FAILED=1
  return 0
}
build_slot() {  # run a build command in a build slot
  flock -n -E 200 "$FLAGS/build-0.lock" "$@"; local rc=$?
  if [ $rc -eq 200 ]; then flock -w 3600 "$FLAGS/build-1.lock" "$@"; rc=$?; fi
  return $rc
}
isolated() { "$RUNTIME_TEST" -- "$@"; }          # private runtime tree, no GPU
redirect_env() {                                  # command-scoped URL redirect (no global git config)
  echo GIT_CONFIG_COUNT=1 "GIT_CONFIG_KEY_0=url.$BARE.insteadOf" "GIT_CONFIG_VALUE_0=$PUBLIC_URL"
}

# --------------------------------------------------------------------------------------- S1 lint
LINT_COPY=$WORK/lint-copy
cp -a "$EXPORT" "$LINT_COPY"
rm -rf "$LINT_COPY/.git"   # the export may already be a git repository; lint reads the tree only
if python3 -I "$HERE/lint_release.py" "$LINT_COPY" >"$WORK/logs/lint.log" 2>&1; then
  record S1-lint PASS "lint_release.py clean"
else
  record S1-lint FAIL "$(grep '^summary' "$WORK/logs/lint.log" | tail -1) (see logs/lint.log)"
fi

# ------------------------------------------------------------- S2 local bare remote, tag, clean clone
SRC=$WORK/src
cp -a "$EXPORT" "$SRC"
rm -rf "$SRC/.git"
(
  cd "$SRC" && git init -q -b main && git config user.name release && git config user.email release@localhost &&
  git add -A && git commit -q -m "REAX $TAG release candidate" &&
  git tag -a "$TAG" -m "$TAG" && git clone -q --bare "$SRC" "$BARE"
) >"$WORK/logs/bare.log" 2>&1
if COMMIT=$(git -C "$BARE" rev-parse "$TAG^{commit}" 2>/dev/null); then
  record S2-bare PASS "bare remote $BARE, $TAG at $COMMIT"
else
  record S2-bare FAIL "could not build the bare remote (logs/bare.log)"; COMMIT=
fi
CLEAN=$WORK/clean
[ -z "$COMMIT" ] || { git clone -q "$BARE" "$CLEAN" && git -C "$CLEAN" checkout -q --detach "$COMMIT"; }
REG_DIGEST=
if [ -d "$CLEAN" ]; then
  REG_DIGEST=$(python3 -I "$REGISTRY/tools/registry.py" digest "$CLEAN" 2>"$WORK/logs/digest.err" | tail -1)
  record S3-digest PASS "registry.py digest of the clean clone: $REG_DIGEST"
fi

# ------------------------------------------------------------------------------ S4 install by URL
INSTALL_OK=0
if [ "$NO_BUILD" = 1 ] || [ -z "$COMMIT" ]; then
  record S4-install SKIP "--no-build or no commit"
else
  t0=$(date +%s)
  # shellcheck disable=SC2046
  build_slot "$RUNTIME_TEST" -- env $(redirect_env) HOME="$WORK/home" GUFO_EXTENSIONS_DIR="$WORK/store" ${SDK:+GUFO_SDK_DIR=$SDK} \
    CMAKE_BUILD_PARALLEL_LEVEL=4 "$GUFO" extension install "$PUBLIC_URL@$COMMIT" --yes \
    >"$WORK/logs/install-url.log" 2>&1
  rc=$?; secs=$(( $(date +%s) - t0 ))
  warnings=$(grep -ci 'warning:' "$WORK/logs/install-url.log" || true)
  if [ $rc -eq 0 ]; then
    INSTALL_OK=1
    record S4-install PASS "rc 0 in ${secs}s, $warnings compiler warnings, last line: $(tail -1 "$WORK/logs/install-url.log")"
  else
    record S4-install FAIL "rc $rc in ${secs}s; first error: $(grep -m1 -iE 'error' "$WORK/logs/install-url.log" | cut -c1-200) (logs/install-url.log)"
  fi
fi

# --------------------------------------------------------------- S5 diagnose and installed digest
if [ "$INSTALL_OK" = 1 ]; then
  isolated env HOME="$WORK/home" GUFO_EXTENSIONS_DIR="$WORK/store" "$GUFO" diagnose --section extensions \
    >"$WORK/logs/diagnose.log" 2>&1
  if grep -Eq 'reax14.*available|available.*reax14' "$WORK/logs/diagnose.log"; then
    inst=$(python3 -I -c 'import json,sys; print(next((e.get("digest","") for e in json.load(open(sys.argv[1]))["extensions"] if e["name"]=="reax"),""))' "$WORK/store/installed.json" 2>/dev/null | sed 's/^sha256://')
    if [ -n "$inst" ] && [ "sha256:$inst" = "$REG_DIGEST" ]; then
      record S5-diagnose PASS "provider reax14 available; installed digest equals registry.py digest"
    else
      record S5-diagnose FAIL "provider available but installed digest '${inst:-none}' != $REG_DIGEST"
    fi
  else
    record S5-diagnose FAIL "provider reax14 not available (logs/diagnose.log)"
  fi
else
  record S5-diagnose PENDING-RC "needs a successful install (S4)"
fi

# ---------------------------------------------------------------------- S6 offline install (no network)
if [ "$INSTALL_OK" = 1 ]; then
  mkdir -p "$WORK/home-offline" "$WORK/store-offline"
  t0=$(date +%s)
  isolated unshare -rn env HOME="$WORK/home-offline" GUFO_EXTENSIONS_DIR="$WORK/store-offline" ${SDK:+GUFO_SDK_DIR=$SDK} \
    CMAKE_BUILD_PARALLEL_LEVEL=4 "$GUFO" extension install "$CLEAN" --yes >"$WORK/logs/install-offline.log" 2>&1
  rc=$?
  changed=$(git -C "$CLEAN" status --porcelain | wc -l)
  if [ $rc -eq 0 ] && [ "$changed" = 0 ]; then
    record S6-offline PASS "unshare -rn install from the clean clone rc 0 in $(( $(date +%s) - t0 ))s, clone_changed_files 0"
  else
    record S6-offline FAIL "rc $rc, clone_changed_files $changed (logs/install-offline.log)"
  fi
else
  record S6-offline PENDING-RC "needs a successful install (S4)"
fi

# ------------------------------------------------------------------------ S7 CPU tests from the tree
if [ -n "$TEST_BUILD" ] && [ -d "$TEST_BUILD" ]; then
  targets=$(python3 -I -c 'import json,sys; m=json.load(open(sys.argv[1])); print(" ".join(t["target"] for t in m.get("tests",[])))' "$EXPORT/extension.json")
  if [ -z "$targets" ]; then
    record S7-ctest-cpu PENDING-RC "extension.json declares no tests yet (C5)"
  else
    # shellcheck disable=SC2086
    build_slot "$RUNTIME_TEST" -- env CMAKE_BUILD_PARALLEL_LEVEL=4 cmake --build "$TEST_BUILD" --target $targets \
      >"$WORK/logs/tests-build.log" 2>&1 &&
    isolated ctest --test-dir "$TEST_BUILD" -L reax -LE gpu --output-on-failure >"$WORK/logs/ctest-cpu.log" 2>&1
    rc=$?
    record S7-ctest-cpu "$([ $rc -eq 0 ] && echo PASS || echo FAIL)" "$(grep -E 'tests passed|tests failed' "$WORK/logs/ctest-cpu.log" | tail -1) (rc $rc)"
  fi
else
  record S7-ctest-cpu PENDING-RC "needs --test-build DIR (Gufo build tree configured with this extension) and declared tests"
fi

# ----------------------------------------------------- S8 offline model install from a pre-seeded cache
if [ ! -f "$LOCK" ]; then
  record S8-model PENDING-RC "no models.lock.json in the export (C3 branch not merged yet)"
elif [ ! -x "$PRESEED" ] && [ ! -f "$PRESEED" ]; then
  record S8-model PENDING-RC "release/tools/preseed_hf_cache.sh not found"
elif [ ! -d "$MODEL_SRC" ]; then
  record S8-model PENDING-RC "staged release directory $MODEL_SRC absent"
elif [ "$INSTALL_OK" != 1 ]; then
  record S8-model PENDING-RC "needs a successful install (S4)"
else
  # same filesystem as the staged release so files are linked, never copied
  CACHE=$(dirname "$MODEL_SRC")/verify-hf-cache-$(basename "$WORK"); MODELS=$(dirname "$MODEL_SRC")/verify-models-$(basename "$WORK")
  mkdir -p "$CACHE" "$MODELS"
  if bash "$PRESEED" "$MODEL_SRC" "$LOCK" "$CACHE" >"$WORK/logs/preseed.log" 2>&1 &&
     isolated unshare -rn env HOME="$WORK/home" GUFO_EXTENSIONS_DIR="$WORK/store" HF_HUB_CACHE="$CACHE" \
       GUFO_MODELS_DIR="$MODELS" "$GUFO" model install reax-1.4 >"$WORK/logs/model-install.log" 2>&1; then
    probe=$(find "$MODELS" -type f -size +1M | head -1)
    links=$( [ -n "$probe" ] && stat -c %h "$probe" || echo 0)
    if [ "${links:-0}" -ge 2 ]; then record S8-model PASS "offline model install rc 0, files hard-linked (link count $links)"
    else record S8-model FAIL "installed but files are not linked (link count ${links:-0})"; fi
  else
    record S8-model FAIL "preseed or offline model install failed (logs/preseed.log, logs/model-install.log)"
  fi
  echo "scratch kept for inspection: $CACHE $MODELS (delete only these two directories)" >>"$WORK/logs/model-install.log"
fi

# -------------------------------------------------------------------------- S9 registry tools, local only
REGCLONE=$WORK/registry
if [ -d "$REGISTRY/.git" ] && [ -n "$COMMIT" ]; then
  git clone -q --no-hardlinks "$REGISTRY" "$REGCLONE" 2>"$WORK/logs/registry-clone.log"
  python3 -I - "$HERE/registry/reax.json" "$REGCLONE/extensions/reax.json" "$OWNER" "$COMMIT" "$REG_DIGEST" <<'PY'
import json, sys
src, dst, owner, commit, digest = sys.argv[1:6]
e = json.load(open(src))
e["homepage"] = e["homepage"].replace("OWNER", owner)
e["source"] = e["source"].replace("OWNER", owner)
e["maintainers"] = ["@" + owner]
e["releases"][0].update(revision=commit, digest=digest)
json.dump(e, open(dst, "w"), indent=2); open(dst, "a").write("\n")
PY
  reg() { (cd "$REGCLONE" && python3 -I tools/registry.py "$@"); }
  reg index >"$WORK/logs/registry-index.log" 2>&1
  if reg check >"$WORK/logs/registry-check.log" 2>&1; then
    record S9-registry-check PASS "$(tail -1 "$WORK/logs/registry-check.log")"
  else
    record S9-registry-check FAIL "$(tail -1 "$WORK/logs/registry-check.log")"
  fi
  # verify fetches the source URL: redirect it to the bare remote for this one command
  # shellcheck disable=SC2046
  if (cd "$REGCLONE" && env $(redirect_env) python3 -I tools/registry.py verify reax) >"$WORK/logs/registry-verify.log" 2>&1; then
    record S9-registry-verify PASS "$(tail -1 "$WORK/logs/registry-verify.log")"
  else
    record S9-registry-verify FAIL "$(tail -1 "$WORK/logs/registry-verify.log")"
  fi
  git -C "$REGCLONE" diff --stat >"$WORK/logs/registry-diff.txt" 2>&1; git -C "$REGCLONE" status --short >>"$WORK/logs/registry-diff.txt"
else
  record S9-registry PENDING-RC "registry clone $REGISTRY or commit missing"
fi

# ---------------------------------------------------------------------- S10 GPU label and decide request
record S10-gpu PENDING-RC "ctest -L gpu and one decide request go through the GPU kit (gpu_job.sh), not from this script; run them on the final module"

# --------------------------------------------------------------------------------------------- summary
python3 -I - "$STEPS" "$WORK" "$TAG" "$COMMIT" "$REG_DIGEST" <<'PY'
import json, sys
steps = [json.loads(l) for l in open(sys.argv[1])]
out = {"schema": "reax.verify-release/1", "tag": sys.argv[3], "commit": sys.argv[4], "registry_digest": sys.argv[5],
       "steps": steps, "pending_rc": [s["step"] for s in steps if s["status"] == "PENDING-RC"],
       "failed": [s["step"] for s in steps if s["status"] == "FAIL"]}
json.dump(out, open(sys.argv[2] + "/verify-result.json", "w"), indent=2)
print("\nsummary: %d pass, %d fail, %d pending-rc, %d skipped -> %s/verify-result.json" % (
    sum(s["status"] == "PASS" for s in steps), len(out["failed"]), len(out["pending_rc"]),
    sum(s["status"] == "SKIP" for s in steps), sys.argv[2]))
PY
exit $FAILED
