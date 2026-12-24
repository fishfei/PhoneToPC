#!/usr/bin/env bash
set -e
cd "$(dirname "$0")/.."
echo "=== PhoneToPC macOS 打包 ==="
python3 -c "import sys; assert sys.version_info >= (3,9), '需要 Python 3.9+'"
if [ ! -d ".venv" ]; then
  python3 -m venv .venv
fi
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements-build.txt
python scripts/build.py
echo "=== 完成，产物在 releases/PhoneToPC.app 与 releases/PhoneToPC-macOS.dmg ==="
