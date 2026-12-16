#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""票据照片 → 本地 OCR → 票面解析 → 核价 → 待确认草稿 + 卡片。

用法：
  python3 scripts/baodian_ocr.py 票据.jpg [--out 作业目录] [--records 单据目录] [--cards /sdcard/超市]

不自动入历史；同名单号已存在时不覆盖，直接报告 duplicate。
"""
from __future__ import annotations

import argparse
import csv
import datetime
import hashlib
import glob
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
sys.path.insert(0, str(HERE))

from PIL import Image  # noqa: E402

from baodian.parser import parse_ocr  # noqa: E402
from baodian.pricing import build_record  # noqa: E402
from baodian.recompute import evaluate  # noqa: E402
from baodian.render import render_cards  # noqa: E402


def now_tag():
    return datetime.datetime.now().strftime("%Y%m%d-%H%M%S")


def ocr_lines(image_path: str):
    from rapidocr_onnxruntime import RapidOCR

    engine = RapidOCR()
    res, _elapse = engine(image_path)
    with Image.open(image_path) as im:
        width, height = im.size
    lines = []
    for row in res or []:
        try:
            box, text, score = row[0], row[1], float(row[2])
            xs = [float(p[0]) for p in box]
            ys = [float(p[1]) for p in box]
            lines.append({
                "text": str(text), "x": min(xs), "y": min(ys),
                "w": max(max(xs) - min(xs), 1.0), "h": max(max(ys) - min(ys), 1.0),
                "conf": score,
            })
        except Exception:
            continue
    return {"engine": "rapidocr", "width": width, "height": height, "lines": lines}


def problems_of(report):
    out = []
    for group in ("factura", "record", "cross"):
        for row in (report.get(group) or []):
            try:
                level, label, detail = row
            except Exception:
                continue
            if level in ("BAD", "WARN"):
                out.append(f"{label}：{detail}")
    return out[:12]


def _taxes_of(factura):
    out = []
    for imp in factura.get("impuestos") or []:
        name = str(imp.get("name") or "")
        m = re.search(r"(\d+(?:[.,]\d+)?)\s*%", name)
        row = {"name": name, "monto": float(imp.get("monto") or 0)}
        if m:
            row["tasa"] = float(m.group(1).replace(",", "."))
        out.append(row)
    return out


def _supplier_id(supplier):
    path = SKILL / "data" / "supplier_ids.csv"
    low = str(supplier or "").lower()
    try:
        with open(path, encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                sid = row.get("supplier_id") or ""
                name = row.get("display_name") or ""
                if sid and (sid.lower() in low or (name and name.lower() in low)):
                    return sid
    except Exception:
        pass
    return "AUTO_" + hashlib.sha1(low.encode()).hexdigest()[:8].upper()


def _doc_kind(factura, record):
    t = (str(factura.get("tipo") or "") + " " + str(record.get("tipo") or "")).upper()
    if "REMITO" in t:
        return "remito"
    if "RECIBO" in t:
        return "recibo"
    if "PRESUPUESTO" in t:
        return "presupuesto"
    if "PEDIDO" in t or "ORDEN" in t:
        return "pedido"
    if "LISTA" in t or "PRECIO" in t:
        return "lista_precios"
    if record.get("tipo_doc") == "blanco" or factura.get("cae"):
        return "factura"
    return "factura_presupuesto"


def _upgrade(record, factura):
    """把旧 APK 流水线的结果补成技能现行 v1.6 口径，成本倍率按票面税费合计。"""
    import reglas
    from baodian import pricing as bp
    from decimal import Decimal as D

    taxes = _taxes_of(factura)
    taxes_total = sum((D(str(x["monto"])) for x in taxes), D(0))
    neto = D(str(record.get("neto") or 0))
    tipo_doc = str(record.get("tipo_doc") or "negro")
    supplier = record.get("supplier") or ""
    ya = bool(factura.get("ya_con_iva"))
    if ya:
        factor = D("1.00")
    elif bp.check_skill.is_serenisima("", supplier):
        factor = D("1.28")
    elif tipo_doc == "negro":
        factor = D("1.00")
    elif taxes_total > 0 and neto > 0:
        factor = (D(1) + taxes_total / neto).quantize(D("0.0001"))
    else:
        factor = reglas.tax_factor("blanco", float(record.get("iva_pct") or 0), supplier)[0]

    fac_pct = (factor - 1) * 100
    cost_net = D(0)
    venta = D(0)
    for it in record.get("items") or []:
        cost = D(str(it.get("cost") or 0))
        qty = D(str(it.get("qty") or 0))
        margin = reglas.MARGEN.get(it.get("cat") or "normal", reglas.MARGEN["normal"])
        price = reglas.round_bai(cost * factor * margin)
        it["price"] = float(price)
        it["iva"] = float(fac_pct) if tipo_doc == "blanco" else 0.0
        cost_net += cost * qty
        venta += price * qty
    cost_total = (cost_net * factor).quantize(D("0.01"))

    supplier_id = _supplier_id(supplier)
    kind = _doc_kind(factura, record)
    purchase = kind in ("factura", "remito", "recibo")
    tax_status = "iva_incluido" if ya else ("iva_discriminado" if taxes else "sin_iva_discriminado")

    record.update({
        "schema_version": "1.6", "doc_kind": kind, "purchase_eligible": purchase,
        "supplier_id": supplier_id, "taxes": taxes, "taxes_total": float(taxes_total),
        "descuento_total": float(record.get("descuento_total") or 0),
        "factor_coste": float(factor), "factor_override": "",
        "iva_legal_pct": 21 if tipo_doc == "blanco" else 0,
        "iva_pct": float(fac_pct) if tipo_doc == "blanco" else 0.0,
        "tasa_costo_pct": float(fac_pct), "neto_productos": float(cost_net.quantize(D("0.01"))),
        "ya_con_iva": ya, "tax_status": tax_status,
        "costo": float(cost_total), "venta": float(venta.quantize(D("0.01"))),
        "margen": f"{((venta - cost_total) / venta * 100):.2f}%" if venta else "0.00%",
    })
    record["bar"] = (
        f"{'白单' if tipo_doc == 'blanco' else '黑单'} · 成本倍率 ×{factor:g}"
        f"（{'票面税费合计' if taxes_total else '按票面税种'}）· 普通商品利润 1.50"
    )
    footer = list(record.get("footer") or [])
    if len(footer) >= 3:
        footer[2] = (
            f"含税成本 {reglas.fmt(cost_total)}（=净额×{factor:g}）· 建议零售 {reglas.fmt(venta)} · "
            f"毛利 {reglas.fmt(venta - cost_total)}（{record['margen']}）"
        )
    record["footer"] = footer

    factura.update({
        "schema_version": "1.6", "doc_kind": kind, "purchase_eligible": purchase,
        "supplier_id": supplier_id, "taxes": taxes, "taxes_total": float(taxes_total),
        "descuento_total": float(factura.get("descuento_total") or 0),
        "ya_con_iva": ya, "tax_status": tax_status,
    })
    return record, factura


def write_result(job_dir: Path, result: dict):
    job_dir.mkdir(parents=True, exist_ok=True)
    (job_dir / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("image")
    ap.add_argument("--out", default="")
    ap.add_argument("--records", default="/root/.dsh/skills/supermercado-baodian/单据")
    ap.add_argument("--cards", default=os.getenv("SUPER_OUTPUT", "/sdcard/超市"))
    args = ap.parse_args()

    job_dir = Path(args.out) if args.out else Path(args.cards) / "报单" / now_tag()
    job_dir.mkdir(parents=True, exist_ok=True)
    result = {"ok": False, "engine": "rapidocr", "image": str(Path(args.image).resolve()),
              "job_dir": str(job_dir), "started_at": now_tag()}
    try:
        data = ocr_lines(args.image)
        (job_dir / "ocr.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        result["ocr_lines"] = len(data["lines"])
        try:
            parsed = parse_ocr(data)
        except ValueError as e:
            if "未找到商品编码行" in str(e):
                raise ValueError("这张票没有识别出商品编码列，暂时只支持带商品编码的票据；可以在对话里发原图，用报单技能继续核价") from e
            raise
        factura, record = build_record(parsed)
        record, factura = _upgrade(record, factura)
        report = evaluate(factura, record, record)
        numero = str(record.get("numero") or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", numero):
            numero = f"OCR-{now_tag()}"
            record["numero"] = numero
        record["status"] = "待确认"
        record["report_at"] = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
        record["reconciled"] = bool(report.get("can_render"))
        record["issues"] = parsed.get("meta", {}).get("issues", [])
        record["source"] = "rapidocr"
        record["ai_fallback"] = False
        factura["tipo_doc"] = record.get("tipo_doc", "")
        job_dir.mkdir(parents=True, exist_ok=True)
        (job_dir / "record.json").write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
        (job_dir / "factura.json").write_text(json.dumps(factura, ensure_ascii=False, indent=1), encoding="utf-8")
        result.update({
            "ok": True, "numero": numero, "supplier": record.get("supplier", ""),
            "fecha": record.get("fecha", ""), "tipo_doc": record.get("tipo_doc", ""),
            "items_count": record.get("items_count", 0), "units": record.get("units", 0),
            "total": record.get("total", 0), "venta": record.get("venta", 0),
            "status": "待确认", "can_render": bool(report.get("can_render")),
            "issues": record["issues"], "problems": problems_of(report),
        })

        records = Path(args.records)
        records.mkdir(parents=True, exist_ok=True)
        target = records / f"{numero}.json"
        cards_dir = Path(args.cards)
        if target.exists():
            result["duplicate"] = True
            old = {}
            try:
                old = json.loads(target.read_text(encoding="utf-8"))
            except Exception:
                pass
            result.update({
                "supplier": old.get("supplier", result.get("supplier", "")),
                "fecha": old.get("fecha", result.get("fecha", "")),
                "items_count": old.get("items_count", result.get("items_count", 0)),
                "total": old.get("total", result.get("total", 0)),
                "status": old.get("status", "已存在"),
                "record_path": str(target),
                "cards": sorted(glob.glob(str(cards_dir / f"卡片_{numero}*.jpg"))),
            })
            write_result(job_dir, result)
            print(json.dumps({"ok": True, "duplicate": True, "numero": numero}, ensure_ascii=False))
            return

        target.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")
        (records / f"{numero}_factura.json").write_text(json.dumps(factura, ensure_ascii=False, indent=1), encoding="utf-8")
        (records / f"{numero}_ocr.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        # 手机端改用交互面板，不再生成卡片图；卡片文件只在传统 skill 流程里出。
        cards = []
        orig_dir = cards_dir / "原单"
        orig_dir.mkdir(parents=True, exist_ok=True)
        orig = orig_dir / f"{numero}.jpg"
        if not orig.exists():
            try:
                with Image.open(args.image) as im:
                    im.convert("RGB").save(orig, "JPEG", quality=88)
            except Exception:
                pass
        result.update({
            "duplicate": False, "record_path": str(target), "cards": cards,
            "original": str(orig) if orig.exists() else "",
        })
        write_result(job_dir, result)
        # 自动找商品图放后台，找到后自动重出卡片。
        try:
            subprocess.Popen(
                [sys.executable, str(HERE / "autoimg.py"), str(target), "--out", str(cards_dir)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
            )
        except Exception:
            pass
        print(json.dumps({"ok": True, "duplicate": False, "numero": numero, "job": str(job_dir)}, ensure_ascii=False))
    except Exception as e:
        result["error"] = f"{type(e).__name__}: {e}"
        write_result(job_dir, result)
        print(json.dumps({"ok": False, "error": result["error"], "job": str(job_dir)}, ensure_ascii=False))
        sys.exit(1)


if __name__ == "__main__":
    main()
