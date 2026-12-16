#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""面板里改一项：数量 / 成本 / 税率 / 利润 / 售价，改完按技能规则重算。

用法：
  python3 scripts/edit_item.py 单据/<单>.json --index 3 --field price --value 2900
field: qty | cost | tax | profit | price
只改记录并重算合计，不改票面原件、不自动入历史。
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import sys
import tempfile
from decimal import Decimal as D, InvalidOperation
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import reglas  # noqa: E402
from baodian.recompute import recompute_record  # noqa: E402


def atomic_write(path, data):
    p = Path(path)
    with tempfile.NamedTemporaryFile("w", dir=str(p.parent), delete=False, encoding="utf-8") as tmp:
        json.dump(data, tmp, ensure_ascii=False, indent=1)
        name = tmp.name
    os.replace(name, p)


def num(v):
    try:
        d = D(str(v).replace(",", "").strip())
        if not d.is_finite():
            raise InvalidOperation
        return d
    except Exception:
        raise ValueError("数字格式不对")


def factor_of(rec, it):
    tipo = str(rec.get("tipo_doc") or "").lower()
    iva = float(it.get("iva") if it.get("iva") is not None else (rec.get("iva_pct") or 0))
    if rec.get("ya_con_iva") or tipo == "negro" or iva == 0:
        return D(1)
    try:
        return reglas.tax_factor("blanco", iva, str(rec.get("supplier") or ""))[0]
    except Exception:
        return D(1) + D(str(iva)) / D(100)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("record")
    ap.add_argument("--index", type=int, required=True)
    ap.add_argument("--field", required=True, choices=["qty", "cost", "tax", "profit", "price"])
    ap.add_argument("--value", required=True)
    a = ap.parse_args()
    rec = json.loads(Path(a.record).read_text(encoding="utf-8"))
    items = rec.get("items") or []
    if a.index < 1 or a.index > len(items):
        raise SystemExit(f"序号超出范围：{a.index}")
    it = items[a.index - 1]
    v = num(a.value)
    field = a.field

    if field == "qty":
        if v <= 0:
            raise SystemExit("数量要大于 0")
        it["qty"] = float(v)
        it.pop("line_total", None)
    elif field == "cost":
        if v < 0:
            raise SystemExit("成本要大于等于 0")
        it["cost"] = float(v.quantize(D("0.01")))
        it.pop("line_total", None)
    elif field == "tax":
        if v < 0 or v > 100:
            raise SystemExit("税率应在 0 到 100 之间")
        it["iva"] = 0.0 if str(rec.get("tipo_doc") or "").lower() == "negro" else float(v)
    elif field == "profit":
        if v < -100:
            raise SystemExit("利润要大于等于 -100")
        it["margen"] = float(v)
    elif field == "price":
        if v < 0:
            raise SystemExit("售价要大于等于 0")
        it["price"] = float(v.quantize(D("0.01")))

    cost = num(it.get("cost") or 0)
    fac = factor_of(rec, it)
    if field == "price":
        # 改售价：反推这一行的利润%，让利润输入框跟着一致。
        if cost > 0 and fac > 0:
            p = num(it.get("price") or 0)
            it["margen"] = float((((p / (cost * fac)) - 1) * 100).quantize(D("0.01")))
    else:
        margin = num(it.get("margen") or 0)
        it["price"] = float(reglas.round_bai(cost * fac * (D(1) + margin / D(100))))

    rec = copy.deepcopy(rec)
    rec = recompute_record(rec, [])
    rec["status"] = "待确认"
    rec["reconciled"] = False
    rec["manual_edit"] = True
    atomic_write(a.record, rec)
    newit = rec["items"][a.index - 1]
    out = {
        "ok": True, "index": a.index,
        "item": {k: newit.get(k) for k in ("qty", "cost", "iva", "margen", "price")},
        "venta": rec.get("venta"), "costo": rec.get("costo"), "margen": rec.get("margen"),
    }
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
