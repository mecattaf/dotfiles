{ pkgs }:
{
  npu =
    let
      python = pkgs.python3.withPackages (
        ps: with ps; [
          openvino
          openvino-genai
          openvino-tokenizers
          numpy
          onnx
          onnxruntime
          onnxscript # torch.onnx.export
          torch
          torchaudio
          transformers
          soundfile
        ]
      );
      entryPoint =
        name: module:
        pkgs.writeShellScriptBin name ''
          exec ${python}/bin/python -P -c 'import sys; from ${module} import main; sys.argv[0] = "${name}"; sys.exit(main())' "$@"
        '';
    in
    pkgs.mkShell {
      packages = [
        python
        (entryPoint "ovc" "openvino.tools.ovc.main")
        (entryPoint "benchmark_app" "openvino.tools.benchmark.main")
        pkgs.openvino.out # ov-compile_tool, ov-protopipe, ov-single-image-test
        pkgs.intel-npu-driver.validation # npu-umd-test, npu-kmd-test
        (pkgs.callPackage ../pkgs/npu-check { })
      ];
      shellHook = ''
        export LD_LIBRARY_PATH=${pkgs.intel-npu-driver}/lib''${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}
      '';
    };

  # Keep wheel libraries separate. UV_PYTHON would redirect uv pip to the store.
  npu-wheels = pkgs.mkShell {
    packages = [
      pkgs.python313
      pkgs.uv
    ];
    env = {
      UV_NO_MANAGED_PYTHON = "1";
      UV_TORCH_BACKEND = "cpu";
      # The wheels count a missing consent file as consent (#952).
      OPENVINO_TELEMETRY_OPTOUT = "1";
    };
    shellHook = ''
      export LD_LIBRARY_PATH=${
        pkgs.lib.makeLibraryPath [
          pkgs.stdenv.cc.cc.lib
          pkgs.zlib
          pkgs.level-zero
          pkgs.ocl-icd
          pkgs.intel-npu-driver
        ]
      }''${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}
    '';
  };
}
