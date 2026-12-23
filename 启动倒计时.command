#!/bin/bash
set -e

cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"

echo "============================================"
echo "  PPT 倒计时小卡片 (macOS 版) 正在启动..."
echo "============================================"

if ! command -v uv >/dev/null 2>&1; then
    echo "未检测到 uv，正在自动安装 uv（仅首次需要，约十几秒）..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
fi

echo "正在检查运行环境并启动程序（首次运行会自动下载依赖）..."
uv run --python 3.12 python main.py