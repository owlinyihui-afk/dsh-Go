#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""待补图清单：扫所有单据记录，列出缺图货品

用法：python3 scripts/pending.py [--md 输出.md] [--json 输出.json]
缺图 = img 字段为空，或 img_dir 里对应文件不存在。
"""
import glob, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOCS = os.path.join(ROOT, "单据")
DEFAULT_DIR = "/sdcard/超市/图片"


def records():
    for p in sorted(glob.glob(os.path.join(DOCS, "*.json"))):
        b = os.path.basename(p)
        if b.endswith("_factura.json") or b.endswith("_imgs.json"):
            continue
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        if d.get("items"):
            yield p, d


def scan():
    hit = []
    for p, d in records():
        img_dir = d.get("img_dir") or DEFAULT_DIR
        num = d.get("numero") or os.path.basename(p)[:-5]
        sup = d.get("supplier") or "—"
        for i, it in enumerate(d.get("items", []), 1):
            f = it.get("img") or ""
            if f and os.path.exists(os.path.join(img_dir, f)):
                continue
            hit.append({"record": os.path.relpath(p, ROOT), "numero": num, "supplier": sup,
                        "seq": i, "code": it.get("code") or f"L{i:02d}",
                        "cn": it.get("cn") or "", "es": it.get("es") or "",
                        "spec": it.get("spec") or "", "img_dir": img_dir})
    return hit


def main(argv):
    md = argv[argv.index("--md") + 1] if "--md" in argv else None
    js = argv[argv.index("--json") + 1] if "--json" in argv else None
    hit = scan()
    per = {}
    for h in hit:
        per.setdefault(h["numero"], []).append(h)

    lines = [f"# 待补图清单 · {len(hit)} 项 / {len(per)} 张单", ""]
    for num, rows in per.items():
        lines.append(f"## {num} · {rows[0]['supplier']} · {len(rows)} 项缺图")
        lines.append("| # | 代码 | 中文名 | 票面原文 | 规格 |")
        lines.append("|---|---|---|---|---|")
        for r in rows:
            lines.append(f"| {r['seq']} | {r['code']} | {r['cn']} | {r['es']} | {r['spec']} |")
        lines.append("")
    text = "\n".join(lines)
    if md:
        os.makedirs(os.path.dirname(md) or ".", exist_ok=True)
        open(md, "w", encoding="utf-8").write(text + "\n")
    if js:
        json.dump(hit, open(js, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"PENDING={len(hit)} 单数={len(per)}" + (f"  MD={md}" if md else "") + (f"  JSON={js}" if js else ""))
    for num, rows in per.items():
        print(f"  {num} {rows[0]['supplier'][:22]} → {len(rows)} 项")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
