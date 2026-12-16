#!/usr/bin/env bash
set -euo pipefail
SH=$(cd "$(dirname "$0")" && pwd)
J=${1:?缺少单据 JSON}
OUT=${2:-${SUPER_OUTPUT:-/sdcard/超市}}
NUM=$(python3 -c 'import json,sys,re;n=str(json.load(open(sys.argv[1])).get("numero") or "");assert re.fullmatch(r"[\w.-]+",n);print(n)' "$J")
mkdir -p "$OUT"
python3 "$SH/publish15.py" "$J" "$OUT" "$NUM"
if [[ ${NO_AUTOIMG:-0} != 1 ]]; then
  # 自动找图放到后台：不阻塞出卡；找到后自动写回记录并重出卡片，手动换过的图不动。
  (
    python3 "$SH/autoimg.py" "$J" --render --out "$OUT" >"/tmp/super-autoimg-${NUM}.log" 2>&1 || true
  ) &
fi
