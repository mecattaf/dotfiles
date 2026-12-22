{ writeShellApplication, python3 }:
# One PASS/FAIL line per layer of the Intel NPU stack, from the kernel driver
# to an inference whose NPU busy time moved (docs/client-npu.md). nixpkgs
# builds OpenVINO without its samples, so there is no hello_query_device to
# call. The Level Zero loader finds the NPU driver through LD_LIBRARY_PATH or
# /run/opengl-driver/lib; the caller's environment decides which.
writeShellApplication {
  name = "npu-check";
  text = ''
    exec ${
      python3.withPackages (ps: [
        ps.numpy
        ps.openvino
      ])
    }/bin/python3 ${./check.py} "$@"
  '';
}
