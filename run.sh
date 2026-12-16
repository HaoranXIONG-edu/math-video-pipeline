#!/bin/sh
set -eu
video_root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
export HF_HUB_OFFLINE="${HF_HUB_OFFLINE:-1}"
export UV_OFFLINE="${UV_OFFLINE:-true}"
exec uv run --no-project --python 3.12 --with-requirements "$video_root/requirements.txt" python "$video_root/pipeline.py" "$@"
