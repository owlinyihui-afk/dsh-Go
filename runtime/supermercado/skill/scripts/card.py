#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""核价卡片渲染器 v1.1  —  一张图看完一张单

用法：python3 scripts/card.py 单据/xxx.json [-o 输出.jpg]
JSON 结构见 v1.0 说明；v1.1 起中文名可两行、西语名按票面原文一行截断，长名不再挤压。
"""
import json, os, sys
from PIL import Image, ImageDraw, ImageFont, ImageFilter

FONT = "/system/fonts/MiSansVF.ttf"
for c in ("/system/fonts/NotoSansCJK-Regular.ttc", "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc"):
    if not os.path.exists(FONT) and os.path.exists(c): FONT = c
W, M, GAP = 1080, 32, 18
BG, INK, SUB, ACC, GOOD = "#EEF1F6", "#13233A", "#7E8B9C", "#E4572E", "#1F7A4D"

def f(sz): return ImageFont.truetype(FONT, sz)

def clip(d, txt, maxw, sz):
    if d.textlength(txt, font=f(sz)) <= maxw: return txt
    while txt and d.textlength(txt+"…", font=f(sz)) > maxw: txt = txt[:-1]
    return txt+"…"

def wrap(d, txt, maxw, sz, max_lines=2):
    lines, line = [], ""
    for w_ in txt.split():
        cand = (line+" "+w_) if line else w_
        if d.textlength(cand, font=f(sz)) > maxw and line:
            lines.append(line); line = w_
        else: line = cand
    if line: lines.append(line)
    return [clip(d, l, maxw, sz) if i == max_lines-1 else l for i, l in enumerate(lines[:max_lines])]

def render(spec, out):
    items = spec["items"]
    COLS = int(spec.get("cols") or 2)
    rows = (len(items)+COLS-1)//COLS
    CW = (W - 2*M - GAP*(COLS-1)) // COLS
    if COLS >= 3:
        CH, TH = 176, 72
        S_CODE, S_CN, S_ES, S_QTY, S_PRICE = 16, 19, 14, 16, 30
        Y_CODE, Y_CN, L_CN, Y_ES, L_ES, Y_QTY, Y_PRICE = 10, 28, 21, 72, 15, 106, 126
    else:
        CH, TH = 234, 132
        S_CODE, S_CN, S_ES, S_QTY, S_PRICE = 20, 25, 16, 19, 44
        Y_CODE, Y_CN, L_CN, Y_ES, L_ES, Y_QTY, Y_PRICE = 14, 38, 29, 100, 18, 146, 170
    HEAD, FOOT = 300, 236
    H = HEAD + rows*(CH+GAP) + FOOT
    img = Image.new("RGB", (W, H), BG); d = ImageDraw.Draw(img)
    band = Image.new("RGB", (W, HEAD), "#123A5E"); bd = ImageDraw.Draw(band)
    for y in range(HEAD):
        t = y/HEAD
        bd.line([(0, y), (W, y)], fill=(int(18+30*t), int(58+40*t), int(94+50*t)))
    img.paste(band, (0, 0))
    d.text((M, 52), f'{spec["supplier"]} · {spec["tipo"]} · {spec["numero"]}', font=f(40), fill="#FFFFFF")
    d.text((M, 116), f'{spec["fecha"]}  ·  {spec["items_count"]} 品项  ·  {spec["units"]}{spec.get("units_unit"," 件")}  ·  票面 {spec["total_factura"]:,.2f}', font=f(28), fill="#AFC4DA")
    head2 = f'含税成本 {spec["costo"]:,.2f}     建议零售 {spec["venta"]:,.0f}     毛利 {spec["margen"]}'
    _sz = 30
    while d.textlength(head2, font=f(_sz)) > W-2*M and _sz > 20: _sz -= 2
    d.text((M, 166), head2, font=f(_sz), fill="#7FE0B0")
    d.rounded_rectangle([M, 224, W-M, 272], radius=24, fill="#0F3050")
    d.text((M+22, 232), spec.get("bar", "编码 / 中文名 / 西语票面原文 · 件数 · 成本 → 建议售价 ARS"), font=f(24), fill="#8FA8BF")
    y0 = HEAD + 8
    for i, it in enumerate(items):
        r, c = divmod(i, COLS)
        x, y = M + c*(CW+GAP), y0 + r*(CH+GAP)
        sh = Image.new("RGBA", (CW, CH), (0, 0, 0, 0))
        ImageDraw.Draw(sh).rounded_rectangle([6, 10, CW-2, CH-2], radius=26, fill=(20, 40, 70, 40))
        sh = sh.filter(ImageFilter.GaussianBlur(6))
        img.paste(Image.alpha_composite(img.crop((x, y, x+CW, y+CH)).convert("RGBA"), sh).convert("RGB"), (x, y))
        d.rounded_rectangle([x, y+2, x+CW-6, y+CH-6], radius=24, fill="#FFFFFF")
        bx, by = x+(12 if COLS>=3 else 14), y+(12 if COLS>=3 else 16)
        d.rounded_rectangle([bx, by, bx+TH, by+TH], radius=18, fill="#F4F6FA")
        ip = os.path.join(spec.get("img_dir", ""), it.get("img", ""))
        if it.get("img") and os.path.exists(ip):
            th = Image.open(ip).convert("RGB"); th.thumbnail((TH-12, TH-12))
            img.paste(th, (bx+(TH-th.width)//2, by+(TH-th.height)//2))
        else:
            d.text((bx+int(TH*0.22), by+int(TH*0.36)), "无图", font=f(int(TH*0.3)), fill="#C3CBD6")
        tx = bx+TH+(10 if COLS>=3 else 12); maxw = CW-(tx-x)-12
        d.text((tx, y+Y_CODE), f'#{it["code"]}', font=f(S_CODE), fill="#8A97A8")
        for j, ln in enumerate(wrap(d, it["cn"], maxw, S_CN)):
            d.text((tx, y+Y_CN+j*L_CN), ln, font=f(S_CN), fill=INK)
        for j, ln in enumerate(wrap(d, it["es"], maxw, S_ES)):
            d.text((tx, y+Y_ES+j*L_ES), ln, font=f(S_ES), fill=SUB)
        d.text((tx, y+Y_QTY), f'{it["qty"]}{it.get("unit"," 件")} · 成本 {it["cost"]:,.0f}{it.get("cu","")}', font=f(S_QTY), fill="#8A97A8")
        d.text((tx, y+Y_PRICE), f'$ {it["price"]:,}', font=f(S_PRICE), fill=ACC)
    fy = y0 + rows*(CH+GAP) + 10
    d.rounded_rectangle([M, fy, W-M, fy+196], radius=28, fill="#FFFFFF")
    d.text((M+30, fy+22), "合计", font=f(30), fill=INK)
    for k, ln in enumerate(spec.get("footer", [])[:3]):
        d.text((M+30, fy+66+k*36), ln, font=f(22), fill=GOOD if k == 2 else SUB)
    img.save(out, "JPEG", quality=90, optimize=True)
    return img.size

if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        print(__doc__); sys.exit(0)
    spec = json.load(open(a[0], encoding="utf-8"))
    out = a[a.index("-o")+1] if "-o" in a else os.path.splitext(a[0])[0] + "_卡片.jpg"
    print("saved", out, render(spec, out))
