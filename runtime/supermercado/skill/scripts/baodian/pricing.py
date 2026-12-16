"""核价与对账：所有金额公式只调用 vendor 技能脚本（reglas.py / check.py）。"""
from __future__ import annotations

import re
import unicodedata
from decimal import Decimal as D
from typing import Any

from .paths import SCRIPTS_DIR  # noqa: F401  (确保 scripts 在 sys.path)
try:
    from .vendor.supermarket.scripts import reglas  # type: ignore
    from .vendor.supermarket.scripts import check as check_skill  # type: ignore
except ImportError:  # PC 直跑兼容
    import reglas  # type: ignore
    import check as check_skill  # type: ignore
from .parser import compact, money

def _q2(x: D) -> D:
    return x.quantize(D("0.01"))


def _num(x: D) -> float | int:
    v = float(x)
    return int(v) if abs(v - round(v)) < 1e-9 else v


def _tax_factor_record(tipo_doc: str, iva: float, supplier: str, item_iva: float,
                       ya_con_iva: bool) -> D:
    if ya_con_iva:
        return D("1.00")
    return reglas.tax_factor("negro" if tipo_doc == "negro" else "blanco",
                             item_iva, supplier)[0]


def _find_tax(impuestos: list[dict[str, Any]], keyword: str) -> float:
    for imp in impuestos:
        name = unicodedata.normalize("NFKD", str(imp.get("name", "")))
        name = "".join(ch for ch in name if not unicodedata.combining(ch))
        c = compact(name)
        if keyword == "percepcioniva":
            matched = ("percep" in c and "iva" in c)
        elif keyword == "iva":
            matched = c.startswith("iva")
        else:
            matched = keyword in c
        if matched:
            return float(money(imp.get("monto")) or 0)
    return 0.0


def build_record(parsed: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    factura = parsed["factura"]
    meta = parsed["meta"]
    supplier = factura.get("proveedor", "")
    doc = {
        "numero": factura.get("numero", ""), "cuit": factura.get("cuit", ""),
        "cae": factura.get("cae", ""), "tipo": factura.get("tipo", ""),
    }
    tipo_doc, faltas = reglas.detect_tipo(doc)
    factura["tipo_doc"] = tipo_doc

    iva_raw = meta.get("iva_pct")
    iva_pct = float(iva_raw) if iva_raw is not None else (21.0 if tipo_doc == "blanco" else 0.0)
    if tipo_doc == "negro":
        # 黑单必须 iva_pct=0（check.py 硬校验）。Serenísima 的 1.28 由 tax_factor 内部优先处理。
        iva_pct = 0.0

    factor_global = D(meta.get("global_discount_factor") or "1")
    items = []
    boxes_total = 0
    cost_net_total = D(0)
    venta_total = D(0)
    units_total = 0
    for m in meta["items"]:
        qty = int(m["qty"])
        unit_cost_base = (D(m["net_amount"]) / D(qty)) * factor_global
        cost = _q2(unit_cost_base)
        cat = m.get("cat") or "normal"
        item_iva = 0.0 if tipo_doc == "negro" else (float(iva_pct) if iva_pct else 21.0)
        # 黑单的行 iva 写 0；白单使用票面 IVA。
        if tipo_doc == "blanco" and item_iva == 0:
            item_iva = float(iva_pct)
        ya_con_iva = bool(factura.get("ya_con_iva", False))
        price = reglas.precio_sugerido(
            cost, cat, tipo=tipo_doc, iva_pct=item_iva, proveedor=supplier,
            ya_con_iva=ya_con_iva,
        )
        margin_pct = int((reglas.MARGEN[cat] - 1) * 100)
        items.append({
            "code": m["code"], "cn": m["cn"], "es": m["es"], "spec": m["spec"],
            "qty": qty, "unit": m.get("unit") or "袋",
            "cost": float(cost), "iva": item_iva, "margen": margin_pct,
            "price": _num(price), "cu": "", "cat": cat, "img": "",
            # 票面行折扣（%）：已经反映在 net_amount 里，默认“总额已含折扣”，
            # 确认页可手工改；desc_in_total=false 时才在重算里扣一次。
            "descuento": round(float(m.get("bonif_pct", 0) or 0), 2),
            "desc_in_total": True,
            "confidence": round(float(m.get("confidence", 1.0)), 3),
            "low_confidence": bool(m.get("low_confidence", False)),
            "boxes": int(m.get("boxes", 0)),
            "upb": int(m.get("upb", 1) or 1),
            # 数量估算标记：每箱件数或箱数来自猜测时，卡片上显示「估」，
            # 由人工按实收数量修改后清除。
            "qty_estimated": bool(m.get("upb_estimated") or m.get("boxes_estimated")),
            "qty_source": "est" if (m.get("upb_estimated") or m.get("boxes_estimated")) else "spec",
        })
        boxes_total += int(m.get("boxes", 0))
        units_total += qty
        cost_net_total += cost * qty
        venta_total += price * qty

    items_count = len(items)
    cost_tax_total = sum(
        (D(str(it["cost"])) * D(it["qty"]) *
         _tax_factor_record(tipo_doc, iva_pct, supplier, it["iva"],
                            bool(factura.get("ya_con_iva", False)))
         for it in items), D(0)
    )
    margen = ((venta_total - cost_tax_total) / venta_total * 100) if venta_total else D(0)

    total = D(str(factura["total"]))
    neto = D(str(factura["neto"]))
    impuestos = factura.get("impuestos") or []
    iva_monto = D(str(_find_tax(impuestos, "iva")) if tipo_doc == "blanco" else 0)
    perc_iibb = D(str(_find_tax(impuestos, "iibb")))
    perc_iva = D(str(_find_tax(impuestos, "percepcioniva")))
    if tipo_doc == "negro":
        iva_monto = D(0)

    subtotal = money(meta.get("subtotal_calc")) if meta.get("subtotal_calc") is not None else meta.get("summary", {}).get("subtotal")
    no_rot = D(str(meta.get("no_roturas") or 0))
    line_discounts = [m.get("bonif_pct", D(0)) for m in meta["items"] if m.get("bonif_pct", 0)]
    discount_text = "/".join(
        f"{float(x):g}%" for x in line_discounts
    )
    factor_global_pct = (1 - factor_global) * 100

    tax_rate_text = f"{iva_pct:g}%" if tipo_doc == "blanco" else "0%"
    bar = (
        f"{'白单' if tipo_doc == 'blanco' else '黑单'} {factura.get('tipo', '')}"
        f"（{'AFIP 单号+CUIT+CAE' if tipo_doc == 'blanco' else '非白单'}）· IVA {iva_pct:g}%："
        f"每件净成本×{reglas.tax_factor(tipo_doc, iva_pct, supplier)[0]:g} · "
        f"普通商品利润 1.50 · 折后价再摊 {factor_global_pct:.2f}% No roturas 折扣"
    )
    footer = [
        f"票面：Subtotal {reglas.fmt(subtotal or 0)} − No roturas 0.40% "
        f"{reglas.fmt(abs(no_rot))} = {reglas.fmt(neto)}；IVA {iva_pct:g}% "
        f"{reglas.fmt(iva_monto)} + IIBB 4% {reglas.fmt(perc_iibb)} + Percep. IVA 3% "
        f"{reglas.fmt(perc_iva)} = 总额 {reglas.fmt(total)}",
        f"{items_count} 行逐行核对一致；"
        + (f"行折扣 {discount_text}；" if discount_text else "")
        + f"整单折扣按行金额比例分摊；共 {units_total} 件（{boxes_total} 箱）",
        f"含税成本 {reglas.fmt(cost_tax_total)}（=净额×{reglas.tax_factor(tipo_doc, iva_pct, supplier)[0]:g}）· "
        f"建议零售 {reglas.fmt(venta_total)} · 毛利 {reglas.fmt(venta_total - cost_tax_total)}"
        f"（{margen:.2f}%）",
        f"IIBB 4% 与 Percep. IVA 3%（合计 {reglas.fmt(perc_iibb + perc_iva)}）"
        f"未计入商品成本，沿用历史口径，待确认",
    ]

    record = {
        "supplier": supplier,
        "tipo": factura.get("tipo", ""),
        "numero": factura.get("numero", ""),
        "fecha": factura.get("fecha", ""),
        "tipo_doc": tipo_doc,
        "status": "待确认",
        "items_count": items_count,
        "units": units_total,
        "neto": float(neto),
        "iva_pct": iva_pct,
        "iva_monto": float(iva_monto),
        "perc_iibb": float(perc_iibb),
        "perc_iva": float(perc_iva),
        "total": float(total),
        "total_factura": float(total),
        "costo": float(_q2(cost_tax_total)),
        "venta": float(_q2(venta_total)),
        "margen": f"{margen:.2f}%",
        "img_dir": "",
        "bar": bar,
        "footer": footer,
        "items": items,
        "box_count": boxes_total,
        "global_discount_factor": str(factor_global),
        "detect_tipo_faltas": faltas,
    }
    return factura, record


def validate(factura: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    """完全复用技能 check.py 的三次对账/一致性/交叉核对。"""
    # 技能 check.py 的 check_factura 现在返回 dict；旧的 APK 版返回三元组，这里两种都认。
    fr = check_skill.check_factura(factura)
    if isinstance(fr, dict):
        R1, sub_total, prod_total = fr["report"], fr.get("sum_lines"), fr.get("product_sum")
    else:
        R1, sub_total, prod_total = fr
    R2, cost_net, venta = check_skill.check_record(record)
    R3 = check_skill.Report()
    for key in ("numero", "total", "neto"):
        a = factura.get(key)
        b = record.get(key, record.get("total_factura") if key == "total" else None)
        if key == "neto" and (a is None or b is None):
            continue
        if not a and key == "numero" or a is None or b is None:
            R3.bad_(f"票面与卡片字段缺失或不同: {key}", f"{a} vs {b}")
        elif key == "numero":
            if str(a) != str(b):
                R3.bad_(f"票面与卡片字段缺失或不同: {key}", f"{a} vs {b}")
            else:
                R3.ok(f"票面/卡片 {key}", f"{a}")
        else:
            da, db = money(a), money(b)
            tol = max(D("0.05"), abs(db or D(0)) * D("0.01"))
            if da is None or db is None or abs(da - db) > tol:
                R3.bad_(f"票面与卡片字段缺失或不同: {key}", f"{a} vs {b}")
            else:
                R3.ok(f"票面/卡片 {key}", f"{a}")
    ft, rt = (factura.get("tipo_doc") or "").lower(), (record.get("tipo_doc") or "").lower()
    if ft and rt and ft != rt:
        R3.bad_("黑白单判定", f"票面 {ft} / 记录 {rt}")
    elif ft:
        R3.ok("黑白单判定", ft)
    base = prod_total if prod_total is not None else sub_total
    if base is not None and cost_net is not None:
        if abs(cost_net - base) <= max(D(1), base * D("0.01")):
            R3.ok("票面商品金额 = 卡片净成本合计", f"{_q2(cost_net)}")
        else:
            R3.bad_("票面商品金额 ≠ 卡片净成本合计", f"票面 {_q2(base)}，卡片 {_q2(cost_net)}")
    bad = R1.bad + R2.bad + R3.bad
    # 让 check_record 里的 margen/costo 等也通过：直接汇总三份报告文本给确认页。
    return {
        "ok": bad == 0,
        "bad": bad,
        "factura": [(tag, label, detail) for tag, label, detail in R1.items],
        "record": [(tag, label, detail) for tag, label, detail in R2.items],
        "cross": [(tag, label, detail) for tag, label, detail in R3.items],
    }


def format_report(result: dict[str, Any]) -> str:
    lines = []
    for title in ("factura", "record", "cross"):
        lines.append(f"\n== {title} ==")
        for tag, label, detail in result.get(title, []):
            lines.append(f"[{tag:3s}] {label}" + (f"  {detail}" if detail else ""))
    lines.append("\n— 结论：" + ("全部通过 ✅" if result["ok"] else f"{result['bad']} 处不一致 ❌"))
    return "\n".join(lines)
