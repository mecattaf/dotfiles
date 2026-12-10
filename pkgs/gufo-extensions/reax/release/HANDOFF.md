# Handoff: from the release candidate to GitHub and the registry pull request

The release candidate is built, verified and tagged locally. Nothing public exists yet. Steps 3 to 7 create public
things and run only after Tom approves; each ends with a check. Steps 0 to 2 are read-only.

State at hand-off (all verified by `verify_release.sh` and the GPU kit, see `docs/QUALITY.md` section 1):

| Item | Value |
| --- | --- |
| Prepared repository (nas) | `/tmp/reax-rc/reax-gufo-extension`, branch `main`, tag `v0.1.0` (annotated) |
| Backup of the same repository | `/tmp/reax-rc/reax-gufo-extension.bundle` (`git clone` it if `/tmp` was emptied) |
| Release candidate commit (receipt taken on it) | `f9626b9f56b2897d10ec3f408e68278bc13f0bcf` |
| Tagged commit (adds only `docs/artifacts/install-verification-0.1.0.json`) | `ca57f0234a06433d8f9029a5e4dfdf949860f450` |
| Registry digest of the tagged commit | `sha256:aee5e421eb95475229bfe9f0fcc5b75ce823bc289cfb6ea0109a1161c8eb5d91` |
| Registry entry, final | `release/registry/reax.json` |
| Pull request body, final | `release/registry/pr-body.md` (title in `release/REGISTRY-PR.md`) |
| Release notes | `release/RELEASE-NOTES.md` |

Commits in the prepared repository are authored by `mecattaf` and are pushed as they are: the registry entry names the
commit hash, so do not amend, rebase or re-create the repository. If it must be re-created, redo `registry.py digest` and
update both `reax.json` and `pr-body.md` (see `release/registry/README.md`).

## 0. Variables and identity (read-only)

```bash
export DEV=/path/to/dotfiles-checkout        # checkout of prep/reax-native-gufo (any commit at or after RC's)
export REL=$DEV/pkgs/gufo-extensions/reax/release
export REPO=/tmp/reax-rc/reax-gufo-extension OWNER=mecattaf TAG=v0.1.0
export COMMIT=ca57f0234a06433d8f9029a5e4dfdf949860f450
export DIGEST=sha256:aee5e421eb95475229bfe9f0fcc5b75ce823bc289cfb6ea0109a1161c8eb5d91
gh api user --jq .login                      # must print exactly: mecattaf (otherwise stop)
```

## 1. Check the local repository (read-only)

```bash
test "$(git -C $REPO rev-parse $TAG^{commit})" = "$COMMIT" && echo tag-ok
git -C $REPO status --short | wc -l          # 0
git -C $REPO log --format='%h %an %s'        # two commits, both authored by mecattaf
grep -c "$COMMIT" "$REL/registry/pr-body.md" "$REL/registry/reax.json"      # both non-zero
grep -n 'PENDING\|@@' "$DEV/pkgs/gufo-extensions/reax/docs/QUALITY.md" "$REL/registry/pr-body.md" || echo none
```

## 2. Clean-clone digest (read-only)

```bash
rm -rf /tmp/reax-release/clone-check && git clone -q $REPO /tmp/reax-release/clone-check
git -C /tmp/reax-release/clone-check checkout -q --detach $TAG
python3 -I /path/to/gufo-extension/tools/registry.py digest /tmp/reax-release/clone-check   # must equal $DIGEST
```

(`/path/to/gufo-extension` is any clone of gufo-org/gufo-extension; `/tmp/reax-plan/ext/gufo-extension` on nas works.)

## 3. PUBLIC: create the repository and push

```bash
gh api user --jq .login        # mecattaf
gh repo create "$OWNER/reax-gufo-extension" --public \
  --description "REAX-1.4 decision ensemble for Gufo on Strix Halo: three members resident, official weights (independent port)"
git -C $REPO remote add origin "https://github.com/$OWNER/reax-gufo-extension.git"
git -C $REPO push -u origin main && git -C $REPO push origin $TAG
gh repo view "$OWNER/reax-gufo-extension" --json owner,visibility --jq '.owner.login+" "+.visibility'   # mecattaf PUBLIC
git ls-remote "https://github.com/$OWNER/reax-gufo-extension" "refs/tags/$TAG^{}" main   # both lines show $COMMIT
```

## 4. PUBLIC: GitHub release, then digest of the public tag

```bash
gh release create "$TAG" -R "$OWNER/reax-gufo-extension" --verify-tag --title "reax 0.1.0" \
  --notes-file "$REL/RELEASE-NOTES.md"
gh release view "$TAG" -R "$OWNER/reax-gufo-extension" --json author,tagName --jq '.author.login+" "+.tagName'   # mecattaf v0.1.0
rm -rf /tmp/reax-release/pubclone && git clone -q "https://github.com/$OWNER/reax-gufo-extension" /tmp/reax-release/pubclone
git -C /tmp/reax-release/pubclone checkout -q --detach $TAG
python3 -I /path/to/gufo-extension/tools/registry.py digest /tmp/reax-release/pubclone   # must equal $DIGEST; if not, stop
```

## 5. PUBLIC: fork the registry, add the entry, open the pull request

```bash
gh api user --jq .login        # mecattaf
gh repo fork gufo-org/gufo-extension --clone=false
export REGISTRY=/tmp/reax-release/registry-fork
rm -rf $REGISTRY && git clone "https://github.com/$OWNER/gufo-extension" $REGISTRY && cd $REGISTRY
git remote add upstream https://github.com/gufo-org/gufo-extension.git && git fetch upstream
git checkout -b add-reax upstream/main
cp "$REL/registry/reax.json" extensions/reax.json
python3 tools/registry.py index && python3 tools/registry.py check && python3 tools/registry.py verify reax
git status --short             # exactly: extensions/reax.json and index.json
git add -- extensions/reax.json index.json
git commit -m "Add reax 0.1.0"
```

`verify` fetches the public commit, so it needs step 3. If `upstream/main` moved after the fork, rebase first and
regenerate `index.json` last (a reviewer asked for this in #45).

```bash
gh api user --jq .login
git push -u origin add-reax
gh pr create -R gufo-org/gufo-extension --head "$OWNER:add-reax" \
  --title "Add reax 0.1.0 (REAX-1.4 decision ensemble, three members resident, official weights, gfx1151)" \
  --body-file "$REL/registry/pr-body.md"
gh pr view -R gufo-org/gufo-extension --json author,state,url --jq '.author.login+" "+.state+" "+.url'   # mecattaf OPEN
```

The pull request body already carries the commit, digest and tag; nothing needs substituting.

## 6. Record the result

Write the repository URL, the release URL and the pull request number into
`pkgs/gufo-extensions/reax/evidence/release/public-steps.md` on `prep/reax-native-gufo`, and add the PR URL to the
tracking issue. Nothing else changes in the tagged repository after this point.

## Hugging Face

Not needed: Karpo ships from the official NVFP4 files and nothing is uploaded. If a later release ships a converted
weight, its upload and terms need Tom's explicit approval first (`preparation/HUGGING-FACE-RELEASE.md` on the C3 branch).

## Open decisions for Tom

1. Licence holder line in `LICENSE`: the export used `mecattaf` (the most frequent commit author). Confirm the name.
2. Approve the public steps 3 to 5 (create `mecattaf/reax-gufo-extension`, release, fork, pull request).
3. Karpo ships as W4A16, not the release's W4A4 (`docs/QUALITY.md`, section 6). Confirm that is acceptable for 0.1.0.
4. The registry reviewer will give the usual note on an open-ended `api_version`; a 0.1.1 with a bound waits for a Gufo
   release that carries gufo#1831.
