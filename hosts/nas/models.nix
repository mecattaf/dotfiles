{
  config,
  lib,
  pkgs,
  ...
}:
# Materialize weights only by explicit request. The monthly LaCie routine
# excludes models. Check independent recovery copies before retiring any file.
let
  cfg = config.myNas.models;
  storageRoot = "/mnt/nas";
  modelsRoot = "${storageRoot}/models";

  catalog = import ../../lib/local-models.nix { inherit lib; };
  modelStore = import ../../lib/model-store.nix { inherit catalog lib; };
  # The Library wants EVERY catalog artifact — canonical, candidate, and the
  # aux/appliance sets — because it is the archive; per-host selection happens
  # device-side via wanted.json. Retired rows keep their artifacts here too.
  # The one exception is a gated row (source.gate, lib/local-models.nix): it
  # waits for a step only Tom can take, so library-fetch does not download it.
  libraryManifest = (pkgs.formats.json { }).generate "library-manifest.json" (
    modelStore.manifestFor (
      builtins.filter (id: catalog.artifacts.${id}.source.gate == null) (
        builtins.attrNames catalog.artifacts
      )
    )
  );

  fetchScript = pkgs.writeShellApplication {
    name = "library-fetch";
    runtimeInputs = [
      pkgs.jq
      pkgs.curl
      pkgs.coreutils
    ];
    text = ''
      # Explicit staging on compute is allowed without changing the NAS default.
      weights="''${LIBRARY_FETCH_WEIGHTS:-${modelsRoot}/weights}"
      # Optional scoped manifest for an explicit acquisition from a worktree.
      # The nightly job retains the complete catalog as its default.
      manifest="''${LIBRARY_FETCH_MANIFEST:-${libraryManifest}}"
      fail=0
      # Fail before downloads when a scoped manifest has the wrong root shape;
      # a jq failure inside process substitution would otherwise look successful.
      jq -e 'type == "array" and all(.[];
        (.id | type == "string") and (.files | type == "array"))' \
        "$manifest" >/dev/null

      # Authenticate when agenix has delivered the token (nas became a recipient
      # 2026-08-28). Public catalog rows never needed it; gated ones were 401ing
      # this loop into DOWNLOAD FAILED with no hint that a credential was the
      # missing piece. A box without the secret degrades to exactly the previous
      # anonymous behaviour rather than failing.
      #
      # The token goes in a 0600 header file, never on the curl argv — argv is
      # world-readable through /proc and this runs as root. curl drops the
      # Authorization header when huggingface.co redirects to its signed CDN
      # host; that is both correct and required, since cdn-lfs rejects a request
      # carrying a bearer it did not issue.
      auth=()
      token_file=/run/agenix/huggingface-token
      if [ -r "$token_file" ] && jq -e \
        'any(.[] | .files[]; (.url // "") | startswith("https://huggingface.co/"))' \
        "$manifest" >/dev/null; then
        hdr="$(mktemp)"
        chmod 600 "$hdr"
        printf 'Authorization: Bearer %s\n' "$(cat "$token_file")" > "$hdr"
        trap 'rm -f "$hdr"' EXIT
        auth=(-H "@$hdr")
        echo "library-fetch: authenticating to Hugging Face with the agenix token"
      else
        echo "library-fetch: no Hugging Face authentication needed or available; anonymous fetches"
      fi
      while IFS=$'\t' read -r id name bytes oid url; do
        dest="$weights/$id/$name"
        if [ -e "$dest" ] && [ "$(stat -c %s "$dest")" = "$bytes" ]; then
          continue
        fi
        if [ -z "$url" ] || [ "$url" = null ]; then
          echo "library-fetch: missing local artifact $id/$name; restore its verified NAS archive" >&2
          fail=1
          continue
        fi
        echo "library-fetch: downloading $id/$name ($bytes bytes)"
        mkdir -p "$(dirname "$dest")"
        # A scoped acquisition may also use GitHub release assets. The HF
        # credential belongs only on requests to the exact Hugging Face host.
        request_auth=()
        case "$url" in
          https://huggingface.co/*) request_auth=("''${auth[@]}") ;;
        esac
        # Keep partial bytes across CDN disconnects and explicit retries. HTTP/1.1
        # avoids the HTTP/2 stream resets seen during large GGUF acquisitions.
        if ! curl --http1.1 -fL --retry 3 --retry-all-errors --retry-delay 10 \
          --continue-at - "''${request_auth[@]}" -o "$dest.part" "$url"; then
          echo "library-fetch: DOWNLOAD FAILED: $url" >&2
          fail=1
          continue
        fi
        actual="$(sha256sum "$dest.part" | cut -d' ' -f1)"
        if [ "$actual" != "$oid" ]; then
          echo "library-fetch: HASH MISMATCH for $id/$name (want $oid got $actual)" >&2
          rm -f "$dest.part"
          fail=1
          continue
        fi
        chmod 0644 "$dest.part"
        chown tom:users "$dest.part"
        mv -f "$dest.part" "$dest"
      done < <(jq -r '.[] | .id as $id | .files[] | [$id, .name, (.bytes|tostring), .oid, .url] | @tsv' "$manifest")
      exit "$fail"
    '';
  };
in
{
  options.myNas.models.enable = lib.mkEnableOption "the model Library subvolume: weights (forever collection) + cache (static binary cache)";

  config = lib.mkIf cfg.enable {
    system.build.library-fetch = fetchScript;
    assertions = [
      {
        assertion = config.myNas.storage.enable;
        message = "myNas.models requires the verified myNas.storage mount";
      }
    ];

    systemd.tmpfiles.rules = [
      # 'z' for the subvolume root (adjust-only — a 'd' would manufacture a
      # plain compressed directory if the migration step were skipped, which
      # is the whole failure this gate exists to prevent), 'd' for the plain
      # directories inside it. Same doctrine as storage.nix. weights/ is
      # 0755: the worker reads it over the root-squashed ro export below.
      "z ${modelsRoot} 0755 tom users -"
      "d ${modelsRoot}/weights 0755 tom users -"
    ];

    # fsid=6, continuing storage.nix's explicit-per-subvolume export list. A
    # subvolume with no entry is invisible to NFSv4 clients (that is how
    # .snapshots and backups stay contained); this one is exported ON PURPOSE:
    # read-only and root-squashed for both compute hosts. Archive/restore
    # procedures now run on the NAS; compute's
    # explicit local-models-borrow transactions read weights from here (mounted
    # at /mnt/library, hosts/worker/default.nix). The ACL still names hosts, per
    # the storage.nix doctrine; the nftables admission below is its twin.
    # NB the worker line carries fsid=0: NFSv4 clients resolve mount paths
    # against THEIR OWN pseudo-root. Until 2026-09-25 the worker had no entry
    # on the storage-root export, so the models tree WAS its pseudo-root
    # (fsid=0 here) and it mounted `nas:/` (found live at first worker deploy:
    # "nas:/models failed: No such file or directory"). storage.nix now admits
    # the worker read-only on the storage root (its fsid=0) and on documents,
    # for the academic-drain corpus, so this line is fsid=6 for both clients
    # and the worker mounts `nas:/models` (hosts/worker/default.nix).
    # The worker's half follows its registry row: none while it is dormant.
    services.nfs.server.exports = ''
      ${modelsRoot} 10.42.0.2(ro,sync,fsid=6,no_subtree_check,root_squash)${lib.optionalString (config.myFleet.active "strix-worker") " 10.42.0.5(ro,sync,fsid=6,no_subtree_check,root_squash)"}
    '';
    networking.firewall.extraInputRules = "";

    # ── library-fetch: the ONLY thing that ever talks to Hugging Face ───────
    # Converges weights/ toward the full catalog manifest: present + right
    # size → untouched; missing → download once, sha256-verify (the catalog's
    # git-lfs oid IS the sha256), land atomically. Never deletes. On demand
    # only (`systemctl start library-fetch`), independently of every device
    # activation.
    systemd.services.library-fetch = {
      description = "Download missing catalog model weights from Hugging Face into the Library";
      after = [ "network-online.target" ];
      wants = [ "network-online.target" ];
      unitConfig.RequiresMountsFor = [ modelsRoot ];
      serviceConfig = {
        Type = "oneshot";
        ExecStart = lib.getExe fetchScript;
        # Big-model nights are long; a hung fetch becomes a failure, not a
        # zombie.
        TimeoutStartSec = "12h";
        Nice = 10;
        IOSchedulingClass = "idle";
      };
    };
    # No timer (Tom, 2026-09-30): the nightly re-stat spun the HDD for nothing.
    # Run it on demand when a catalogue row changes.
  };
}
