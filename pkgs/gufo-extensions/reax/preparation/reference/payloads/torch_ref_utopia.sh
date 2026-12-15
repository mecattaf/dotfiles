#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# gpu_job.sh payload slot: bash run/payloads/torch_ref_utopia.sh <out> -> torch_ref.sh utopia
exec bash "$(dirname "$0")/torch_ref.sh" utopia "$1"
