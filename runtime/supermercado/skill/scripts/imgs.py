#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""商品图搜索库 v1.0 —— 仅供 autoimg.py 调用；不是独立补图入口

用法：
  python3 scripts/imgs.py 单据/xxx_imgs.json [-o 输出目录]
JSON: [{"file":"01_10415.jpg","terms":["galletita donuts leche 78","donuts leche"],"want":"Galletitas Chocolate Donuts Con Leche 78 G"}]
按 want 归一化精确匹配 → 包含匹配 → 首个结果；取 first image，缩成 220px，存 <目录>/<file>。
"""
import urllib.request, urllib.parse, json, io, os, sys
from PIL import Image
SITES = ["https://www.masonline.com.ar", "https://www.jumbo.com.ar"]

def norm(s): return "".join(ch for ch in s.lower() if ch.isalnum())
def search(base, term, n=10):
    u = f"{base}/api/catalog_system/pub/products/search/?ft={urllib.parse.quote(term)}&_from=0&_to={n-1}"
    req = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=30))

def pick(terms, want):
    w = norm(want or "")
    cands = []
    for base in SITES:
        for t in terms:
            try: cands += search(base, t)
            except Exception: pass
    for p in cands:
        if w and norm(p.get("productName", "")) == w: return p
    for p in cands:
        n = norm(p.get("productName", ""))
        if w and (w[:18] in n or n[:18] in w): return p
    return cands[0] if cands else None

def fetch(item, outdir):
    p = pick(item.get("terms", []), item.get("want", ""))
    if not p: return None
    url = p["items"][0]["images"][0]["imageUrl"]
    raw = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=30).read()
    im = Image.open(io.BytesIO(raw)).convert("RGB"); im.thumbnail((220, 220))
    os.makedirs(outdir, exist_ok=True)
    out = os.path.join(outdir, item["file"]); im.save(out, "JPEG", quality=85, optimize=True)
    return p.get("productName"), out

if __name__ == "__main__":
    a = sys.argv[1:]
    if not a: print(__doc__); sys.exit(0)
    spec = json.load(open(a[0], encoding="utf-8"))
    outdir = a[a.index("-o")+1] if "-o" in a else "图片"
    for it in spec:
        try:
            r = fetch(it, outdir)
            print("OK" if r else "MISS", it["file"], "|", r[0] if r else it.get("want"))
        except Exception as e:
            print("FAIL", it["file"], e)
