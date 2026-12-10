set -euo pipefail

# Select only the runtime needed to reach argparse. The final explicit backend
# option wins, as in argparse; arguments following -- are positional data.
call_diarize_backend="${CALL_DIARIZE_ASR_BACKEND:-vibevoice}"
call_diarize_backend_value=false
for call_diarize_argument in "$@"; do
  if ${call_diarize_backend_value}; then
    call_diarize_backend="${call_diarize_argument}"
    call_diarize_backend_value=false
    continue
  fi
  case "${call_diarize_argument}" in
    --) break ;;
    --asr-backend) call_diarize_backend_value=true ;;
    --asr-backend=*) call_diarize_backend="${call_diarize_argument#--asr-backend=}" ;;
  esac
done

if [[ "${call_diarize_backend}" == gufo ]]; then
  export PYTHONNOUSERSITE=1
  export PYTHONPATH="${CALL_DIARIZE_PROJECT}"
  exec "${CALL_DIARIZE_PYTHON}" -m call_diarize.cli "$@"
fi

if [[ "${CALL_DIARIZE_GUFO_ONLY:-0}" == 1 ]]; then
  echo 'call-diarize: this package uses Gufo for both model families; the Python reference backend requires the reference package.' >&2
  exit 2
fi

if [[ -n "${XDG_STATE_HOME:-}" ]]; then
  call_diarize_state="${XDG_STATE_HOME}/call-diarize"
else
  : "${HOME:?HOME is required when XDG_STATE_HOME is unset}"
  call_diarize_state="${HOME}/.local/state/call-diarize"
fi

call_diarize_venv="${call_diarize_state}/venv"
call_diarize_marker="${call_diarize_state}/venv.environment-id"
mkdir -p "${call_diarize_state}"

call_diarize_current_marker=""
if [[ -f "${call_diarize_marker}" ]]; then
  call_diarize_current_marker="$(<"${call_diarize_marker}")"
fi

if [[ ! -x "${call_diarize_venv}/bin/python" ]] ||
   [[ "${call_diarize_current_marker}" != "${CALL_DIARIZE_ENVIRONMENT_ID}" ]]; then
  echo "call-diarize: materializing pinned Python environment in ${call_diarize_venv}" >&2
  UV_NO_PROGRESS=1 \
    UV_PROJECT_ENVIRONMENT="${call_diarize_venv}" \
    UV_PYTHON="${CALL_DIARIZE_PYTHON}" \
    uv sync \
      --project "${CALL_DIARIZE_PROJECT}" \
      --frozen \
      --offline \
      --no-install-project \
      --python "${CALL_DIARIZE_PYTHON}"
  printf '%s\n' "${CALL_DIARIZE_ENVIRONMENT_ID}" >"${call_diarize_marker}"
fi

# nix-strix-halo's ROCm wheel bundle carries an exact loader search path in
# this setup hook. It is immutable and part of the package closure.
source "${CALL_DIARIZE_TORCH_ROOT}/nix-support/setup-hook"
export CALL_DIARIZE_STATE_ROOT="${call_diarize_state}"
export HF_DATASETS_OFFLINE=1
export HF_HUB_OFFLINE=1
export PYTHONNOUSERSITE=1
export PYTHONPATH="${CALL_DIARIZE_PYTHONPATH}${PYTHONPATH:+:${PYTHONPATH}}"
export TOKENIZERS_PARALLELISM=false
export TRANSFORMERS_OFFLINE=1

exec "${call_diarize_venv}/bin/python" -m call_diarize.cli "$@"
