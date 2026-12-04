#!/usr/bin/env bash
# Linux/mac 开发用；正式目标平台为 Windows x64。
set -euo pipefail
cd "$(dirname "$0")/.."
echo "[Python 复习卡片] 创建 / 刷新 runtime/venv ..."
python3 main.py --setup-runtime
echo "完成。题目代码将在 runtime/venv 中运行。"
