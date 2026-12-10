# Lint status of the exported tree

`release/lint_release.py` exits 0 on the release export (146 files, tag v0.1.0) and on the clean clone verified by
`release/verify_release.sh`. No finding is outstanding. The README may name the public owner (install URL and
maintainer line); every other host path, host name, account name and development profile id is still refused.
