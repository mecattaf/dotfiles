# GPU job kit (REAX native qualification)

`gpu_job.sh <step> <payload.sh> <max_seconds> <need_avail_GiB>` runs one payload under one
nonblocking lock acquisition, with a 1 Hz GTT/VRAM/MemAvailable sampler and a 5 s contention
watchdog (llama-swap `/running` non-empty or MemAvailable < 8 GiB -> TERM, exit 76).
Exit 75: preflight failed or lock busy, nothing ran. Output: `out/<step>-<utc>/{job.log,mem.tsv,status.json,kernel.txt}`.

Launch from NAS (stage the kit at `/tmp/reax-gpu-qualification/run/`; payload env vars are passed with `env`):

    fleet-exec strix-coordinator --cwd /tmp/reax-gpu-qualification -- \
      /home/tom/.local/bin/runtime-test --allow-gpu /dev/dri/renderD128 -- \
      env PROFILE=... REQUESTS=... bash --noprofile --norc run/gpu_job.sh <step> run/payloads/decide_jsonl.sh 3000 70

Payloads: `decide_jsonl.sh` (+ `decide_driver.py`, resumable), `serve_eval.sh` (port 18814, frozen evaluator),
`torch_ref.sh`. Tool paths (curl, jq, flock, python3) are absolute defaults overridable by env.
The lock is `/tmp/reax-gpu-qualification/gpu.lock` (created on demand). Do not rename these scripts to gpu_step.sh, xc_gstep.sh or chain-*.sh.
