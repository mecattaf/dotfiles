{ runCommand, patch, python3, domicile }:

# Keep the selected upstream engine and native binaries. Only the Manganese
# source that its shell builder reads receives the seat's decoration policy.
runCommand "domicile-seat-shell" { nativeBuildInputs = [ patch python3 ]; } ''
  mkdir -p "$out"
  cp -rs --no-preserve=mode ${domicile}/. "$out/"
  workspace="$out/libexec/domicile/workspace"
  # cp -s links an existing workspace package link back to upstream too.
  # Preserve those packages' original relative links so imports resolve into
  # this SDK tree, including the few source files materialized below.
  python3 - ${domicile}/libexec/domicile/workspace "$workspace" <<'PY'
  import os, pathlib, shutil, sys
  original, copied = map(pathlib.Path, sys.argv[1:])
  for directory, dirs, files in os.walk(original, followlinks=False):
      for name in dirs + files:
          source = pathlib.Path(directory) / name
          if source.is_symlink():
              target = copied / source.relative_to(original)
              target.unlink()
              target.symlink_to(os.readlink(source))
          elif source.is_file():
              relative = source.relative_to(original)
              # Vite realpaths ordinary file links. Keep Manganese's complete
              # source graph here so its imports and React contexts cannot
              # accidentally jump back to the unmodified upstream packages.
              if relative.parts[:2] == ("shells", "manganese") and "node_modules" not in relative.parts:
                  target = copied / relative
                  target.unlink()
                  shutil.copyfile(source, target)
  PY
  for change in ${./domicile-seat-decoration.patch} ${./domicile-seat-pointer.patch}; do
    # patch refuses symlinks, and writing through one would touch the upstream
    # store. Materialize only each patch's existing Manganese source files.
    python3 - "$change" "$workspace" <<'PY'
  import pathlib, shutil, sys
  change, workspace = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
  paths = set()
  for line in change.read_text().splitlines():
      if not line.startswith("--- a/"):
          continue
      relative = line[6:].split("\t", 1)[0]
      path = pathlib.PurePosixPath(relative)
      if not relative.startswith("shells/manganese/") or ".." in path.parts:
          raise SystemExit("seat patches must only change Manganese")
      paths.add(path)
  if not paths:
      raise SystemExit("seat patch changes no existing Manganese files")
  for relative in paths:
      target = workspace / relative
      if target.is_symlink():
          original = target.resolve(strict=True)
          target.unlink()
          shutil.copyfile(original, target)
  PY
    patch --batch --forward --fuzz=0 --directory="$workspace" -p1 < "$change"
  done
  # The upstream builder resolves its SDK relative to its own real path.
  cp --remove-destination ${domicile}/libexec/domicile/builder "$out/libexec/domicile/builder"
  chmod +x "$out/libexec/domicile/builder"
  test "$(readlink -f "$out/libexec/domicile/engine")" = "$(readlink -f ${domicile}/libexec/domicile/engine)"
  test "$(readlink -f "$out/bin/domicile-compositor")" = "$(readlink -f ${domicile}/bin/domicile-compositor)"
  test "$(readlink -f "$workspace/shells/manganese/shell/node_modules/@domicile-desktop/manganese-window-management/src/usePointerWarp.ts")" = "$workspace/shells/manganese/window-management/src/usePointerWarp.ts"
''
