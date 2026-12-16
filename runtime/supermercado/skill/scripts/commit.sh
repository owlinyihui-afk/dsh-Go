#!/usr/bin/env bash
# 一步提交：算价已在 JSON 里 → 出卡 + 三方对账 + 入库（不抓图）
# 用法：bash scripts/commit.sh 单据/<单号>.json [输出目录]
set -euo pipefail
SH=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
J="${1:?用法: commit.sh 单据/<单号>.json [输出目录]}"
OUT="${2:-${SUPER_OUTPUT:-/sdcard/超市}}"
T0=$(date +%s.%N)
bash "$SH/run.sh" "$J" "$OUT"
T1=$(date +%s.%N)
python3 -c "print(f'COMMIT_SECONDS={$T1-$T0:.1f}')"
