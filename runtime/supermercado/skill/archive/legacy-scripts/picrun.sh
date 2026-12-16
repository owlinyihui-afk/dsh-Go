#!/usr/bin/env bash
# 自动补图：扫全部单据 → 只补缺图行 → 出清单，不动已出的卡
# 用法：bash scripts/picrun.sh [--limit N]
set -uo pipefail
SH=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
ROOT=$(dirname "$SH")
cd "$ROOT" || exit 1
OUTDIR=/sdcard/超市
mkdir -p "$OUTDIR"
echo "== $(date '+%F %T') 自动补图开始 =="
python3 "$SH/pending.py" --md "$OUTDIR/待补图清单.md" --json "$ROOT/data/pending_imgs.json"
LIMIT=""
[ "${1:-}" = "--limit" ] && LIMIT="--limit $2"
python3 - "$ROOT/data/pending_imgs.json" <<'PY'
import json,sys
rows=json.load(open(sys.argv[1],encoding="utf-8"))
seen=[]
for r in rows:
    if r["record"] not in seen: seen.append(r["record"])
print("\n".join(seen))
PY
for rec in $(python3 - "$ROOT/data/pending_imgs.json" <<'PY'
import json,sys
rows=json.load(open(sys.argv[1],encoding="utf-8"))
seen=[]
for r in rows:
    if r["record"] not in seen: seen.append(r["record"])
print(" ".join(seen))
PY
); do
  echo "-- $rec"
  python3 "$SH/autoimg.py" "$rec" $LIMIT || echo "! $rec 补图失败（继续）"
done
python3 "$SH/pending.py" --md "$OUTDIR/待补图清单.md" --json "$ROOT/data/pending_imgs.json" | head -1
echo "== $(date '+%F %T') 结束 =="
