#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一次性迁移：把现有单据与原件迁到 schema v1.6。

- 补 schema_version/doc_kind/purchase_eligible/supplier_id
- 统一 neto（票面商品行小计之和，整单折扣前）、descuento_total、taxes[]、taxes_total
- 显式 factor_coste；iva_pct 改为派生显示值，iva_legal_pct 保留法定 IVA
- Carrefour 小票：票面行拆成“票面原价 subtotal/pu”与“折后 subtotal_neto/pu_neto”
- 不改变原始金额；只补字段、补已知证据（0004 Morelli 的 CUIT/CAE 来自已有档案与卡片备注）
- 可重复运行：已是 v1.6 的记录不会重复改写

用法：python3 scripts/schema16.py
"""
import json, re, sys
from decimal import Decimal as D
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "单据"
SCHEMA = "1.6"

# numero -> (doc_kind, purchase_eligible, supplier_id)
META = {
    "0001-01310802": ("factura_presupuesto", False, "BEV_UNKNOWN_0001A"),
    "0001-02998122": ("presupuesto", False, "BEV_UNKNOWN_0001B"),
    "00029026": ("presupuesto", False, "GUO_QUOTE"),
    "0003-00205880": ("factura", True, "PEHUENIA"),
    "0004-00000925": ("factura", True, "MORELLI"),
    "0005-00018804": ("factura", True, "LUVIK"),
    "00053827": ("factura", True, "CARREFOUR"),
    "00053911": ("factura", True, "CARREFOUR"),
    "0007-00082472": ("factura", True, "SINERGIA"),
    "00124916": ("nota_pedido", False, "CUNNINGHAM"),
    "00241624": ("factura", True, "CARREFOUR"),
    "0135-00110839": ("presupuesto", False, "CONURBANO"),
    "0135-00110841": ("presupuesto", False, "CONURBANO"),
    "0652-00139036": ("factura", True, "GRANIX"),
    "26-200-001141": ("recibo", True, "CIGARRITOS_SUR"),
    "INV-4361": ("remito", True, "MAJORISTA_LIN"),
    "LISTA-FARGO-1212": ("lista_precios", False, "FARGO"),
    "0001-00017551": ("presupuesto", False, "MONTEGRANDE"),
    "P0003-01374348": ("factura_presupuesto", False, "BEV_UNKNOWN_P0003"),
    "PEX1212-6单": ("pedido", False, "PEX_DELIVERY"),
}

# 旧记录缺失字段，按已有档案/备注补齐（不进入采购历史：原件缺失）
MANUAL = {
    "0003-00205880": {
        "tipo_doc": "blanco", "iva_pct": 21, "neto": 292621.28,
        "iva_monto": 61450.47, "total": 354071.75,
        "taxes": [{"name": "IVA 21%", "monto": 61450.47, "tasa": 21}],
    },
    "0005-00018804": {
        "tipo_doc": "blanco",
        "taxes": [
            {"name": "IVA 21%", "monto": 75925.93, "tasa": 21},
            {"name": "Percepción IIBB", "monto": 14462.08, "tasa": 4},
            {"name": "Percepción IVA RG 5329", "monto": 10846.56, "tasa": 3},
        ],
        "factor_override": "legacy_cost_basis_iva_only",
        "factor_override_reason": "票面含 IIBB/RG5329，但本单历史成本按净额×1.21 记录；保留旧成本口径",
    },
    "0007-00082472": {
        "tipo_doc": "blanco",
        "taxes": [
            {"name": "IVA 21%", "monto": 32855.41, "tasa": 21},
            {"name": "Percepción IVA RG 5329", "monto": 4693.63, "tasa": 3},
        ],
        "factor_override": "legacy_cost_basis_iva_only",
        "factor_override_reason": "票面含 Percep.IVA 3%，但本单历史成本按净额×1.21 记录；保留旧成本口径",
    },
}

EVIDENCE = {
    "0004-00000925": {
        "cuit": "20-20645746-6",
        "cae": "86507524689221",
        "cae_venc": "",
        "evidence_source": "suppliers.md + 记录 bar（CUIT/CAE 为已有档案抄录）",
    }
}


def money(v):
    if v is None or v == "":
        return None
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return D(str(v))
    s = str(v).strip().replace("$", "").replace(" ", "")
    neg = s.startswith("-")
    s = s.lstrip("+-")
    if not s:
        return None
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    elif "." in s:
        parts = s.split(".")
        if len(parts) > 2 or len(parts[-1]) == 3:
            s = s.replace(".", "")
    d = D(s)
    return -d if neg else d


def fnum(v):
    return float(D(str(v)).quantize(D("0.01"))) if v is not None else None


def tax_rate_from_name(name):
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*%", str(name or ""))
    return float(m.group(1).replace(",", ".")) if m else None


def normalize_taxes(taxes):
    out = []
    for x in taxes or []:
        x = dict(x)
        if "tasa" not in x:
            rate = tax_rate_from_name(x.get("name"))
            if rate is not None:
                x["tasa"] = rate
        out.append(x)
    return out


def taxes_total(taxes):
    return sum((money(x.get("monto")) or D(0)) for x in (taxes or [])), None


def infer_factor(rec, meta_override=None):
    if rec.get("factor_override"):
        return rec["factor_coste"] if rec.get("factor_coste") is not None else 1.0
    if rec.get("ya_con_iva") is True:
        return 1.0
    if rec.get("tipo_doc") == "negro":
        return 1.0
    iva = money(rec.get("iva_pct"))
    if iva is not None:
        return float(D(1) + iva / D(100))
    return 1.0


def process():
    records = []
    for p in sorted(DOCS.glob("*.json")):
        if p.name.endswith(("_factura.json", "_imgs.json")):
            continue
        d = json.loads(p.read_text(encoding="utf-8"))
        records.append((p, d))
    by_name = {p.name: (p, d) for p, d in records}
    by_num = {str(d.get("numero")): (p, d) for p, d in records}

    # 1) 先处理原件
    for fp in sorted(DOCS.glob("*_factura.json")):
        try:
            f = json.loads(fp.read_text(encoding="utf-8"))
        except Exception:
            continue
        # 配对记录：优先同前缀文件，其次 numero
        rec_name = fp.name[:-len("_factura.json")] + ".json"
        rec_entry = by_name.get(rec_name)
        if rec_entry is None:
            rec_entry = by_num.get(str(f.get("numero")))
        rec = rec_entry[1] if rec_entry else None
        numero = str(f.get("numero") or (rec.get("numero") if rec else ""))
        if numero in META:
            kind, purchase, sid = META[numero]
        else:
            kind, purchase, sid = "pedido", False, "PEX_DELIVERY"

        f["schema_version"] = SCHEMA
        f["doc_kind"] = kind
        f["purchase_eligible"] = purchase
        f["supplier_id"] = sid
        if rec is not None:
            f.setdefault("supplier", rec.get("supplier"))
        if "taxes" not in f:
            f["taxes"] = normalize_taxes(f.get("impuestos") or [])
        else:
            f["taxes"] = normalize_taxes(f["taxes"])
        if numero == "0004-00000925":
            for k, v in EVIDENCE["0004-00000925"].items():
                f.setdefault(k, v)

        # 证据判定类型：保留旧值，但用证据补强
        if rec is not None:
            f["tipo_doc"] = rec.get("tipo_doc") or f.get("tipo_doc") or "negro"
        else:
            f.setdefault("tipo_doc", "negro")
        f["ya_con_iva"] = bool(rec.get("ya_con_iva", False) if rec else False)
        f["tax_status"] = ("iva_incluido" if f["ya_con_iva"] else
                           ("iva_discriminado" if f.get("taxes") else "sin_iva_discriminado"))

        # Carrefour：票面行含折扣后的 pu/subtotal；还原票面原价，并把折后值放 *_neto
        if sid == "CARREFOUR" and kind == "factura":
            gross_sum, net_sum = D(0), D(0)
            for ln in f.get("lineas", []):
                if "subtotal_neto" not in ln:
                    if "subtotal_impreso" in ln:
                        ln["subtotal_neto"] = ln.get("subtotal")
                        ln["pu_neto"] = ln.get("pu")
                        ln["subtotal"] = ln.get("subtotal_impreso")
                        ln["pu"] = ln.get("pu_impreso")
                        ln["bonif"] = 0
                gross_sum += money(ln.get("subtotal")) or D(0)
                net_sum += money(ln.get("subtotal_neto")) or D(0)
            neto_head = rec.get("neto") if rec and rec.get("neto") is not None else fnum(gross_sum)
            f["neto"] = fnum(neto_head)
            f["descuento_total"] = fnum(D(str(neto_head)) - (money(f.get("total")) or D(0)))
            f["taxes"] = []
            f["impuestos"] = []
            f["ya_con_iva"] = True
            f["tax_status"] = "iva_incluido"
        else:
            f.setdefault("descuento_total", 0)
            if f.get("neto") is None:
                f["neto"] = fnum(sum((money(l.get("subtotal")) or D(0)) for l in f.get("lineas", [])))
            # 已存在 neto 的，若为 Carrefour 之外且与行合计有分位差，保留票面净额（不覆盖）

        f["taxes_total"] = fnum(sum((money(x.get("monto")) or D(0)) for x in f.get("taxes", [])))
        if numero == "0652-00139036":
            f["excluir_de_productos"] = ["BONIF_NO_ROTURAS"]
        f.setdefault("total", None)
        fp.write_text(json.dumps(f, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    # 2) 再处理卡片记录
    for p, d in records:
        numero = str(d.get("numero"))
        # 先套手工缺失字段
        if numero in MANUAL:
            for k, v in MANUAL[numero].items():
                if k not in d or d.get(k) is None or k == "taxes":
                    d[k] = v
        if numero in META:
            kind, purchase, sid = META[numero]
        else:
            kind, purchase, sid = "presupuesto", False, "UNKNOWN"
        d["schema_version"] = SCHEMA
        d["doc_kind"] = kind
        d["purchase_eligible"] = purchase
        d["supplier_id"] = sid

        # 读取配对的已迁移原件
        fb = p.with_name(p.stem + "_factura.json")
        f = json.loads(fb.read_text(encoding="utf-8")) if fb.exists() else None

        # 类型/缺失字段
        if not d.get("tipo_doc"):
            d["tipo_doc"] = (f.get("tipo_doc") if f else None) or "negro"
        if d.get("iva_pct") is None:
            d["iva_pct"] = (f.get("iva_pct") if f else None)
        if d.get("iva_pct") is None:
            d["iva_pct"] = 21 if d["tipo_doc"] == "blanco" else 0
        if d.get("total") is None:
            d["total"] = d.get("total_factura") if d.get("total_factura") is not None else (f.get("total") if f else None)
        if d.get("neto") is None:
            d["neto"] = (f.get("neto") if f else None)
        if d.get("neto") is None and d.get("taxes"):
            d["neto"] = fnum((money(d["total"]) or D(0)) - sum((money(x.get("monto")) or D(0)) for x in d["taxes"]))

        if "taxes" not in d or not d.get("taxes"):
            if f and f.get("taxes"):
                d["taxes"] = normalize_taxes(f["taxes"])
            else:
                d["taxes"] = normalize_taxes(d.get("taxes") or [])
        else:
            d["taxes"] = normalize_taxes(d["taxes"])

        # 含税/成本倍率
        if sid == "CARREFOUR":
            d["ya_con_iva"] = True
            d["factor_coste"] = 1.0
            d["iva_legal_pct"] = 21
            d["iva_pct"] = 0
            d["tax_status"] = "iva_incluido"
            if f:
                d["descuento_total"] = fnum((money(d.get("neto")) or D(0)) - (money(d.get("total")) or D(0)))
                d["taxes"] = normalize_taxes(f.get("taxes") or [])
            else:
                d["descuento_total"] = fnum((money(d.get("neto")) or D(0)) - (money(d.get("total")) or D(0)))
        else:
            d.setdefault("ya_con_iva", False)
            if sid == "GRANIX":
                d["factor_coste"] = 1.28
                d["iva_legal_pct"] = 21
                d["iva_pct"] = 28
                d["tax_status"] = "iva_discriminado"
            elif numero in ("0005-00018804", "0007-00082472"):
                d["factor_coste"] = 1.21
                d["iva_legal_pct"] = 21
                d["iva_pct"] = 21
                d["tax_status"] = "iva_discriminado"
            else:
                d["iva_pct"] = float(d.get("iva_pct") or 0)
                d["factor_coste"] = infer_factor(d)
                d["factor_override"] = d.get("factor_override", "")
                if d.get("factor_override"):
                    d["factor_override"] = d["factor_override"] or "legacy_cost_basis_iva_only"
                legal = 21 if d["tipo_doc"] == "blanco" else 0
                if d["iva_pct"] == 28:
                    legal = 21
                d["iva_legal_pct"] = legal
                d["tax_status"] = ("iva_discriminado" if d["tipo_doc"] == "blanco" else "sin_iva_discriminado")
            d.setdefault("descuento_total", 0)
            if d.get("descuento_total") is None:
                d["descuento_total"] = 0

        # 旧黑单/白单的统一显示口径：iva_pct = (factor_coste-1)*100（0005/0007 例外仍是 21）
        d["tasa_costo_pct"] = fnum((D(str(d["factor_coste"])) - 1) * 100)
        if numero not in ("0005-00018804", "0007-00082472", "0003-00205880"):
            d["iva_pct"] = d["tasa_costo_pct"]
        else:
            d.setdefault("iva_pct", 21)

        # taxes_total / iva_monto
        d["taxes_total"] = fnum(sum((money(x.get("monto")) or D(0)) for x in d.get("taxes", [])))
        if d.get("iva_monto") is None:
            iva_rows = [x for x in d.get("taxes", []) if "IVA" in str(x.get("name", "")).upper() and "PERCEP" not in str(x.get("name", "")).upper()]
            if iva_rows:
                d["iva_monto"] = fnum(sum((money(x.get("monto")) or D(0)) for x in iva_rows))

        # 0005 旧记录的 items[].cost 记的是含税成本；迁移为乘倍率前净成本（只处理一次）
        if numero == "0005-00018804" and not d.get("items_cost_normalized"):
            fac = D(str(d.get("factor_coste") or "1.21"))
            for it in d.get("items", []):
                if it.get("cost") is not None:
                    it["cost"] = float((D(str(it["cost"])) / fac).quantize(D("0.000001")))
            d["items_cost_normalized"] = True

        # 逐项净成本合计：供记录内部核对；非商品行/服务费不摊入商品项
        d["neto_productos"] = fnum(sum((money(it.get("cost")) or D(0)) * (money(it.get("qty")) or D(0)) for it in d.get("items", [])))

        if numero == "0652-00139036":
            d["excluir_de_productos"] = ["BONIF_NO_ROTURAS"]
        if numero == "0003-00205880":
            for it in d.get("items", []):
                it.setdefault("unit", "件")
                it.setdefault("iva", 21)
                it.setdefault("margen", 50)
                it.setdefault("cat", "normal")
        if numero == "0001-00017551":
            for it in d.get("items", []):
                it.setdefault("margen", 0)

        # 费用/赠品等非商品行：从发票迁移 excluir_de_productos
        if f and f.get("excluir_de_productos"):
            d.setdefault("excluir_de_productos", f.get("excluir_de_productos"))

        # 类型证据状态
        if f:
            if f.get("cuit") and (f.get("cae") or f.get("cai")):
                d["tipo_doc_evidence"] = "complete"
            else:
                d["tipo_doc_evidence"] = "missing_evidence"
        else:
            d["tipo_doc_evidence"] = "missing_original"

        p.write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    return len(records)


if __name__ == "__main__":
    n = process()
    print(f"schema v{SCHEMA} 迁移完成，记录 {n} 份")
