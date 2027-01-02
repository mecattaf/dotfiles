{ pkgs, self }:
let
  dsh = self.nixosConfigurations.nas.pkgs.dsh;
  base = {
    inherit (dsh) localProviders cloudProviders defaultRoute;
    disabled = dsh.disabledIds;
    runner = "${dsh.runner}/bin/dsh-bwrap";
  };
in
{
  dsh-mnemon = import ../tests/dsh-mnemon {
    inherit pkgs dsh;
  };

  dsh-config =
    let
      expect = pkgs.writeText "dsh-config-expect.json" (builtins.toJSON base);
      expectRoute =
        name:
        pkgs.writeText "dsh-config-expect-${name}.json" (
          builtins.toJSON (
            base
            // {
              defaultRoute = dsh.routes.${name};
              acpRoute = dsh.defaultRoute;
            }
          )
        );
      expectPro = expectRoute "gemini-pro";
      batch2Routes = [
        "groq"
        "groq-oss"
        "mistral"
        "codestral"
        "cohere"
        "nvidia"
        "nvidia-deepseek"
        "cloudflare"
        "cloudflare-deepseek"
        "huggingface"
        "cerebras"
        "cerebras-oss"
        "vercel"
        "subq"
      ];
      batch2Dumps = pkgs.lib.concatMapStringsSep "\n" (
        name: "EXPECT=${expectRoute name} DSH_ROUTE=${name} dump route-${name} headless --dump-config"
      ) batch2Routes;
    in
    pkgs.runCommand "dsh-config"
      {
        nativeBuildInputs = [ (pkgs.python3.withPackages (ps: [ ps.pyyaml ])) ];
      }
      ''
        set -euo pipefail
        build="$TMPDIR"
        export HOME="$build/home" DSH_HOME="$build/dsh-home" TMPDIR="$build/tmp"
        export PYTHONDONTWRITEBYTECODE=1
        mkdir -p "$HOME" "$build/cwd" "$TMPDIR" "$build/homes/tom"
        mkdir -m 700 "$DSH_HOME"
        cd "$build/cwd"
        dsh=${dsh}/bin/dsh

        test "$($dsh --version)" = ${dsh.unwrapped.version}

        dump() {
          name="$1"
          shift
          "$dsh" "$@" > "$TMPDIR/$name.yml" 2> "$TMPDIR/$name.err"
          if [ -s "$TMPDIR/$name.err" ]; then
            echo "dsh $*: stderr not empty:" >&2
            cat "$TMPDIR/$name.err" >&2
            exit 1
          fi
          python3 -I ${../tests/dsh-config/check_dump.py} "$TMPDIR/$name.yml" "''${EXPECT:-${expect}}"
        }
        dump headless headless --dump-config
        dump headless-flag --profile headless --dump-config
        dump sdk sdk --dump-config
        dump acp acp --dump-config
        EXPECT=${expectPro} DSH_ROUTE=gemini-pro dump route-pro headless --dump-config
        EXPECT=${expectPro} DSH_ROUTE=gemini-pro dump route-pro-acp acp --dump-config
        DSH_ROUTE=gemini DSH_KEY_SLOT=3 dump route-slot headless --dump-config
        ${batch2Dumps}
        EXPECT=${expectRoute "gufo"} DSH_ROUTE=gufo dump route-gufo headless --dump-config
        EXPECT=${expectRoute "cohere"} DSH_ROUTE=cohere DSH_KEY_SLOT=5 dump route-cohere-slot5 headless --dump-config

        refused() {
          set +e
          "$@" > /dev/null 2> "$TMPDIR/refused.err"
          code=$?
          set -e
          if [ "$code" != 2 ] || ! grep -q 'refused by the fleet wrapper' "$TMPDIR/refused.err"; then
            echo "expected a refusal (exit 2), got $code from: $*" >&2
            cat "$TMPDIR/refused.err" >&2
            exit 1
          fi
        }
        refused "$dsh" web --help
        refused "$dsh" --profile=web --help
        refused "$dsh" sdk-minimal --help
        refused "$dsh" headless --from-default-profile web --dump-config
        refused "$dsh" plugin --profile headless add left-pad
        refused "$dsh" --profile= headless --dump-config
        refused "$dsh" --profile "" headless --dump-config
        refused "$dsh" "" web --help
        refused "$dsh" --dump-config
        refused env DSH_HOME="$TMPDIR/dsh-home" "$dsh" headless --dump-config
        refused env DSH_HOME=/tmp/dsh-home "$dsh" headless --dump-config
        refused env DSH_PERMISSION_MODE=danger-full-access "$dsh" headless --dump-config
        refused env DSH_KEY_SLOT=0 "$dsh" headless --dump-config
        refused env DSH_KEY_SLOT=-1 "$dsh" headless --dump-config
        refused env DSH_KEY_SLOT=two "$dsh" headless --dump-config
        refused env DSH_ROUTE=nope "$dsh" headless --dump-config
        refused env DSH_ROUTE=qwen-token-plan "$dsh" headless --dump-config
        refused env DSH_ROUTE=cloudflare-workers-ai "$dsh" headless --dump-config
        refused env DSH_ROUTE=google "$dsh" headless --dump-config
        refused env DSH_ROUTE=hf "$dsh" headless --dump-config
        refused env DSH_ROUTE=vercel-ai-gateway "$dsh" headless --dump-config
        refused env DSH_ROUTE=grok "$dsh" headless --dump-config
        refused env DSH_ROUTE=groq "$dsh" mnemon --dump-config
        (cd "$HOME" && refused "$dsh" headless --dump-config)
        (cd "$DSH_HOME" && refused "$dsh" headless --dump-config)
        (cd "$build" && refused "$dsh" headless --dump-config)
        (cd / && refused "$dsh" headless --dump-config)
        (cd "$build/homes" && HOME="$build/homes/tom" refused "$dsh" headless --dump-config)

        test ! -e "$DSH_HOME/.anonymous-user-id"
        touch "$out"
      '';

  dsh-plugins =
    let
      plugins = dsh.plugins;
      retiredRows = [
        "herdr-guard"
        "dsh-herdr-toolkit"
        "jev"
      ];
      expectHeadless = pkgs.writeText "dsh-plugins-headless.json" (
        builtins.toJSON (
          base
          // {
            absent = retiredRows ++ [
              "stderr-log"
              "agency-kitty-native"
            ];
          }
        )
      );
      expectNative = pkgs.writeText "dsh-plugins-native.json" (
        builtins.toJSON (
          base
          // {
            rows.agency-kitty-native.command = "${self.nixosConfigurations.nas.pkgs.agency-kitty}/bin/agency-kitty";
            present = [
              "stderr-log"
              "agency-kitty-native"
            ];
            absent = retiredRows ++ [
              "mnemon"
            ];
          }
        )
      );
      expectHy = pkgs.writeText "dsh-plugins-hy.json" (
        builtins.toJSON (
          base
          // {
            defaultRoute = dsh.routes.gufo;
            present = [
              "dsh-tui"
              "preset-standard"
            ];
            absent = retiredRows ++ [
              "mnemon"
              "headless-runner"
            ];
          }
        )
      );
      semver = "${dsh.unwrapped}/lib/node_modules/@deepseek-ai/dsh/node_modules/semver";
    in
    pkgs.runCommand "dsh-plugins"
      {
        nativeBuildInputs = [
          (pkgs.python3.withPackages (ps: [ ps.pyyaml ]))
          pkgs.nodejs
        ];
      }
      ''
        set -euo pipefail
        : ${plugins.stderr-log}

        j=${plugins.jevcore}
        node -e '
          const [pkg, semver, dsh] = process.argv.slice(1)
          const m = require(pkg)
          if (m.version !== "0.4.5") throw new Error("not 0.4.5")
          if (!require(semver).satisfies(dsh, m.engines.dsh, { includePrerelease: true }))
            throw new Error("engines.dsh " + m.engines.dsh + " refuses " + dsh)
        ' "$j/package.json" ${semver} ${dsh.unwrapped.version}
        test -f "$j/lib/index.js"
        test -f "$j/skills/typesafe-ai-dsh/SKILL.md"
        test -f "$j/node_modules/jevcore/lib/index.js"
        test ! -e "$j/node_modules/@typesafe-ai"

        u=${dsh.unwrapped}/lib/node_modules
        test ! -e "$u/@mecattaf"
        test ! -e "$u/@deepseek-ai/dsh/node_modules/@mecattaf"
        if grep -rnE 'fetch\(|node:https?' "$j/lib" "$j/node_modules/jevcore/lib"; then
          echo "jevcore: a network call in the built JS" >&2
          exit 1
        fi

        build="$TMPDIR"
        export HOME="$build/home" DSH_HOME="$build/dsh-home" TMPDIR="$build/tmp"
        export PYTHONDONTWRITEBYTECODE=1
        unset QWEN_TOKEN_PLAN_API_KEY GEMINI_API_KEY
        mkdir -p "$HOME" "$build/cwd" "$TMPDIR"
        mkdir -m 700 "$DSH_HOME"
        cd "$build/cwd"
        dsh=${dsh}/bin/dsh
        if grep -qF qwencloud-token "$dsh" || grep -qF /run/agenix "$dsh"; then
          echo "dsh-plugins: the check's wrapper reads a key file" >&2
          exit 1
        fi

        dump() {
          name="$1" expect="$2"
          shift 2
          "$dsh" "$@" > "$TMPDIR/$name.yml" 2> "$TMPDIR/$name.err"
          # The chat's patch also names rows that only older dsh versions have.
          sed -i '/^dsh: \[@deepseek-harness-tui\/dsh-tui\] patch: entry "[a-z-]*" not found$/d' "$TMPDIR/$name.err"
          if [ -s "$TMPDIR/$name.err" ]; then
            echo "dsh $*: stderr not empty:" >&2
            cat "$TMPDIR/$name.err" >&2
            exit 1
          fi
          python3 -I ${../tests/dsh-config/check_dump.py} "$TMPDIR/$name.yml" "$expect"
        }
        dump headless ${expectHeadless} headless --dump-config
        dump hy ${expectHy} hy --dump-config
        test "$(readlink "$DSH_HOME/profiles/hy/node_modules/@deepseek-harness-tui/dsh-tui")" = ${plugins.tui}
        dump native ${expectNative} native --dump-config
        dump native-flag ${expectNative} --profile native --dump-config

        rc=0
        "$dsh" herdr --dump-config > "$TMPDIR/herdr.out" 2> "$TMPDIR/herdr.err" || rc=$?
        test "$rc" = 2
        grep -qF "profile 'herdr' is not one of" "$TMPDIR/herdr.err"
        test ! -e "$DSH_HOME/profiles/herdr"

        n="$DSH_HOME/profiles/native"
        test "$(stat -c %a "$n/package.json")" = 600
        test "$(readlink "$n/node_modules/@agency/kitty-native")" = ${plugins.kitty-native}
        test "$(readlink "$n/node_modules/@mecattaf/stderr-log")" = ${plugins.stderr-log}
        test ! -e "$n/node_modules/@dsh-external"
        test ! -e "$n/node_modules/@mecattaf/herdr-guard"
        test ! -e "$n/node_modules/jevcore-dsh"
        test ! -e "$n/node_modules/@jiesou"
        test ! -e "$DSH_HOME/profiles/headless/node_modules"
        ln -s ${plugins.jevcore} "$n/node_modules/dropped-plugin"
        echo '[]' > "$n/cordis.patch.yml"
        dump native-again ${expectNative} --profile native --dump-config
        test ! -e "$n/node_modules/dropped-plugin"
        test "$(cat "$n/cordis.patch.yml")" = '[]'
        test -z "$(find "$n" -maxdepth 1 -name '.sync.*')"
        touch "$out"
      '';
}
