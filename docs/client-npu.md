# Zenbook Intel NPU

Tom lifted the closed-surface ruling on 2026-12-21 for one thing: the Zenbook's Intel NPU (Meteor Lake, NPU 3720), for an OpenVINO feasibility test he codes himself. Start with [the host file](../hosts/client/npu.nix). It turns on `hardware.cpu.intel.npu`, keeps the kernel on linux-firmware's NPU firmware instead of the driver's older copy, and installs `npu-check`. The kernel side (`intel_vpu`, `/dev/accel/accel0`) was already live. Check `fleet-connectivity`.

## Enter the toolchain

```sh
nix develop github:mecattaf/dotfiles#npu
```

Before the merge, name the branch: `github:mecattaf/dotfiles/<branch>#npu`. [The shell](../lib/npu-shells.nix) carries OpenVINO with its CPU, GPU and NPU plugins, the Python API, `ovc`, `benchmark_app`, `ov-compile_tool`, GenAI, ONNX, ONNX Runtime, CPU PyTorch, torchaudio, transformers and the driver's `npu-umd-test`. It puts the NPU driver on `LD_LIBRARY_PATH`, where the Level Zero loader looks first, so the shell does not wait for the host file to be active. Every package substitutes from cache.nixos.org; the laptop builds only link farms and wrapper scripts. Add `--profile ~/.local/state/npu-shell` once: the profile is a GC root, and `nix develop ~/.local/state/npu-shell` re-enters without the network.

nixpkgs has no `nncf` or `optimum-intel`. For those, enter `#npu-wheels` (uv, Python 3.13, CPU PyTorch wheels) and run `uv venv && uv pip install nncf optimum-intel openvino==2026.4.0`. Convert and quantise there. The IR files are portable: run them from `#npu`.

## Verify

Run `npu-check`; `-v` adds every NPU property. It prints one PASS or FAIL per layer: kernel driver, firmware, device node, Level Zero discovery, OpenVINO's device list, NPU properties, then [one small static model](../pkgs/npu-check/check.py) on CPU, GPU and NPU. The NPU run must raise `npu_busy_time_us`. That counter is device-wide, so run the check while nothing else uses the NPU: another job raises it too. Fix the first FAIL. Exit 1 means an NPU layer failed, exit 2 only a CPU or GPU baseline. Run it outside `runtime-test`, which hides `/dev/accel`. `npu-umd-test` exercises the driver without OpenVINO; without `--config` its `Umd.ConfigurationCheck` is expected to fail.

## Limits

- Static shapes only. On this NPU the driver's compiler builds the model, and dynamic shapes need NPU 4000 or later. Reshape before `compile_model`.
- The firmware must be as new as the compiler. `MAPPED_INFERENCE_VERSION is NOT compatible` in the driver's output means it is older. The July generation loaded build 20260505. linux-firmware 20261124 carries 20261028, the build Intel verified with this compiler, and the host file ranks it above the driver's own 20260820 copy. The running kernel read its firmware when the driver loaded, so the newer build needs a boot: follow [fleet](fleet.md) step 5.
- nixpkgs pairs driver 1.38.0 with the compiler Intel released for 1.39.1, and Intel verified neither on Linux 7.3 or 7.4. On 2026-12-22 `npu-check` passed every layer on the laptop from the staged `#npu` shell, before activation, on Linux 7.3.4 with firmware 20260505: its small model compiled in 0.13 s and ran on the NPU at a 0.80 ms median. This change ran nothing larger, and nothing on Linux 7.4 or firmware 20261028. `#npu-wheels` ran only on the coordinator: the install above completes there and nncf, optimum-intel, PyTorch and OpenVINO import on its CPU. Its wheels have not met the laptop's GPU or NPU.
- The driver caches compiled models under `~/.cache/ze_intel_npu_cache`, up to 4 GiB. `ZE_INTEL_NPU_CACHE_SIZE=0` disables it; the OpenVINO property `NPU_BYPASS_UMD_CACHING` skips it for one model.

## Out of scope

Speech input, dictation and [AirPods support](../home/pods-linux.nix) stay disabled. The XDNA2 rules on [the Strix hosts](../modules/strix-npu.nix) stand. No service, model or Gufo route is declared. Keep audio and transcripts local, and get Tom's permission before acquiring a model.
