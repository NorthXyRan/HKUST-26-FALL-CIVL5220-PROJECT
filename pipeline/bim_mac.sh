#!/bin/bash
# Use the local Mac environment that produced the course plans.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
base="${BIM_WORK:-$HOME/Documents/Codex/2026-10-27/with-a-crawling-code-we-extracted-2/work}"
if [[ -z "${BIM_WORK:-}" && -d "$here/../_local/bim/bim_deps" ]]; then
    base="$(cd "$here/../_local/bim" && pwd)"
fi
python="${BIM_PYTHON:-$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3}"
export PYTHONPATH="$base/bim_deps:$base/shaw_export/tools/rvt-sheets:$base/shaw_export/deps:$base/shaw_export/svg_deps"
export RVT_READER_DIR="$base/shaw_export/tools/rvt-reader"
export DYLD_FALLBACK_LIBRARY_PATH="/opt/homebrew/lib:/usr/lib"
exec "$python" -Bu "$here/bim_to_pdfs.py" "$@"
