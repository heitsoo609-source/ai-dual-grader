#!/bin/sh
# macOS / Linux：双击或 ./start.sh 启动（需 Python 3.9+，零第三方依赖）
cd "$(dirname "$0")" || exit 1
command -v python3 >/dev/null 2>&1 || { echo "未找到 python3，请先安装 Python 3.9+"; exit 1; }
python3 app.py
