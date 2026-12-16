#!/usr/bin/env bash
# 技能一键复检：核价器自检 + 所有有原件的单据 check 无 BAD
set -uo pipefail
SH=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$SH"
python3 scripts/reglas.py | grep -q "自检通过" && echo "REGLA_OK" || { echo "REGLA_FAIL"; exit 1; }
ok=0; bad=0; skip=0
for f in 单据/*.json; do
  case "$f" in *_factura.json|*_imgs.json) continue;; esac
  fb="${f%.json}_factura.json"
  if [ ! -f "$fb" ]; then skip=$((skip+1)); continue; fi
  if python3 scripts/check.py --factura "$fb" --record "$f" >/tmp/_selfcheck.out 2>&1; then
    ok=$((ok+1))
  else
    bad=$((bad+1)); echo "FAIL $f"; tail -3 /tmp/_selfcheck.out
  fi
done
echo "DOCS_OK=$ok DOCS_BAD=$bad NO_FACTURA=$skip"
[ "$bad" -eq 0 ]
