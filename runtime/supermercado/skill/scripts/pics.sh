#!/usr/bin/env bash
# 兼容旧命令：补图只走 autoimg.py（只补缺图、不动已有图、严格校验）
set -euo pipefail
SH=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
exec python3 "$SH/autoimg.py" "$@"
