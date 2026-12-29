#!/usr/bin/env bash
# Bootstrap TNS Surveillance on a fresh Linux host (Ubuntu/Debian).
# Run from the repository root:  bash scripts/setup-linux.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# Checks the project documents before every commit
if [[ -e .git ]] && command -v git >/dev/null 2>&1; then
  git config core.hooksPath .githooks
  chmod +x .githooks/pre-commit
fi

PY="${PYTHON:-python3.12}"
if ! command -v "$PY" >/dev/null 2>&1; then
  PY=python3
fi

echo "==> Using Python: $($PY --version 2>&1)"

if [[ ! -d .venv ]]; then
  echo "==> Creating .venv"
  "$PY" -m venv .venv
fi

# shellcheck disable=SC1091
source .venv/bin/activate
python -m pip install --upgrade pip wheel
python -m pip install -r viseron/requirements.txt
python -m pip install -r viseron/requirements_native.txt

echo "==> Downloading the free AI models (280 MB, once)"
python scripts/fetch_ai_models.py || echo "Some are missing. Run this script again later."

GO2RTC_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/tns/bin"
GO2RTC_BIN="$GO2RTC_DIR/go2rtc"
if [[ ! -x "$GO2RTC_BIN" ]]; then
  ARCH="$(uname -m)"
  case "$ARCH" in
    aarch64|arm64) GO2RTC_ASSET="go2rtc_linux_arm64" ;;
    *) GO2RTC_ASSET="go2rtc_linux_amd64" ;;
  esac
  echo "==> Downloading $GO2RTC_ASSET → $GO2RTC_BIN"
  mkdir -p "$GO2RTC_DIR"
  curl -fsSL "https://github.com/AlexxIT/go2rtc/releases/latest/download/${GO2RTC_ASSET}" \
    -o "$GO2RTC_BIN"
  chmod +x "$GO2RTC_BIN"
else
  echo "==> go2rtc already present at $GO2RTC_BIN"
fi

if command -v npm >/dev/null 2>&1; then
  echo "==> Building frontend"
  (cd viseron/frontend && npm ci && npm run build)
else
  echo "!! npm not found — install Node.js 20/22 LTS, then:"
  echo "   cd viseron/frontend && npm ci && npm run build"
fi

cat <<EOF

Setup complete.

Host packages (if not already installed):
  sudo apt install -y ffmpeg postgresql-16 python3.12-venv libgl1 xdg-utils zenity

Next steps:
  1. npm run dev
  2. Open http://localhost:8888
  3. Add cameras/NVRs and choose a recording folder in Settings → Recording & Storage
     (do not copy another machine's config.yaml)

Config:  ~/.config/tns
Data:    ~/.local/share/tns
Ports:   UI 8888 | go2rtc 1984 / 8554 | managed Postgres 55432

See .gsd/LINUX_GUIDE.md for full details.
EOF
