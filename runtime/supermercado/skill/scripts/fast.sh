#!/usr/bin/env bash
# 快通道：单据图 → 摆正 + 三块放大裁剪（2 秒级，不装包、不试探）
# 用法：bash scripts/fast.sh 单据.jpg [输出目录=/sdcard/超市/_prep]
set -euo pipefail
SH=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
IMG="${1:?用法: fast.sh 单据.jpg [输出目录]}"
OUT="${2:-${SUPER_OUTPUT:-/sdcard/超市}/_prep}"
mkdir -p "$OUT"
python3 - "$IMG" "$OUT" <<'PY'
import sys, os, time
t0=time.time()
from PIL import Image
src, out = sys.argv[1], sys.argv[2]
slug = os.path.splitext(os.path.basename(src))[0][:32]

im = Image.open(src).convert("L")
# 1) 自动判方向：文字水平时，行投影的高频能量最大
best, ang_best = -1.0, 0
small = im.copy(); small.thumbnail((600,600))
portrait = im.size[1] > im.size[0]
for ang in (0, 90, 180, 270):
    r = small.rotate(ang, expand=True)
    w,h = r.size
    px = list(r.getdata())
    rows = [sum(px[y*w:(y+1)*w]) for y in range(h)]
    diffs = [abs(rows[i+1]-rows[i]) for i in range(len(rows)-1)]
    score = (sum(diffs)/len(diffs)) if diffs else 0
    # 竖版手机拍摄：0/180 给 1.25 权重，避免把正向竖图转成横版
    if portrait and ang in (0, 180):
        score *= 1.25
    if score > best: best, ang_best = score, ang
full = Image.open(src).convert("RGB").rotate(ang_best, expand=True)
W,H = full.size
pano = os.path.join(out, f"{slug}_0_full.jpg"); full.save(pano, quality=90)

# 2) 三块：表头 / 明细 / 合计（带重叠，避免切掉行）
bands = [("1_head", 0.00, 0.34), ("2_items", 0.28, 0.80), ("3_total", 0.72, 1.00)]
paths=[]
for name, a, b in bands:
    box = (0, int(H*a), W, int(H*b))
    c = full.crop(box)
    scale = min(2.2, max(1.0, 1500.0 / c.width))
    c = c.resize((int(c.width*scale), int(c.height*scale)), Image.LANCZOS)
    p = os.path.join(out, f"{slug}_{name}.jpg")
    c.save(p, quality=92)
    paths.append((p, c.size))
print(f"ROT={ang_best}  SIZE={W}x{H}  ELAPSED={time.time()-t0:.2f}s")
for p, sz in paths:
    print(f"CROP={p}  {sz[0]}x{sz[1]}  {os.path.getsize(p)//1024}KB")
PY
