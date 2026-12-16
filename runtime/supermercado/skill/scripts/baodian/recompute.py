"""确认页手工修改后的重算：仍然只调用 reglas.py / check.py。"""
from __future__ import annotations

import copy
from decimal import Decimal as D
from typing import Any, Iterable

from .paths import SCRIPTS_DIR  # noqa: F401
try:
    from .vendor.supermarket.scripts import reglas  # type: ignore
except ImportError:
    import reglas  # type: ignore
from .pricing import _num, _q2, _tax_factor_record, validate


def _dec(value: Any, default: str = "0") -> D:
    try:
        return D(str(value).replace(",", "")) if value not in (None, "") else D(default)
    except Exception:
        return D(default)


def recompute_record(record: dict[str, Any], recalc_codes: Iterable[str] | None = None) -> dict[str, Any]:
    rec = copy.deepcopy(record)
    recalc = {str(c) for c in (recalc_codes or [])}
    tipo_doc = (rec.get("tipo_doc") or "blanco").lower()
    iva_pct = float(rec.get("iva_pct") or 0)
    supplier = rec.get("supplier") or ""
    items = rec.get("items") or []

    for it in items:
        qty = _dec(it.get("qty"))
        if qty <= 0:
            qty = D(1)
            it["qty_estimated"] = True
            it["qty_source"] = "fallback"
        cost = _dec(it.get("cost"))
        price = _dec(it.get("price"))
        it["qty"] = _num(qty)
        # 用户在商品卡输入“总额”后，line_total 保存票面行金额，成本按总额÷数量反推，
        # 保留足够精度，避免四舍五入后行成本与输入的总额差几分钱。
        # 折扣只扣一次：desc_in_total=true 表示“总额”已含折扣（默认），
        # 折扣只做记录、不再从成本里扣；false 表示“总额”是折前价，按折扣扣一次。
        d_pct = _dec(it.get("descuento"))
        if d_pct < 0:
            d_pct = D(0)
        if d_pct > 100:
            d_pct = D(100)
        it["descuento"] = _num(d_pct)
        desc_in_total = bool(it.get("desc_in_total", True))
        it["desc_in_total"] = desc_in_total
        keep = D(1) if desc_in_total else (D(1) - d_pct / D(100))
        if it.get("line_total") is not None and qty > 0:
            # 折扣只作用在“总额(折前价)”上；直接手改的“成本”按最终成本处理，
            # 不再乘折扣，避免同一次折扣被算两遍。
            cost = (_dec(it.get("line_total")) * keep) / qty
            it["cost"] = float(cost)
        else:
            it["cost"] = float(_q2(cost))
        if str(it.get("code")) in recalc:
            cat = it.get("cat") or "normal"
            if cat not in reglas.MARGEN:
                cat = "normal"
            item_iva = 0 if tipo_doc == "negro" else (float(it.get("iva")) if it.get("iva") is not None else iva_pct)
            # 商品卡可修改“利润%”：优先用该行自己的 margen；缺失时回落类别默认利润。
            if it.get("margen") is None:
                it["margen"] = int((reglas.MARGEN[cat] - D(1)) * D(100))
            profit = _dec(it.get("margen"))
            if bool(rec.get("ya_con_iva", False)) or tipo_doc == "negro" or item_iva == 0:
                factor = D(1)
            else:
                try:
                    factor = reglas.tax_factor(tipo_doc, item_iva, supplier)[0]
                except Exception:
                    factor = D(1) + D(str(item_iva)) / D(100)
            new_price = reglas.round_bai(
                D(str(it["cost"])) * factor * (D(1) + profit / D(100))
            )
            it["price"] = _num(new_price)
        elif price < 0:
            it["price"] = 0
        else:
            it["price"] = _num(_q2(price))
        it["iva"] = 0 if tipo_doc == "negro" else (float(it.get("iva")) if it.get("iva") is not None else iva_pct)

    units = sum(_dec(it.get("qty")) for it in items)
    box_total = sum(_dec(it.get("boxes")) for it in items)
    venta = sum(_dec(it.get("price")) * _dec(it.get("qty")) for it in items)
    costo = sum(
        _dec(it.get("cost")) * _dec(it.get("qty")) *
        _tax_factor_record(tipo_doc, iva_pct, supplier, float(it.get("iva") or 0),
                           bool(rec.get("ya_con_iva", False)))
        for it in items
    )
    rec["items_count"] = len(items)
    rec["units"] = _num(units)
    rec["box_count"] = _num(box_total)
    rec["costo"] = float(_q2(costo))
    rec["venta"] = float(_q2(venta))
    rec["margen"] = f"{((venta - costo) / venta * 100) if venta else D(0):.2f}%"
    if "total" in rec:
        rec["total_factura"] = rec["total"]
    rec["status"] = "待确认"
    return rec


def compare_with_original(record: dict[str, Any], original: dict[str, Any]) -> bool:
    if not original:
        return True
    for key in ("supplier", "tipo", "numero", "fecha", "neto", "iva_pct", "iva_monto", "total"):
        if str(record.get(key)) != str(original.get(key)):
            return True
    a_items = record.get("items") or []
    b_items = original.get("items") or []
    if len(a_items) != len(b_items):
        return True
    for a, b in zip(a_items, b_items):
        for key in ("qty", "cost", "price", "descuento"):
            if abs(float(a.get(key) or 0) - float(b.get(key) or 0)) > 1e-9:
                return True
        if bool(a.get("desc_in_total", True)) != bool(b.get("desc_in_total", True)):
            return True
    return False


def evaluate(factura: dict[str, Any], record: dict[str, Any], original: dict[str, Any]) -> dict[str, Any]:
    manual = compare_with_original(record, original)
    result = validate(factura, record)
    # validate 的 cross 部分含“票面净成本合计”核对；手工改数量/成本后它必然变化。
    # 出卡门槛：票面三次对账 + 卡片内部一致性；人工改动时允许 cross 不一致并显式标注。
    bad_factura = sum(1 for t, _, _ in result["factura"] if t == "BAD")
    bad_record = sum(1 for t, _, _ in result["record"] if t == "BAD")
    bad_cross = sum(1 for t, _, _ in result["cross"] if t == "BAD")
    # cross 里除“商品金额=净成本合计”以外的字段/黑白单错误仍必须为 0
    cross_bad_labels = [label for t, label, _ in result["cross"] if t == "BAD"]
    blocking_cross = [x for x in cross_bad_labels if not x.startswith("票面商品金额")]
    ticket_ok = bad_factura == 0
    record_ok = bad_record == 0
    can_render = ticket_ok and record_ok and not blocking_cross
    if can_render and not manual and bad_cross:
        # 未改动时 cross 也必须全部通过
        can_render = False
    result.update({
        "manual_adjusted": bool(manual),
        "ticket_ok": ticket_ok,
        "record_ok": record_ok,
        "bad_factura": bad_factura,
        "bad_record": bad_record,
        "bad_cross": bad_cross,
        "blocking_cross": blocking_cross,
        "can_render": can_render,
        "suggested_status": "人工确认" if manual and can_render else ("对账一致" if can_render else "待确认"),
    })
    return result
