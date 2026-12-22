{
  lib,
  writeText,
  unwrapped,
  config,
  sessions,
  nixProfiles,
  allowed,
  keyFiles,
}:
let
  manifest =
    name: p:
    writeText "dsh-profile-${name}.json" (
      builtins.toJSON {
        name = "dsh-profile-${name}";
        private = true;
        dependencies = lib.mapAttrs (_: drv: drv.version) p.packages;
        dsh.profile.bundles = p.bundles;
      }
    );
  # One `case` arm per Nix-declared profile, indented for the wrapper text.
  nixProfileCase = lib.concatMapStringsSep "\n  " (
    name:
    let
      p = nixProfiles.${name};
    in
    lib.concatStringsSep "\n  " (
      [
        "${name})"
        "  overlays+=(--patch ${p.patch})"
      ]
      ++ lib.mapAttrsToList (k: v: "  export ${k}=${lib.escapeShellArg v}") p.env
      ++ [
        "  sync_profile ${name} ${manifest name p} ${
            lib.escapeShellArgs (lib.mapAttrsToList (pkg: drv: "${pkg}=${drv}") p.packages)
          }"
        "  ;;"
      ]
    )
  ) (lib.attrNames nixProfiles);

  profileCase = lib.concatStringsSep " | " allowed;
  # One `case` arm per route overlay, indented for the wrapper text.
  routeCase = lib.concatStringsSep "\n        " (
    lib.mapAttrsToList (name: patch: "${name}) overlays+=(--patch ${patch}) ;;") config.routeOverlays
  );
  # One slot read per key list, indented for the wrapper text. The paths are
  # on the wrapper's command lines, never a value.
  pickKeys = lib.concatStringsSep "\n      " (
    lib.concatLists (
      lib.mapAttrsToList (var: files: [
        "pick_key ${var} \"$slot\" ${lib.escapeShellArgs files}"
        "if [ -n \"$picked\" ]; then export ${var}=\"$picked\"; fi"
      ]) keyFiles
    )
  );
in
''
  # Bash imports xtrace from an exported SHELLOPTS; the key read below must
  # never be traced.
  { set +o xtrace; } 2>/dev/null
  unset DEEPSEEK_API_KEY DEEPSEEK_BASE_URL DEEPSEEK_SEARCH_BASE_URL
  # Public dummy bearer for the keyless Gufo server, never an agenix secret.
  export GUFO_API_KEY=local-no-auth
  export DSH_TELEMETRY_DISABLED=1
  # Never inherit the provider keys from the caller's environment: a slot
  # file below is the only source. CLOUDFLARE_API_TOKEN is the full-scope
  # operator token every NAS login shell exports (modules/secrets.nix);
  # CLOUDFLARE_API_KEY is pi-ai's own ambient name for the same provider.
  unset GEMINI_API_KEY OPENCODE_ZEN_FREE_API_KEY OPENCODE_API_KEY
  unset GROQ_API_KEY MISTRAL_API_KEY COHERE_API_KEY NVIDIA_API_KEY
  unset CLOUDFLARE_WORKERS_AI_TOKEN CLOUDFLARE_API_TOKEN CLOUDFLARE_API_KEY CLOUDFLARE_ACCOUNT_ID
  unset HF_TOKEN HUGGING_FACE_HUB_TOKEN
  unset CEREBRAS_API_KEY AI_GATEWAY_API_KEY XAI_API_KEY GROK_API_KEY

  refuse() {
    echo "dsh: $*; refused by the fleet wrapper" >&2
    exit 2
  }

  # No runtime plugin installs: the hand-run profiles' plugins come from
  # Nix only (programs.dsh.plugins). The one allowed form, `dsh plugin
  # --profile master add|remove`, targeted the floor's master profile,
  # which was retired with dshd on 2026-11-26.
  if [ "''${1-}" = plugin ]; then
    refuse "dsh plugin is not offered by the fleet wrapper (the master profile was retired on 2026-11-26)"
  fi
  # dsh would read an empty first word as `--profile ""`, and the no-profile
  # branch below would boot it unwrapped.
  if [ "$#" -gt 0 ] && [ -z "''${1//[[:space:]]/}" ]; then
    refuse "an empty first argument"
  fi

  # The launcher reads its own options up to the first token it does not
  # know; a bare first word is shorthand for --profile <word>.
  profile=""
  have_profile=0
  from_default=""
  dump_default=0
  dumping=0
  launcher=()
  if [ "$#" -gt 0 ] && [ "''${1:0:1}" != - ]; then
    profile="$1"
    have_profile=1
    shift
  fi
  while [ "$#" -gt 0 ]; do
    case "$1" in
      --profile)
        if [ "$have_profile" = 1 ] || [ "$#" -lt 2 ]; then break; fi
        profile="$2"
        have_profile=1
        shift 2
        ;;
      --profile=*)
        if [ "$have_profile" = 1 ]; then break; fi
        profile="''${1#--profile=}"
        have_profile=1
        shift
        ;;
      --patch | --from-default-profile)
        if [ "$#" -lt 2 ]; then break; fi
        if [ "$1" = --from-default-profile ]; then from_default="$2"; fi
        launcher+=("$1" "$2")
        shift 2
        ;;
      --patch=* | --from-default-profile=*)
        case "$1" in --from-default-profile=*) from_default="''${1#*=}" ;; esac
        launcher+=("$1")
        shift
        ;;
      --dump-default-config)
        dump_default=1
        dumping=1
        launcher+=("$1")
        shift
        ;;
      --dump-config | --dump-config-schema)
        dumping=1
        launcher+=("$1")
        shift
        ;;
      *) break ;;
    esac
  done

  # No profile: only a lone --version or --help reaches dsh unwrapped.
  # Anything else would let dsh pick the profile itself, past every check.
  if [ "$have_profile" = 0 ]; then
    if [ "''${#launcher[@]}" = 0 ] && [ "$#" = 1 ]; then
      case "$1" in
        -V | --version | -h | --help) exec ${unwrapped}/bin/dsh "$1" ;;
      esac
    fi
    refuse "no profile given (dsh <profile> ..., or a lone --version/--help)"
  fi
  if [ -z "''${profile//[[:space:]]/}" ]; then
    refuse "an empty profile name"
  fi

  case "$profile" in
    ${profileCase}) ;;
    *) refuse "profile '$profile' is not one of: ${lib.concatStringsSep ", " allowed}" ;;
  esac
  if [ -n "$from_default" ]; then
    case "$from_default" in
      ${profileCase}) ;;
      *) refuse "--from-default-profile '$from_default' is not one of: ${lib.concatStringsSep ", " allowed}" ;;
    esac
  fi
  if [ "''${DSH_PERMISSION_MODE-}" = danger-full-access ]; then
    refuse "DSH_PERMISSION_MODE=danger-full-access"
  fi

  # dsh treats a blank DSH_HOME as unset.
  dsh_home="''${DSH_HOME-}"
  if [ -z "''${dsh_home//[[:space:]]/}" ]; then dsh_home="$HOME/.dsh"; fi
  dsh_home="$(realpath -m -- "$dsh_home")"
  # dsh's in-process write and edit tools may write /tmp and os.tmpdir()
  # outside any sandbox, and a patch file under DSH_HOME is code.
  # Prefixes end in exactly one slash, so `/` itself matches everything
  # (bash never matches a quoted empty expansion followed by `/*`).
  for t in /tmp "''${TMPDIR:-/tmp}"; do
    t="$(realpath -m -- "$t")"
    case "$dsh_home/" in
      "''${t%/}/"*) refuse "DSH_HOME ($dsh_home) is under $t, which dsh's write tool can reach" ;;
    esac
  done
  here="$(pwd -P)"
  here_dir="''${here%/}/"
  home="$(realpath -m -- "$HOME")"
  case "$home/" in
    "$here_dir"*) refuse "the working directory $here is \$HOME or contains it, which would make it the writable workspace" ;;
  esac
  case "$dsh_home/" in
    "$here_dir"*) refuse "the working directory $here contains DSH_HOME ($dsh_home)" ;;
  esac
  case "$here/" in
    "$dsh_home"/*) refuse "the working directory $here is inside DSH_HOME ($dsh_home)" ;;
  esac
  # dsh-bwrap masks this too; DSH_* names never reach it.
  export DSHWRAP_HOME="$dsh_home"

  # A Nix-declared profile's manifest and plugin links, rewritten in place
  # (temp name, then rename) so a concurrent boot never reads half of one.
  # Temp links are staged in a per-process directory beside node_modules
  # (same filesystem, so the rename stays atomic), where no other boot's
  # sweep of undeclared store links can delete them mid-rename.
  sync_profile() {
    local dir="$dsh_home/profiles/$1" manifest="$2" pair name link i=0
    shift 2
    if [ ! -d "$dsh_home" ]; then (umask 077 && mkdir -p -- "$dsh_home"); fi
    mkdir -p -- "$dir/node_modules"
    install -m 0600 -- "$manifest" "$dir/package.json.$$"
    mv -f -- "$dir/package.json.$$" "$dir/package.json"
    local stage="$dir/.sync.$$" keep=" "
    rm -rf -- "$stage"
    mkdir -- "$stage"
    for pair in "$@"; do
      name="''${pair%%=*}"
      link="$dir/node_modules/$name"
      mkdir -p -- "$(dirname -- "$link")"
      i=$((i + 1))
      ln -sfn -- "''${pair#*=}" "$stage/$i"
      mv -fT -- "$stage/$i" "$link"
      keep+="$link "
    done
    rmdir -- "$stage"
    while IFS= read -r -d "" link; do
      case "$keep" in *" $link "*) ;; *) rm -f -- "$link" ;; esac
    done < <(find "$dir/node_modules" -mindepth 1 -maxdepth 2 -type l -lname '${builtins.storeDir}/*' -print0)
  }

  overlays=(--patch ${config.policy} --patch ${sessions})
  case "$profile" in
    acp) overlays+=(--patch ${config.acp}) ;;
    ${nixProfileCase}
  esac
  # Per-run route: DSH_ROUTE=<name> adds a Nix-built one-row overlay AFTER
  # the profile's layers (a caller's --patch still comes after it).
  route="''${DSH_ROUTE-}"
  if [ -n "$route" ]; then
    case "$profile" in
      headless | sdk | acp | zen | native) ;;
      *) refuse "DSH_ROUTE applies only to the headless, sdk, acp, zen and native profiles" ;;
    esac
    case "$route" in
      ${routeCase}
      *) refuse "DSH_ROUTE '$route' is not one of: ${lib.concatStringsSep ", " (lib.attrNames config.routeOverlays)}" ;;
    esac
  fi
  # --dump-default-config prints the bundle layers only and takes no --patch.
  if [ "$dump_default" = 1 ]; then overlays=(); fi
  # The key slot is validated for every run, read only for a real one.
  slot="''${DSH_KEY_SLOT-1}"
  case "$slot" in
    "" | *[!0-9]* | 0) refuse "DSH_KEY_SLOT must be a positive integer (got '$slot')" ;;
  esac

  : "$dumping"
  unset QWEN_TOKEN_PLAN_API_KEY
''
+ lib.optionalString (keyFiles != { }) ''

  # Not for config dumps, which make no request. Never traced.
  { set +o xtrace; } 2>/dev/null
  # pick_key VAR SLOT FILE...: sets `picked` to the SLOT-th file's contents,
  # or leaves it empty (then VAR stays unset: a keyed route fails
  # MISSING_CREDENTIAL, Zen goes anonymous). Prints no value.
  pick_key() {
    local var="$1" n="$2" file
    shift 2
    picked=""
    if [ "$n" -gt "$#" ]; then
      echo "dsh: DSH_KEY_SLOT=$n but $var has only $# key file(s); no key exported" >&2
      return 0
    fi
    file="''${!n}"
    if [ -n "$file" ] && [ -r "$file" ]; then picked="$(< "$file")"; fi
  }
  picked=""
  if [ "$dumping" = 0 ]; then
    ${pickKeys}
  fi
  unset picked
''
+ ''

  exec ${unwrapped}/bin/dsh --profile "$profile" "''${overlays[@]}" "''${launcher[@]}" "$@"
''
