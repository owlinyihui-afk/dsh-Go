#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""补图匹配库 v2.0（只保留校验函数 + 旧入口提示）

旧版 pics.py 会清空 img、用 NN_编码.jpg 落盘；从 v1.6 起停止这种用法，
唯一补图入口是 scripts/autoimg.py（旧文件名安全、只补缺图、不覆盖已有图）。

这里保留 compatible()/_vols() 供 autoimg.py 使用：
  - 品牌（记录 brand 或票面首词）必须出现在候选品名；
  - 容量/重量两边都有时必须一致，候选没有容量/重量时也拒绝；
  - 口味/规格等关键词（去掉单位、包装码、通用品类词）要求逐项出现在候选品名。
用于防止“同品牌不同口味/不同规格”的错图。
"""
import re, sys, unicodedata


def _norm(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return s


def _tokens(s):
    out = []
    for t in re.split(r"[^a-z0-9]+", _norm(s)):
        if not t or any(ch.isdigit() for ch in t):
            continue
        if len(t) < 2:
            continue
        out.append(t)
    return out


def _stem(t):
    if len(t) > 3 and t.endswith("es"):
        return t[:-2]
    if len(t) > 2 and t.endswith("s"):
        return t[:-1]
    return t


VOL = re.compile(r"(\d+(?:[.,]\d+)?)\s*(ml|lts|lt|l|cc)\b", re.I)
WGT = re.compile(r"(\d+(?:[.,]\d+)?)\s*(kg|kilos?|gr|grs|g|gramos?)\b", re.I)

# 包装/技术码与通用品类词；不当作“口味/规格”硬条件
STOP = {
    "de", "del", "la", "el", "los", "las", "y", "en", "con", "para", "por", "un", "una",
    "al", "a", "e", "o", "su", "sus", "pack", "packs", "promo", "promocion", "oferta",
    "sabor", "gusto", "tipo", "un", "uni", "unid", "unidades", "unidad", "u", "x",
    "g", "gr", "grs", "gramos", "kg", "kilo", "kilos", "ml", "lt", "lts", "l", "cc",
    "pet", "sg", "cg", "rm", "nf", "ret", "botella", "lata", "caja", "bulto", "display",
    "galletita", "galletitas", "galleta", "galletas", "harina", "aceite", "leche",
    "agua", "cerveza", "vino", "yogur", "queso", "pan", "arroz", "fideos", "dulce",
    "mermelada", "jabon", "detergente", "servilletas", "papel", "gaseosa", "jugo",
    "snack", "cafe", "te", "yerba", "manteca", "crema", "postre", "gelatina",
    "caramelos", "chupetin", "golosinas", "conserva", "atun", "salsa", "mayonesa",
    "ketchup", "mostaza", "alimento", "bebida", "polvo", "liquido", "shampoo",
    "acondicionador", "desodorante", "pasta", "dental", "rallado", "hebras", "untable",
    "bebible", "saborizado", "saborizada", "instantanea", "instantaneo", "clasica",
    "clasico", "tradicional", "premium", "original", "bolsa", "caja", "cajon", "frasco",
    "pote", "vaina", "sobre", "doypack", "dp", "unidad", "minis", "mini", "familiar",
    "grande", "chico", "chica", "mediano", "n", "no",
}


def _vols(text):
    out = set()
    for n, u in VOL.findall(text or ""):
        try:
            v = float(n.replace(",", "."))
        except ValueError:
            continue
        if u.lower() in ("l", "lt", "lts"):
            v *= 1000
        out.add(("ml", round(v)))
    for n, u in WGT.findall(text or ""):
        try:
            v = float(n.replace(",", "."))
        except ValueError:
            continue
        if u.lower().startswith("k"):
            v *= 1000
        out.add(("g", round(v)))
    return out


def _match_tok(t, prod_tokens):
    st = _stem(t)
    for p in prod_tokens:
        if p == t or _stem(p) == st:
            return True
    return False


def compatible(want, spec, prod, brand=""):
    """严格校验候选图。返回 (ok, reason)。"""
    w = _norm(want)
    p = _norm(prod or "")
    ptoks = _tokens(p)
    if not ptoks:
        return False, "候选品名空或无有效词"

    brand_txt = _norm(brand)
    if brand_txt:
        brand_toks = _tokens(brand_txt)
        if not brand_toks or not all(_match_tok(t, ptoks) for t in brand_toks):
            return False, f"品牌不符（{brand}）"
    else:
        # 未给 brand 时，取票面第一个非通用词做保守锚点
        wtoks = _tokens(w)
        anchor = next((t for t in wtoks if t not in STOP), None)
        if anchor and not _match_tok(anchor, ptoks):
            return False, f"首词锚点不符（{anchor}）"

    wv, pv = _vols(want), _vols(prod)
    sv = _vols(spec)
    want_vols = wv or sv
    if want_vols:
        if not pv:
            return False, f"候选缺容量/重量（票面 {sorted(want_vols)}）"
        if not (want_vols & pv):
            return False, f"容量/重量不符（票面 {sorted(want_vols)} vs 图 {sorted(pv)}）"

    # 口味/规格关键词：票面去掉通用词后，全部要出现在候选品名
    wtoks = _tokens(w)
    keys = []
    for t in wtoks:
        if t in STOP:
            continue
        if brand_txt and _match_tok(t, _tokens(brand_txt)):
            continue
        if t not in keys:
            keys.append(t)
    missing = [t for t in keys if not _match_tok(t, ptoks)]
    if missing:
        return False, "口味/规格词不符（缺 " + ",".join(missing[:6]) + "）"
    return True, ""


if __name__ == "__main__":
    print("pics.py 已合并到 scripts/autoimg.py；请使用：python3 scripts/autoimg.py 单据/<单>.json")
    sys.exit(0)
