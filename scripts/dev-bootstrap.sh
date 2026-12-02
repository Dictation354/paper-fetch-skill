#!/usr/bin/env bash
# Bootstrap a repo-local development environment.
#
# Usage:
#   ./scripts/dev-bootstrap.sh              # create/update ./.venv, install deps, optionally copy a repo-local dev .env, install formula tools
#   ./scripts/dev-bootstrap.sh --no-node    # skip the Node formula fallback install
#   ./scripts/dev-bootstrap.sh --skip-env-file

set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_DIR="$REPO_DIR/.venv"
INSTALL_NODE=1
COPY_ENV_FILE=1

for arg in "$@"; do
    case "$arg" in
        --no-node) INSTALL_NODE=0 ;;
        --skip-env-file) COPY_ENV_FILE=0 ;;
        -h|--help)
            sed -n '2,7p' "$0"
            exit 0
            ;;
        *)
            echo "Unknown option: $arg" >&2
            exit 2
            ;;
    esac
done

log() { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m!!\033[0m %s\n' "$*" >&2; }
die() { printf '\033[1;31mxx\033[0m %s\n' "$*" >&2; exit 1; }

cd "$REPO_DIR"
command -v conda >/dev/null || die "conda is required"
command -v uv >/dev/null || die "uv is required"

if [ ! -e "$VENV_DIR" ]; then
    log "Creating conda environment at $VENV_DIR"
    conda create --yes --prefix "$VENV_DIR" 'python=3.14'
elif [ ! -d "$VENV_DIR/conda-meta" ]; then
    die "$VENV_DIR already exists and is not a conda environment"
fi
PYTHON_BIN="$VENV_DIR/bin/python"
if ! "$PYTHON_BIN" -c 'import sys; sys.exit(sys.version_info[:2] != (3, 14))'; then
    conda install --yes --prefix "$VENV_DIR" 'python=3.14'
fi
pin_file="$VENV_DIR/conda-meta/pinned"
if ! grep -Fxq 'python 3.14.*' "$pin_file" 2>/dev/null; then
    echo 'python 3.14.*' >> "$pin_file"
fi

log "Installing locked development and runtime dependencies"
requirements=$(mktemp)
trap 'rm -f -- "$requirements"' EXIT
uv export --frozen --extra dev --extra full --no-emit-project --format requirements-txt \
    --output-file "$requirements" > /dev/null
uv pip install --python "$PYTHON_BIN" --require-hashes -r "$requirements"
uv pip install --python "$PYTHON_BIN" --no-deps --editable '.[dev,full]'

if [ "$COPY_ENV_FILE" = "1" ] && [ -f "$REPO_DIR/.env.example" ] && [ ! -f "$REPO_DIR/.env" ]; then
    cp "$REPO_DIR/.env.example" "$REPO_DIR/.env"
    warn "Created $REPO_DIR/.env from template. This repo-local file is not auto-loaded; use it explicitly with PAPER_FETCH_ENV_FILE=$REPO_DIR/.env during development."
fi

FORMULA_ARGS=()
if [ "$INSTALL_NODE" != "1" ]; then
    FORMULA_ARGS+=(--no-node)
fi

log "Installing formula backends"
PAPER_FETCH_INSTALL_PYTHON_BIN="$PYTHON_BIN" \
PYTHON_BIN="$PYTHON_BIN" \
    bash "$REPO_DIR/install-formula-tools.sh" "${FORMULA_ARGS[@]}"

echo
echo "Bootstrap complete."
echo "Activate the repo environment with: conda activate \"$VENV_DIR\""
echo "Default runtime config lives at ~/.config/paper-fetch/.env"
echo "To use the repo-local dev file explicitly: export PAPER_FETCH_ENV_FILE=$REPO_DIR/.env"
