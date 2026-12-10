# Handoff: from the qualified build to the registry pull request

Nothing in this file has been run. Every command that creates something public is marked PUBLIC and
waits for Tom's approval. Each step ends with its check. Variables are exported once and reused.

Prerequisites, all local and already prepared: the code-freeze commit on `prep/reax-native-gufo`;
`docs/QUALITY.md` with every `[PENDING ...]` replaced (grep must be empty, step 1);
`release/verify_release.sh`; `release/registry/reax.json`; `release/REGISTRY-PR.md`.

## 0. Variables and identity (read-only checks)

```bash
export DEV=/path/to/dotfiles-checkout          # checkout of prep/reax-native-gufo at the code-freeze commit
export FREEZE=$(git -C "$DEV" rev-parse HEAD)  # the commit being released
export OUT=/tmp/reax-release/final             # must not exist
export OWNER=mecattaf TAG=v0.1.0
gh api user --jq .login                        # must print exactly: mecattaf (otherwise stop)
```

## 1. Quality text complete

```bash
grep -n 'PENDING' "$DEV/pkgs/gufo-extensions/reax/docs/QUALITY.md" "$DEV/pkgs/gufo-extensions/reax/release/REGISTRY-PR.md" || echo none
```

Every hit is a measured number that is still missing. Fill it from the named evidence or move the
item to section 6 of `QUALITY.md` ("Not verified"). Do not estimate. `REGISTRY-PR.md` has `@@...@@`
substitution markers that step 9 fills.

Also fix, in the files exported from `release/` (`README.md`, `RELEASE-NOTES.md`): `OWNER` and
`@MAINTAINER` become `mecattaf` and `@mecattaf`, and the memory figures ("about 80.5 GiB idle, 92.4 GiB
peak") are replaced by the measured values in QUALITY.md section 5, or deleted.

## 2. Export and lint

```bash
cd "$DEV" && python3 pkgs/gufo-extensions/reax/release/export_release.py "$FREEZE" "$OUT" --holder "<LICENCE HOLDER, see 'Open decisions'>"
python3 pkgs/gufo-extensions/reax/release/lint_release.py "$OUT"        # must exit 0
```

## 3. Local candidate and full verification (compute host)

```bash
cd "$OUT" && git init -q -b main && git add -A && git -c user.name=release -c user.email=release@localhost commit -q -m "REAX 0.1.0"
export RC=$(git rev-parse HEAD)
# on strix-coordinator, with the export staged there:
fleet-exec strix-coordinator --cwd /abs/staged/dir -- bash release/verify_release.sh /abs/export \
  --tag "$TAG" --gufo <gufo> --sdk <sdk dir> --test-build <configured Gufo build tree> --registry <registry clone>
```

Expected: no FAIL and no PENDING-RC left except S10 (GPU), which runs through the GPU kit:
`ctest -L gpu` and one `gufo decide` request against the installed module. Save the JSON result as
`docs/artifacts/install-verification-0.1.0.json` in the export (step 4), naming `$RC` as the commit it
was taken on.

## 4. Final commit and tag (local)

```bash
cd "$OUT" && cp /path/to/install-verification-0.1.0.json docs/artifacts/
git add -A && git -c user.name=<holder name> -c user.email=<holder email> commit -q -m "REAX 0.1.0: release receipts"
git tag -a "$TAG" -m "$TAG"
export COMMIT=$(git rev-parse "$TAG^{commit}")
# the tag may differ from $RC only in docs: this must print nothing
git diff --stat "$RC" "$COMMIT" -- . ':!docs' ':!README.md'
```

## 5. PUBLIC: create the repository and push

```bash
gh api user --jq .login        # mecattaf
gh repo create "$OWNER/reax-gufo-extension" --public \
  --description "REAX-1.4 decision ensemble for Gufo on Strix Halo: three members resident, official weights (independent port)"
git -C "$OUT" remote add origin "https://github.com/$OWNER/reax-gufo-extension.git"
git -C "$OUT" push -u origin main && git -C "$OUT" push origin "$TAG"
gh repo view "$OWNER/reax-gufo-extension" --json owner,visibility --jq '.owner.login+" "+.visibility'
```

## 6. PUBLIC: GitHub release

```bash
gh release create "$TAG" -R "$OWNER/reax-gufo-extension" --verify-tag --title "reax 0.1.0" \
  --notes-file "$DEV/pkgs/gufo-extensions/reax/release/RELEASE-NOTES.md"   # after the step 1 edits
gh release view "$TAG" -R "$OWNER/reax-gufo-extension" --json author,tagName --jq '.author.login+" "+.tagName'
```

## 7. Digest from a clean clone of the public tag

```bash
rm -rf /tmp/reax-release/pubclone && git clone -q "https://github.com/$OWNER/reax-gufo-extension" /tmp/reax-release/pubclone
git -C /tmp/reax-release/pubclone checkout -q --detach "$TAG"
export DIGEST=$(python3 "$REGISTRY/tools/registry.py" digest /tmp/reax-release/pubclone)   # sha256:...
# must equal the digest recorded by verify_release.sh (S3) for the same tree
```

## 8. PUBLIC: fork the registry and add the entry

```bash
gh repo fork gufo-org/gufo-extension --clone=false
export REGISTRY=/tmp/reax-release/registry-fork
git clone "https://github.com/$OWNER/gufo-extension" "$REGISTRY" && cd "$REGISTRY"
git remote add upstream https://github.com/gufo-org/gufo-extension.git && git fetch upstream
git checkout -b add-reax upstream/main
python3 - <<PY
import json
e = json.load(open("$DEV/pkgs/gufo-extensions/reax/release/registry/reax.json"))
e["releases"][0]["revision"] = "$COMMIT"
e["releases"][0]["digest"] = "$DIGEST"
json.dump(e, open("extensions/reax.json", "w"), indent=2); open("extensions/reax.json", "a").write("\n")
PY
python3 tools/registry.py index && python3 tools/registry.py check && python3 tools/registry.py verify reax
git status --short        # exactly: extensions/reax.json and index.json
git add -- extensions/reax.json index.json
git commit -m "Add reax 0.1.0"
```

If `upstream/main` moved, rebase before `index` and regenerate `index.json` last (a reviewer asked for this in #45).

## 9. PUBLIC: open the pull request

Fill the markers in `release/REGISTRY-PR.md` (`@@COMMIT@@`, `@@DIGEST@@`, `@@TAG@@`, `@@RC_COMMIT@@`,
`@@QUALITY_SUMMARY@@`, `@@MEMORY_SUMMARY@@`, `@@NOT_RUN@@`), keeping only the checklist lines that are true
for the tagged commit. Then:

```bash
sed -e "s/@@COMMIT@@/$COMMIT/g" -e "s/@@DIGEST@@/$DIGEST/g" -e "s/@@TAG@@/$TAG/g" -e "s/@@RC_COMMIT@@/$RC/g" \
  "$DEV/pkgs/gufo-extensions/reax/release/REGISTRY-PR.md" | sed -n '/^BODY:/,/^## Quality numbers/p' | sed '1d;$d' > /tmp/reax-release/pr-body.md
grep -n '@@' /tmp/reax-release/pr-body.md && echo "unfilled markers: stop"
gh api user --jq .login
git push -u origin add-reax
gh pr create -R gufo-org/gufo-extension --head "$OWNER:add-reax" \
  --title "Add reax 0.1.0 (REAX-1.4 decision ensemble, three members resident, official weights, gfx1151)" \
  --body-file /tmp/reax-release/pr-body.md
gh pr view --json author,state --jq '.author.login+" "+.state'     # mecattaf OPEN
```

## 10. Hugging Face (only if a member fell back to the GGUF route)

Not needed for the official-file route. If `docs/QUALITY.md` section 6 records a fallback, the weights
upload and its terms need Tom's explicit approval first; see `preparation/HUGGING-FACE-RELEASE.md` on
the C3 branch.

## Open decisions for Tom

1. Licence holder line in `LICENSE`: the export uses the most frequent commit author; confirm the name.
2. Approve the public steps 5, 6, 8 and 9 (create `mecattaf/reax-gufo-extension`, release, fork, PR).
3. Karpo ships as W4A16, not the release's W4A4; confirm that is acceptable for 0.1.0 (see QUALITY.md).
4. The registry reviewer will give the usual note on an open-ended `api_version`; a 0.1.1 with a bound waits
   for a Gufo release that carries gufo#1831.
