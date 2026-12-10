#!/usr/bin/env bash
# usage: g2b-launch.sh member tag context need
M=$1; T=$2; C=$3; N=$4
case $M in d3u) P=component-d3u-q8;; utopia) P=component-utopia-q8;; karpo) P=component-karpo-reference;; esac
exec fleet-exec strix-coordinator --cwd /tmp/reax-gpu-qualification -- \
  /home/tom/.local/bin/runtime-test --allow-gpu /dev/dri/renderD128 -- \
  env PROFILE=/tmp/reax-gpu-qualification/profiles/$P.json MEMBER=$M TAG=$T CONTEXT=$C \
  bash --noprofile --norc run/gpu_job.sh g2b-smain-$M run/payloads/g2b_smain.sh 5400 $N
