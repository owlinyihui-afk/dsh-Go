#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""单据核对器 v1.6 —— 票面三次对账 + 证据判定 + 卡片一致性 + 逐项交叉核对

用法：
  python3 scripts/check.py --factura 单据/<单>_factura.json
  python3 scripts/check.py 单据/<单>.json
  python3 scripts/check.py --factura F --record R
  python3 scripts/check.py --factura F --record R --quiet

v1.6 关键约定：
  - 金额核对的“硬错误”和“票面分位差”分开：绝对下限行 0.05 / 总额 0.10，
    另按参考金额 1%（上限1 ARS）取较大者（CHECK_REL_TOL 可覆盖比例）；容差内只记 INFO，不阻断入历史。
  - 记录必须有 schema_version/doc_kind/purchase_eligible/supplier_id/factor_coste/
    neto/descuento_total/taxes/iva_pct/tipo_doc；缺字段直接 BAD。
  - 黑白单优先按原件证据（票面大写 A+AFIP 单号+CUIT+CAE/CAI；缺 A 判黑）重新判定，再与记录申报比对。
  - 成本倍率使用显式 factor_coste；iva_pct 是派生显示值（(factor_coste-1)*100），
    iva_legal_pct 才是法定 IVA。黑单/Serenísima 不再靠改 iva_pct 表示经营倍率。
  - 采购记录做票面与卡片逐项核对：按编码/描述/顺序匹配，按全局折扣分摊系数比较行金额。

退出码：0 = 无硬错误；1 = 有 BAD。
"""
import json, os, re, sys, unicodedata
from decimal import Decimal as D
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from reglas import detect_tipo, SERENISIMA  # noqa: E402

SCHEMA_VERSION = "1.6"
LINE_TOL = D("0.05")
TOTAL_TOL = D("0.10")
# 金额容差 = 绝对下限 与 min(1 ARS, 参考金额 × 1%) 的较大者；可用 CHECK_REL_TOL 覆盖比例
REL_TOL = D(os.getenv("CHECK_REL_TOL", "0.01"))
PURCHASE_KINDS = {"factura", "remito", "recibo"}
REQUIRED_RECORD = ("schema_version", "doc_kind", "purchase_eligible", "supplier_id",
                   "supplier", "numero", "tipo_doc", "iva_pct", "iva_legal_pct",
                   "factor_coste", "neto", "descuento_total", "taxes", "taxes_total",
                   "total", "items")


def money(v):
    """阿根廷记法（点千分位、逗号小数）与普通小数都能解析。"""
    if v is None or v == "":
        return None
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return D(str(v))
    s = str(v).strip().replace("$", "").replace(" ", "").replace("\u00a0", "")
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


def q2(x):
    return x.quantize(D("0.01"))


def amt_tol(floor, *refs):
    """金额容差：绝对下限 floor 与 1% 相对容差的较大者。"""
    ref = max((abs(D(str(r))) for r in refs if r is not None), default=D(0))
    return max(D(floor), min(D("1.00"), ref * REL_TOL))


def norm_text(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def taxes_of(d):
    if "taxes" in d:
        return d.get("taxes") or []
    return d.get("impuestos") or []


def tax_sum(taxes):
    return sum((money(x.get("monto")) or D(0)) for x in taxes)


def is_serenisima(supplier_id="", supplier=""):
    text = (str(supplier_id or "") + " " + str(supplier or "")).lower().replace(" ", "")
    return any(k.replace(" ", "") in text for k in SERENISIMA)


def purchase_eligible(d):
    if "purchase_eligible" in d:
        return bool(d.get("purchase_eligible"))
    kind = str(d.get("doc_kind") or "").lower()
    return kind in PURCHASE_KINDS


class Report:
    def __init__(self):
        self.items = []
        self.bad = 0

    def ok(self, label, detail=""):
        self.items.append(("OK", label, detail))

    def bad_(self, label, detail=""):
        self.items.append(("BAD", label, detail))
        self.bad += 1

    def info(self, label, detail=""):
        self.items.append(("·", label, detail))

    def dump(self, title, quiet=False):
        if quiet:
            return self.bad == 0
        print(f"\n== {title} ==")
        for tag, label, detail in self.items:
            print(f"[{tag:3s}] {label}" + (f"  {detail}" if detail else ""))
        print("— 结论：" + ("全部通过（含容差内分位差）✅" if self.bad == 0 else f"{self.bad} 处硬错误 ❌"))
        return self.bad == 0


def check_factura(f):
    R = Report()
    lineas = f.get("lineas") or []
    if not lineas:
        R.bad_("票面没有 lineas", "无法对账")

    for key in ("schema_version", "doc_kind", "purchase_eligible", "supplier_id",
                "tipo_doc", "neto", "descuento_total", "total", "taxes"):
        if key not in f:
            R.bad_("原件缺 v1.6 字段", key)

    excluir = set(f.get("excluir_de_productos") or [])
    sum_sub = D(0)
    for i, ln in enumerate(lineas, 1):
        code = ln.get("code") or f"#{i}"
        sub = money(ln.get("subtotal"))
        if sub is None:
            R.bad_(f"{code} 缺小计", ln.get("desc", ""))
            continue
        sum_sub += sub
        if ln.get("exempt"):
            R.info(f"{code} 跳过公式核对", str(ln["exempt"]))
            continue
        qty, pu, bon = money(ln.get("qty")), money(ln.get("pu")), money(ln.get("bonif")) or D(0)
        if qty is None or pu is None:
            R.bad_(f"{code} 缺数量或单价", "")
            continue
        base = qty * pu
        after = base * (1 - bon / D(100))
        diff = abs(q2(after) - q2(sub))
        if q2(after) == q2(sub):
            R.ok(f"{code} 行金额", f"{qty}×{pu}×(1-{bon}%)={q2(after)} ≈ {q2(sub)}")
        elif diff <= amt_tol(LINE_TOL, sub, after):
            R.info(f"{code} 行金额容差内", f"算得 {q2(after)}，票面 {q2(sub)}，差 {q2(diff)}（1%容差内）")
        elif q2(base) == q2(sub):
            R.info(f"{code} 行金额＝原价", f"{qty}×{pu}={q2(base)}（%BONIF {bon} 未进小计）")
        else:
            R.bad_(f"{code} 行金额不符", f"算得 {q2(after)}（原价 {q2(base)}），票面 {q2(sub)}")

    neto_ticket = money(f.get("neto"))
    if neto_ticket is None:
        neto = sum_sub
        R.info("票面无净额", f"以行合计 {q2(sum_sub)} 作净额")
    else:
        neto = neto_ticket
        if q2(sum_sub) == q2(neto):
            R.ok("小计之和 = 净额", f"{q2(sum_sub)}")
        elif abs(sum_sub - neto) <= amt_tol(TOTAL_TOL, sum_sub, neto):
            R.info("小计之和 ≈ 净额（容差内）", f"行合计 {q2(sum_sub)}，票面净额 {q2(neto)}，差 {q2(sum_sub-neto)}")
        else:
            R.bad_("小计之和 ≠ 净额", f"行合计 {q2(sum_sub)}，票面净额 {q2(neto)}，差 {q2(sum_sub - neto)}")

    taxes = taxes_of(f)
    sum_imp = tax_sum(taxes)
    descuento = money(f.get("descuento_total")) or D(0)
    base_costo = neto - descuento
    total = money(f.get("total"))
    if total is None:
        R.bad_("缺票面总额")
    else:
        calc = base_costo + sum_imp
        if q2(calc) == q2(total):
            R.ok("净额−整单折扣+税费 = 总额", f"{q2(calc)}")
        elif abs(calc - total) <= amt_tol(TOTAL_TOL, calc, total):
            R.info("净额−整单折扣+税费 ≈ 总额（容差内）",
                   f"算得 {q2(calc)}，票面 {q2(total)}，差 {q2(total-calc)}")
        else:
            R.bad_("净额−整单折扣+税费 ≠ 总额",
                   f"算得 {q2(calc)}，票面 {q2(total)}，差 {q2(total-calc)}")

    if not taxes:
        R.info("票面无税分项", "是否含税由 tax_status/ya_con_iva 说明，成本倍率按记录 factor_coste")
    if f.get("excluir_de_productos"):
        R.info("非商品行已剔除", ", ".join(sorted(excluir)) if excluir else "仅声明未列编码")

    product_lines = []
    for ln in lineas:
        code = ln.get("code") or ""
        if code and code in excluir:
            continue
        product_lines.append(ln)
    product_sum = sum((money(ln.get("subtotal")) or D(0)) for ln in product_lines)
    return {
        "report": R,
        "sum_lines": sum_sub,
        "neto": neto,
        "descuento_total": descuento,
        "taxes": taxes,
        "taxes_total": sum_imp,
        "total": total,
        "base_costo": base_costo,
        "product_lines": product_lines,
        "product_sum": product_sum,
    }


def _expected_factor(r):
    """从证据字段推导应使用的成本倍率。返回 (factor, reason) 或 (None, 原因)。"""
    if r.get("factor_override"):
        return None, "factor_override=" + str(r.get("factor_override"))
    if r.get("ya_con_iva") is True:
        return D("1.00"), "票面已含税"
    tipo = str(r.get("tipo_doc") or "").lower()
    if is_serenisima(r.get("supplier_id"), r.get("supplier")):
        return D("1.28"), "Serenísima 系固定 1.28"
    if tipo == "negro":
        return D("1.00"), "黑单不加税"
    if tipo == "blanco":
        neto = money(r.get("neto"))
        taxes_total = money(r.get("taxes_total"))
        if neto and neto > 0 and taxes_total is not None and taxes_total > 0:
            return D(1) + taxes_total / neto, "1+票面税费合计/净额"
        legal = money(r.get("iva_legal_pct"))
        if legal is not None and legal > 0:
            return D(1) + legal / 100, "白单无税费分项，按 iva_legal_pct 兜底"
        return None, "白单无税分项且无法定税率：以记录 factor_coste 为准，须待确认"
    return None, f"未知 tipo_doc={tipo!r}"


def check_record(r):
    R = Report()
    items = r.get("items") or []
    if not items:
        R.bad_("记录没有 items", "")

    for key in REQUIRED_RECORD:
        if key not in r:
            R.bad_("记录缺 v1.6 字段", key)

    tipo_doc = str(r.get("tipo_doc") or "").lower()
    if tipo_doc not in ("blanco", "negro"):
        R.bad_("tipo_doc 异常", str(r.get("tipo_doc")))

    iva = money(r.get("iva_pct"))
    if iva is None:
        R.bad_("缺 iva_pct", "v1.6 必须显式填写")
    factor_rec = money(r.get("factor_coste"))
    if factor_rec is None or factor_rec <= 0:
        R.bad_("缺/非法 factor_coste", str(r.get("factor_coste")))
        factor_rec = D(1)

    iva_legal = money(r.get("iva_legal_pct"))
    if tipo_doc == "negro" and not r.get("ya_con_iva") and iva_legal not in (None, D(0)):
        R.bad_("黑单法定 IVA 应记 0", f"iva_legal_pct={r.get('iva_legal_pct')}")

    # factor_coste 必须与证据一致；iva_pct 必须等于派生显示值
    try:
        expected, why = _expected_factor(r)
        if expected is None:
            R.info("成本倍率采用显式值", f"factor_coste={factor_rec}（{why}）")
        elif abs(factor_rec - expected) <= D("0.002"):
            R.ok("成本倍率", f"factor_coste={factor_rec}（{why}）")
        else:
            R.bad_("成本倍率与证据不符", f"factor_coste={factor_rec}，按证据应为 {expected:.4f}（{why}）")
    except Exception as e:
        R.bad_("成本倍率推导异常", str(e))

    if iva is not None:
        derived = (factor_rec - 1) * 100
        if abs(iva - derived) <= D("0.02"):
            R.ok("iva_pct 显示口径", f"(factor_coste-1)×100={derived.quantize(D('0.01'))}%")
        else:
            R.bad_("iva_pct 与 factor_coste 不一致", f"iva_pct={iva}，派生应为 {derived.quantize(D('0.01'))}%")

    # 税费合计
    taxes = taxes_of(r)
    ts = tax_sum(taxes) if taxes else D(0)
    st = money(r.get("taxes_total"))
    if st is None:
        R.bad_("缺 taxes_total", "")
    elif taxes and abs(st - ts) > amt_tol(TOTAL_TOL, st, ts):
        R.bad_("taxes_total 与 taxes 合计不符", f"写 {q2(st)}，分项合计 {q2(ts)}")
    else:
        R.ok("税费合计", f"{q2(st) if st is not None else q2(ts)}")

    # 内部总额：neto - 整单折扣 + 附加税费 = total
    neto = money(r.get("neto"))
    desc = money(r.get("descuento_total")) or D(0)
    total = money(r.get("total"))
    if neto is not None and total is not None and st is not None:
        calc = neto - desc + st
        if abs(calc - total) <= amt_tol(TOTAL_TOL, calc, total):
            R.ok("记录总额", f"{q2(neto)}−{q2(desc)}+{q2(st)}={q2(calc)} ≈ {q2(total)}")
        else:
            R.bad_("记录总额不符", f"算得 {q2(calc)}，记录 {q2(total)}，差 {q2(total-calc)}")

    cost_net = D(0)
    cost_total = D(0)
    venta = D(0)
    units = D(0)
    for i, it in enumerate(items, 1):
        code = it.get("code") or f"L{i:02d}"
        vals = {}
        for key in ("cost", "qty", "price"):
            v = money(it.get(key))
            if v is None or not v.is_finite():
                R.bad_("商品字段异常", f"{code} {key}={it.get(key)!r}")
                v = D(0)
            vals[key] = v
        if vals["cost"] < 0 or vals["price"] < 0:
            R.bad_("商品字段为负", f"{code} cost={vals['cost']} price={vals['price']}")
        if vals["qty"] == 0:
            R.info("零数量行", f"{code}（价目单/报价单可合法为 0）")
        elif vals["qty"] < 0:
            R.info("负数量行（退货）", f"{code} qty={vals['qty']}")
        it_factor = money(it.get("factor_coste"))
        if it_factor is None:
            it_factor = factor_rec
        if it_factor <= 0:
            R.bad_("商品成本倍率非法", f"{code} factor_coste={it_factor}")
            it_factor = factor_rec
        cost_net += vals["cost"] * vals["qty"]
        cost_total += vals["cost"] * vals["qty"] * it_factor
        venta += vals["price"] * vals["qty"]
        units += vals["qty"]

    # neto_productos（逐项净成本合计）优先，避免非商品行被误判
    np_base = money(r.get("neto_productos"))
    if np_base is None:
        R.info("记录缺 neto_productos", "退回按 items 合计自检")
        np_base = cost_net
    tol_base = max(D("0.50"), D("0.01") * abs(units) + D("0.05"), amt_tol(D("0.50"), np_base, cost_net))
    if abs(cost_net - np_base) <= tol_base:
        R.ok("items 净成本合计", f"{q2(cost_net)} ≈ neto_productos {q2(np_base)}（单位成本分位容差 {q2(tol_base)}）")
    else:
        R.bad_("items 净成本合计不符", f"items {q2(cost_net)}，neto_productos {q2(np_base)}，差 {q2(cost_net-np_base)}")

    if r.get("costo") is not None:
        cost_stated = money(r.get("costo"))
        tol_cost = max(D("0.50"), D("0.01") * abs(units) + D("0.05"), amt_tol(D("0.50"), cost_total, cost_stated))
        if cost_stated is not None and abs(cost_total - cost_stated) <= tol_cost:
            R.ok("含税成本", f"{q2(cost_total)} ≈ {q2(cost_stated)}（逐项分位容差 {q2(tol_cost)}）")
        else:
            R.bad_("含税成本不符", f"按 items×factor 算得 {q2(cost_total)}，记录写 {q2(cost_stated) if cost_stated is not None else '空'}")

    if r.get("venta") is not None:
        venta_stated = money(r.get("venta"))
        if venta_stated is not None and abs(venta - venta_stated) <= amt_tol(D(1), venta, venta_stated):
            R.ok("建议零售合计", f"{q2(venta)}")
        else:
            R.bad_("建议零售不符", f"按 items 算得 {q2(venta)}，记录写 {q2(venta_stated) if venta_stated is not None else '空'}")

    units_stated = money(r.get("units"))
    if units_stated is not None:
        if abs(units - units_stated) <= D("0.001"):
            R.ok("件数", str(units))
        else:
            R.bad_("件数不符", f"按 items 算得 {units}，记录写 {r.get('units')}")

    if r.get("items_count") is not None and int(r["items_count"]) != len(items):
        R.bad_("行数不符", f"items {len(items)}，记录 {r['items_count']}")

    if r.get("margen") and r.get("costo") and r.get("venta"):
        c, v = money(r["costo"]), money(r["venta"])
        if c is not None and v and v != 0:
            calc = (v - c) / v * 100
            stated = money(str(r["margen"]).replace("%", ""))
            if stated is not None and abs(calc - stated) <= D("0.05"):
                R.ok("毛利率", f"{q2(calc)}%")
            else:
                R.bad_("毛利率不符", f"算得 {q2(calc)}%，记录写 {q2(stated) if stated is not None else '空'}%")

    return R, cost_net, venta


def _match_items(lines, items):
    """按编码、描述、最后按顺序匹配票面行与卡片项。返回 [(line, item or None)]。"""
    used = set()
    pairs = []
    norm_items = [(norm_text(it.get("es", "")), norm_text(it.get("cn", ""))) for it in items]
    for li, ln in enumerate(lines):
        code = str(ln.get("code") or "").strip().lower()
        chosen = None
        if code:
            for ii, it in enumerate(items):
                if ii not in used and str(it.get("code") or "").strip().lower() == code:
                    chosen = ii
                    break
        if chosen is None:
            desc = norm_text(ln.get("desc", ""))
            if desc:
                for ii, (es, cn) in enumerate(norm_items):
                    if ii in used:
                        continue
                    if desc and (desc == es or desc in es or es in desc or desc == cn):
                        chosen = ii
                        break
        if chosen is None:
            for ii in range(min(len(items), len(lines))):
                if ii not in used and ii == li:
                    chosen = ii
                    break
        if chosen is None:
            for ii in range(len(items)):
                if ii not in used:
                    chosen = ii
                    break
        if chosen is not None:
            used.add(chosen)
            pairs.append((ln, items[chosen]))
        else:
            pairs.append((ln, None))
    return pairs, [ii for ii in range(len(items)) if ii not in used]


def cross_check(fr, rr, fact_summary):
    """票面与卡片：字段一致、黑白单证据重判、票面逐行 vs 卡片逐项。"""
    R = Report()
    f, r = fr, rr
    f_num, r_num = str(f.get("numero") or "").strip(), str(r.get("numero") or "").strip()
    if f_num and r_num and f_num != r_num:
        R.bad_("单号不符", f"票面 {f_num}，卡片 {r_num}")
    else:
        R.ok("单号一致", r_num)

    for key in ("total", "neto"):
        a, b = money(f.get(key)), money(r.get(key))
        if a is None or b is None:
            continue
        if abs(a - b) <= amt_tol(TOTAL_TOL, a, b):
            if q2(a) == q2(b):
                R.ok(f"{key} 一致", f"{q2(a)}")
            else:
                R.info(f"{key} 分位差", f"票面 {q2(a)}，卡片 {q2(b)}，差 {q2(b-a)}（容差内）")
        else:
            R.bad_(f"{key} 不一致", f"票面 {q2(a)}，卡片 {q2(b)}，差 {q2(b-a)}")

    desc_f, desc_r = money(f.get("descuento_total")) or D(0), money(r.get("descuento_total")) or D(0)
    if abs(desc_f - desc_r) > amt_tol(TOTAL_TOL, desc_f, desc_r):
        R.bad_("整单折扣不一致", f"票面 {q2(desc_f)}，卡片 {q2(desc_r)}")
    else:
        R.ok("整单折扣一致", q2(desc_r))

    taxes_f = tax_sum(taxes_of(f))
    taxes_r = money(r.get("taxes_total"))
    if taxes_r is not None:
        if abs(taxes_f - taxes_r) > amt_tol(TOTAL_TOL, taxes_f, taxes_r):
            R.bad_("税费合计不一致", f"票面 {q2(taxes_f)}，卡片 {q2(taxes_r)}")
        else:
            R.ok("税费合计一致", q2(taxes_r))

    ft, rt = str(f.get("tipo_doc") or "").lower(), str(r.get("tipo_doc") or "").lower()
    if ft and rt and ft != rt:
        R.bad_("黑白单申报不一致", f"票面 {ft}，卡片 {rt}")
    elif ft:
        R.ok("黑白单申报一致", ft)

    # 证据重判：只要原件自称/存有票据字段，就用 detect_tipo 复核
    if ft in ("blanco", "negro") and f.get("numero"):
        inferred, faltas = detect_tipo(f)
        if inferred != ft:
            R.bad_("黑白单证据与申报不符", f"申报 {ft}，按单号/CUIT/CAE 证据判 {inferred}（{'; '.join(faltas)}）")
        else:
            R.ok("黑白单证据复核", f"{inferred}（{'; '.join(faltas) if faltas else '单号+CUIT+CAE/CAI 齐全'}）")

    # 逐项核对（先检查行数；非采购单据行数不一致只作 INFO）
    prod_lines = fact_summary["product_lines"]
    items = r.get("items") or []
    purchase = purchase_eligible(r)
    if len(prod_lines) != len(items):
        msg = f"票面商品行 {len(prod_lines)}，卡片 items {len(items)}"
        if purchase:
            R.bad_("票面与卡片商品行数不一致", msg)
        else:
            R.info("非采购单据行数不同，跳过逐项核对", msg)
        return R

    if not prod_lines:
        return R

    product_sum = fact_summary["product_sum"]
    base_cost = fact_summary["base_costo"]
    if product_sum == 0:
        R.bad_("票面商品行合计为 0", "无法分摊全局折扣")
        return R
    factor_alloc = base_cost / product_sum
    pairs, unmatched = _match_items(prod_lines, items)
    if unmatched:
        R.bad_("卡片有未匹配商品项", f"{len(unmatched)} 项")
    tol_sum = max(D("0.50"), D("0.005") * abs(sum((money(it.get("qty")) or D(0)) for it in items)),
                  amt_tol(D("0.50"), base_cost))
    sum_actual = D(0)
    for ln, it in pairs:
        if it is None:
            R.bad_("票面行未匹配卡片项", str(ln.get("code") or ln.get("desc") or ""))
            continue
        qty = money(it.get("qty")) or D(0)
        cost = money(it.get("cost")) or D(0)
        actual = cost * qty
        sum_actual += actual
        expected = (money(ln.get("subtotal")) or D(0)) * factor_alloc
        tol_line = max(D("0.10"), D("0.01") * abs(qty) + D("0.05"),
                       amt_tol(D("0.10"), expected, actual))
        code = str(ln.get("code") or it.get("code") or "?")
        if abs(actual - expected) <= tol_line:
            if abs(actual - expected) > D("0.01"):
                R.info(f"{code} 逐项分位/分摊差", f"票面分摊 {q2(expected)}，卡片 {q2(actual)}")
        else:
            R.bad_(f"{code} 逐项金额不符", f"票面行 {q2(ln.get('subtotal') or 0)}×分摊 {factor_alloc:.6f}={q2(expected)}，卡片 cost×qty={q2(actual)}")

    if abs(sum_actual - base_cost) > tol_sum:
        R.bad_("逐项合计 ≠ 票面商品净额", f"卡片合计 {q2(sum_actual)}，票面 {q2(base_cost)}，差 {q2(sum_actual-base_cost)}")
    else:
        R.ok("逐项合计 = 票面商品净成本", f"{q2(sum_actual)} ≈ {q2(base_cost)}（容差 {q2(tol_sum)}）")
    return R


def main(argv):
    args = {"--factura": None, "--record": None}
    rest = []
    quiet = "--quiet" in argv
    it = iter([a for a in argv if a != "--quiet"])
    for a in it:
        if a in args:
            args[a] = next(it, None)
        else:
            rest.append(a)
    if not args["--factura"] and not args["--record"]:
        if not rest:
            if not quiet:
                print(__doc__)
            return 2
        args["--record"] = rest[0]

    f = {}
    bad = 0
    fact_summary = None
    if args["--factura"]:
        f = json.load(open(args["--factura"], encoding="utf-8"))
        fact_summary = check_factura(f)
        if not fact_summary["report"].dump(f"票面 {f.get('numero','')} 三次对账", quiet=quiet):
            bad += fact_summary["report"].bad
    if args["--record"]:
        r = json.load(open(args["--record"], encoding="utf-8"))
        R, cost_net, venta = check_record(r)
        if not R.dump(f"卡片 {r.get('numero','')} 内部一致性", quiet=quiet):
            bad += R.bad
        if args["--factura"]:
            R2 = cross_check(f, r, fact_summary)
            if not R2.dump("票面与卡片交叉核对", quiet=quiet):
                bad += R2.bad

    if not quiet:
        print()
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
