#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# gpu_job.sh payload slot: bash run/payloads/torch_ref_d3_row.sh <out> -> torch_ref.sh d3-row
exec bash "$(dirname "$0")/torch_ref.sh" d3-row "$1"
