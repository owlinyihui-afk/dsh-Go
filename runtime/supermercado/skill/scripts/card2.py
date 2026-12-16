#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""核价卡片 v2.2 —— 三段式后台风 + 手机阅读分页（schema v1.6）

用法：
  python3 scripts/card2.py 单据/xxx.json [-o 输出.jpg] [--maxh 2400] [--single]

默认：按手机竖屏比例分页（每页高度 ≤ --maxh，默认 2400 ≈ 1080×2.22），
打开即左右拉满、只需少量上下滑动；`--single` 输出一整张长图。

JSON 字段（缺省有兜底）：
{
 "supplier","tipo","numero","fecha","status",
 "neto","iva_pct","iva_monto","total",
 "items":[{"code","cn","es","spec","qty","unit","cost","iva","margen","price","img"}]
}
margen 为利润百分比（50 = ×1.50）；缺省由 price/cost/iva 反推。
"""
import json, os, sys
from PIL import Image, ImageDraw, ImageFont

FONT = os.getenv("SUPER_FONT", "/system/fonts/MiSansVF.ttf")
for c in ("/system/fonts/NotoSansCJK-Regular.ttc", "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc", "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"):
    if not os.path.exists(FONT) and os.path.exists(c):
        FONT = c

W = 1080
M, PAD, R = 24, 28, 20
BG, CARD, LINE = "#F2F4F7", "#FFFFFF", "#E6EAF0"
INK, INK2, SUB = "#16202E", "#5C6A80", "#8A94A6"
ACC, BLUE = "#E4572E", "#1F4F7A"
HEAD1, HEAD2, HEAD3, ROW, FOOT = 214, 168, 92, 144, 78

_cache = {}


def f(sz, w="Regular"):
    k = (sz, w)
    if k not in _cache:
        ft = ImageFont.truetype(FONT, sz)
        try:
            ft.set_variation_by_name(w)
        except Exception:
            pass
        _cache[k] = ft
    return _cache[k]


def tw(d, t, sz, w="Regular"):
    return d.textlength(t, font=f(sz, w))


def fit(d, t, maxw, sz, w="Regular"):
    if tw(d, t, sz, w) <= maxw:
        return t
    while t and tw(d, t + "…", sz, w) > maxw:
        t = t[:-1]
    return t + "…"


def wrap(d, t, maxw, sz, w="Regular", maxl=2):
    lines, cur = [], ""
    for ch in t:
        if tw(d, cur + ch, sz, w) > maxw and cur:
            lines.append(cur)
            cur = ch
            if len(lines) == maxl - 1:
                break
        else:
            cur += ch
    rest = t[len("".join(lines)):]
    lines.append(fit(d, rest, maxw, sz, w))
    return lines[:maxl]


def money(x, dec=0):
    try:
        return f"{float(x):,.{dec}f}"
    except Exception:
        return str(x)


def fin(spec):
    """返回（折后净额, 显示成本税率, 附加税费合计, 总额）。

    neto 是整单折扣前口径；descuento_total 单独减掉，避免票面净额 > 总额的卡片误导。
    taxes_total 是票面附加税费合计；旧数据回落到 iva_monto。
    """
    total = spec.get("total") or spec.get("total_factura")
    neto = spec.get("neto")
    if neto is None:
        neto = spec.get("costo")
    desc = spec.get("descuento_total") or 0
    base = None
    if neto is not None:
        try:
            base = float(neto) - float(desc)
        except Exception:
            base = float(neto)
    iva_pct = spec.get("iva_pct", 21)
    iva_m = spec.get("taxes_total")
    if iva_m is None:
        iva_m = spec.get("iva_monto")
    if iva_m is None and total and base is not None:
        iva_m = max(float(total) - float(base), 0)
    if base is None and total:
        base = float(total) / (1 + float(iva_pct) / 100)
        iva_m = float(total) - base
    return base, iva_pct, iva_m, total


def prof_of(it, spec=None):
    p = it.get("margen")
    if p is not None:
        return p
    try:
        factor = it.get("factor_coste")
        if factor is None and spec is not None:
            factor = spec.get("factor_coste")
        if factor is not None:
            c_iva = float(it.get("cost", 0)) * float(factor)
        else:
            c_iva = float(it.get("cost", 0)) * (1 + float(it.get("iva", 21)) / 100)
        return round((float(it.get("price", 0)) / c_iva - 1) * 100) if c_iva else None
    except Exception:
        return None


def draw_page(spec, items, out, page_no=1, page_total=1, first=True, last=True):
    n = len(items)
    h_sum = (HEAD2 + 16) if first else 0
    H = M + HEAD1 + 16 + h_sum + HEAD3 + ROW * n + FOOT + M
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    x0, x1 = M, W - M
    cx0, cx1 = x0 + PAD, x1 - PAD

    def card(y, h):
        d.rounded_rectangle([x0, y, x1, y + h], radius=R, fill=CARD, outline=LINE, width=1)
        return y

    # ① 信息栏
    y = card(M, HEAD1)
    d.text((cx0, y + 26), "供应商 · PROVEEDOR", font=f(15, "Medium"), fill=SUB)
    d.text((cx0, y + 50), fit(d, spec.get("supplier", "—"), 540, 36, "Semibold"), font=f(36, "Semibold"), fill=INK)
    tipo = spec.get("tipo", "—")
    bw = tw(d, tipo, 18, "Medium") + 36
    d.rounded_rectangle([cx1 - bw, y + 28, cx1, y + 74], radius=10, fill="#EEF2F8")
    d.text((cx1 - bw / 2, y + 51), tipo, font=f(18, "Medium"), fill=BLUE, anchor="mm")
    d.line([cx0, y + 108, cx1, y + 108], fill=LINE, width=1)
    d.text((cx0, y + 128), "时间 · FECHA", font=f(15, "Medium"), fill=SUB)
    d.text((cx0, y + 150), spec.get("fecha", "—"), font=f(21, "Medium"), fill=INK)
    d.text((cx0 + 300, y + 128), "单据号 · Nº", font=f(15, "Medium"), fill=SUB)
    d.text((cx0 + 300, y + 150), spec.get("numero", "—"), font=f(21, "Medium"), fill=INK)
    st = spec.get("status", "")
    if st:
        sw = tw(d, st, 16, "Medium") + 32
        d.rounded_rectangle([cx1 - sw, y + 132, cx1, y + 172], radius=8, fill="#EDF6F0")
        d.text((cx1 - sw / 2, y + 152), st, font=f(16, "Medium"), fill="#1F7A4D", anchor="mm")

    yy = M + HEAD1 + 16

    # ② 财务汇总（仅首页）
    if first:
        neto, iva_pct, iva_m, total = fin(spec)
        y = card(yy, HEAD2)
        d.text((cx0, y + 24), "财务汇总 · RESUMEN", font=f(15, "Medium"), fill=SUB)
        cells = [("税前 · NETO", money(neto, 2), INK),
                 ("税费 · IMP.", money(iva_m, 2), INK),
                 ("成本税率 · TASA", f"{iva_pct:g}%", BLUE),
                 ("总额 · TOTAL", money(total, 2), ACC)]
        cw = (cx1 - cx0) / 4
        for i, (lab, val, col) in enumerate(cells):
            bx = cx0 + i * cw
            if i:
                d.line([bx - 8, y + 74, bx - 8, y + 136], fill=LINE, width=1)
            d.text((bx + (12 if i else 0), y + 78), lab, font=f(15, "Medium"), fill=SUB)
            d.text((bx + (12 if i else 0), y + 104), fit(d, val, cw - 20, 27, "Semibold"), font=f(27, "Semibold"), fill=col)
        yy += HEAD2 + 16

    # ③ 商品明细
    y = card(yy, HEAD3 + ROW * n)
    d.text((cx0, y + 26), "商品明细 · DETALLE", font=f(15, "Medium"), fill=SUB)
    right = f"共 {spec.get('items_n', n)} 项"
    if page_total > 1:
        right = f"{right} · {page_no}/{page_total}"
    d.text((cx1, y + 27), right, font=f(15, "Medium"), fill=SUB, anchor="ra")

    X_PRICE = 680
    X_QTY, X_COST, X_RATE, X_PROF = 720, 808, 890, 962
    d.text((cx0, y + 60), "建议售价 · PRECIO", font=f(13, "Medium"), fill=SUB, anchor="la")
    d.text((X_QTY, y + 60), "数量", font=f(13, "Medium"), fill=SUB, anchor="ma")
    d.text((X_COST, y + 60), "成本", font=f(13, "Medium"), fill=SUB, anchor="ma")
    d.text((X_RATE, y + 60), "税率", font=f(13, "Medium"), fill=SUB, anchor="ma")
    d.text((X_PROF, y + 60), "利润", font=f(13, "Medium"), fill=SUB, anchor="ma")
    d.line([cx0, y + 82, cx1, y + 82], fill=LINE, width=1)

    for i, it in enumerate(items):
        ry = y + HEAD3 + i * ROW
        if i:
            d.line([cx0, ry, cx1, ry], fill="#F0F3F7", width=1)
        ix, iy, IS = cx0 + 148, ry + 26, 100
        d.rounded_rectangle([ix, iy, ix + IS, iy + IS], radius=12, fill="#F4F6F9")
        p = os.path.join(spec.get("img_dir", ""), it.get("img", "")) if it.get("img") else ""
        if p and os.path.exists(p):
            th = Image.open(p).convert("RGB")
            th.thumbnail((IS - 14, IS - 14))
            img.paste(th, (ix + (IS - th.width) // 2, iy + (IS - th.height) // 2))
        else:
            d.text((ix + IS / 2, iy + IS / 2), "无图", font=f(14), fill="#C3CBD6", anchor="mm")

        tx = ix + IS + 20
        tw_ = 690 - tx
        d.text((tx, ry + 26), fit(d, it.get("es", ""), tw_, 16, "Medium"), font=f(16, "Medium"), fill=SUB)
        csz = 24
        cnm = wrap(d, it.get("cn", ""), tw_, csz, "Semibold", 2)
        if len(cnm) > 1:
            csz = 22
            cnm = wrap(d, it.get("cn", ""), tw_, csz, "Semibold", 2)
        for j, ln in enumerate(cnm):
            d.text((tx, ry + 48 + j * 30), ln, font=f(csz, "Semibold"), fill=INK)
        if it.get("spec"):
            d.text((tx, ry + 50 + len(cnm) * 30), fit(d, it["spec"], tw_, 16), font=f(16), fill=INK2)

        unit = it.get("unit", "")
        qty = it.get("qty", "")
        if unit.strip() == "kg":
            try:
                qstr = f"{float(qty):,.2f} kg"
            except Exception:
                qstr = f"{qty} kg"
        else:
            qstr = f"{qty}{unit or ' 件'}"
        d.text((X_QTY, ry + 48), fit(d, qstr, 96, 19, "Medium"), font=f(19, "Medium"), fill=INK, anchor="ma")
        d.text((X_COST, ry + 48), money(it.get("cost", 0)), font=f(19, "Medium"), fill=INK, anchor="ma")
        d.text((X_RATE, ry + 50), f"{it.get('iva', 21):g}%", font=f(18), fill=INK2, anchor="ma")
        pr = prof_of(it, spec)
        d.text((X_PROF, ry + 50), f"{pr:g}%" if pr is not None else "—", font=f(18), fill=INK2, anchor="ma")
        d.text((cx0, ry + 46), f"$ {money(it.get('price', 0))}", font=f(28, "Bold"), fill=ACC, anchor="la")

    fy = y + HEAD3 + ROW * n + 22
    d.line([cx0, fy - 6, cx1, fy - 6], fill=LINE, width=1)
    notes = spec.get("footer", []) if last else ["续下页 · sigue →"]
    for k, ln in enumerate(notes[:3]):
        d.text((cx0, fy + k * 24), fit(d, ln, cx1 - cx0, 15), font=f(15), fill=SUB)

    img.save(out, "JPEG", quality=92, optimize=True)
    return img.size


def pages_for(items, first_cap, rest_cap):
    out, i = [], 0
    while i < len(items):
        cap = first_cap if not out else rest_cap
        out.append(items[i:i + cap])
        i += cap
    return out


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        print(__doc__)
        sys.exit(0)
    spec = json.load(open(a[0], encoding="utf-8"))
    base = a[a.index("-o") + 1] if "-o" in a else os.path.splitext(a[0])[0] + "_卡片.jpg"
    maxh = int(a[a.index("--maxh") + 1]) if "--maxh" in a else 2400
    items = spec.get("items", [])
    spec["items_n"] = len(items)
    root, ext = os.path.splitext(base)
    if "--single" in a:
        print("saved", base, draw_page(spec, items, base))
        sys.exit(0)
    # 分页：首页含汇总块，后面每页多放 1 行
    first_cap = max(1, (maxh - (M + HEAD1 + 16 + HEAD2 + 16 + HEAD3 + FOOT + M)) // ROW)
    rest_cap = max(1, (maxh - (M + HEAD1 + 16 + HEAD3 + FOOT + M)) // ROW)
    pgs = pages_for(items, first_cap, rest_cap)
    if len(pgs) == 1:
        print("saved", base, draw_page(spec, items, base))
    else:
        for k, pg in enumerate(pgs, 1):
            out = f"{root}_p{k}{ext}"
            print("saved", out, draw_page(spec, pg, out, k, len(pgs), first=(k == 1), last=(k == len(pgs))))
