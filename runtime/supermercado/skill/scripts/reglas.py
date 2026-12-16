#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
阿根廷超市报单核价器 v1.6
精确十进制；只在最终售价按百位“三舍四入”取整。

规则优先级
  税/成本倍率：Serenísima 系供应商 → 1.28；否则取票面 IVA（21%→1.21，10,5%→1.105）；
              无 IVA 分项 → 待确认（不默认 21%）；黑单 → 1.00（不加税）。
              说明：这是老板的现金成本倍率；税法上 RI 的进项与预缴可抵，见 02_阿根廷税务规则.md。
  利润倍率：普通 1.50 / 卫生巾 1.60 / 香烟 1.28 / 乳制品 1.40 / 冷藏杯装甜点 1.40 /
            冰淇淋 1.50 / 冷冻品 1.50 / 葡萄酒（红酒）1.40 / 啤酒 1.45

用法
  python3 reglas.py 3657.95 lacteo --iva 21 --proveedor Borati
  python3 reglas.py 2215.84 lacteo --iva 21 --detalle
  python3 reglas.py --caja 12 6     # 1箱12包×每包6件 = 72 件
"""
from decimal import Decimal as D, getcontext
import sys, re, json
from pathlib import Path

getcontext().prec = 28

RULES = json.loads((Path(__file__).resolve().parent.parent / "rules/pricing.json").read_text())
MARGEN = {k: D(v) for k, v in RULES["markup_factors"].items()}
IVA_TASA = {D("21"): D("1.21"), D("10.5"): D("1.105"),
            D("28"): D("1.28")}   # 老板指定核算倍率 28%（非票面 IVA 税率；如 GRANIX 0652-00139036）
SERENISIMA = ("serenisima", "serenísima", "mastellone", "la serenisima", "la serenísima")


def round_bai(x):
    """百位三舍四入：余数 <40 向下，>=40 向上。3639→3600，3640→3700，4140→4200"""
    x = D(x)
    base = int(x // 100) * 100
    return base + 100 if (x - base) >= RULES["round_threshold"] else base


# ── 黑白单判定（v1.4 新增）：先判单，再套税率 ─────────────────
AFIP_RE = re.compile(r"^\d{4}-\d{8}$")

BLACK_LEGENDS = ("no valido como factura", "no válido como factura",
                 "remito interno", "sin factura", "documento no valido",
                 "presupuesto", "presupuesto interno")


def detect_tipo(doc):
    """判定黑单/白单。白单必须 ①票面大写 A（Factura A）②AFIP 单号 ③CUIT ④CAE/CAI
    四项齐全，缺一即黑单（老板口径 2026-12-16：没有大写 A 一律判黑）。

    返回 (tipo, faltas)：tipo = "blanco" | "negro"；faltas 是判黑的证据清单。
    """
    d = doc or {}
    num = str(d.get("numero") or "").replace(" ", "")
    txt = " ".join(str(d.get(k) or "") for k in ("tipo", "leyenda", "obs", "bar")).lower()
    faltas = []
    letra_txt = (str(d.get("tipo") or "") + " " + str(d.get("letra") or "")).upper()
    if not re.search(r"(?<![A-Za-z])A(?![A-Za-z])", letra_txt):
        faltas.append("票面无大写 A（非 Factura A）")
    if not AFIP_RE.match(num):
        faltas.append(f"单号「{num or '空'}」非 AFIP 格式 0000-00000000")
    if not str(d.get("cuit") or "").strip():
        faltas.append("无 CUIT")
    if not str(d.get("cae") or d.get("cai") or "").strip():
        faltas.append("无 CAE/CAI")
    for m in BLACK_LEGENDS:
        if m in txt:
            faltas.append(f"票面印「{m}」")
            break
    return ("blanco" if not faltas else "negro", faltas)


def factor_por_tipo(doc, iva_pct=None, proveedor=""):
    """一步到位：判单 → 选税率。白单按票面 IVA，黑单 ×1.00。"""
    tipo, faltas = detect_tipo(doc)
    letra_falta = any("大写 A" in x for x in faltas)
    if (tipo == "negro" and not letra_falta
            and not any(m in " ".join(str(doc.get(k) or "") for k in ("tipo", "leyenda", "obs", "bar")).lower() for m in BLACK_LEGENDS)):
        raise ValueError("证据不足：不得自动认定无税")
    f, razon = tax_factor(tipo, iva_pct, proveedor)
    return tipo, f, razon, faltas


def tax_factor(tipo="blanco", iva_pct=None, proveedor=""):
    prov = (proveedor or "").lower().replace(" ", "")
    if any(k.replace(" ", "") in prov for k in SERENISIMA):
        return D("1.28"), "Serenísima 系供应商固定 1.28"
    if tipo == "negro":
        return D("1.00"), "黑单不加税"
    if iva_pct is None:
        raise ValueError("票面无 IVA 分项：先确认税率/是否免征，不得默认 21%")
    t = D(str(iva_pct))
    if t not in IVA_TASA:
        raise ValueError(f"票面 IVA {iva_pct}% 不在规则内，需确认后再算")
    return IVA_TASA[t], f"票面 IVA {iva_pct}%"



def tasa_efectiva(neto, impuestos):
    """票面税费合计税率（%）= (IVA + IIBB + Percepción IVA + 其他预扣) ÷ 净额 × 100。
    老板定（2026-12-14，GRANIX 0652-00139036）：税费分项全部相加作为核算税/成本倍率，
    净额×(1+合计%) 应≈票面总额；成本倍率 = 1 + 合计%/100。"""
    n = D(str(neto))
    s = sum((D(str(x)) for x in impuestos), D(0))
    return (s / n * 100).quantize(D("0.01"))

def unit_cost(monto, cantidad_vendible):
    """实际单位成本 = 分摊到该商品的采购成本 ÷ 实际可销售数量"""
    return D(monto) / D(cantidad_vendible)


def precio_sugerido(costo_unitario, categoria="normal", tipo="blanco", iva_pct=None,
                    proveedor="", ya_con_iva=False, detalle=False):
    tax, razon = (D("1.00"), "金额已含税") if ya_con_iva else tax_factor(tipo, iva_pct, proveedor)
    margen = MARGEN[categoria]
    c = D(costo_unitario)
    if ya_con_iva:
        tax, razon = D("1.00"), "金额已含税，不再加税"
    sin_redondear = c * tax * margen
    final = round_bai(sin_redondear)
    if detalle:
        print(f"[{razon}] {c} × {tax} × {margen} = "
              f"{sin_redondear.quantize(D('0.01'))} → 三舍四入 {final}")
    return final


def caja_a_unidades(cajas, por_caja=1, por_pack=1):
    """箱数 × 每箱包装数 × 每包装零售件数 = 零售件总数"""
    return D(cajas) * D(por_caja) * D(por_pack)


def fmt(x):
    """中文/英文习惯：千分位逗号，小数点句点。"""
    return f"{D(x):,.2f}"


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        # 自检
        assert round_bai(D("3639")) == 3600 and round_bai(D("3640")) == 3700 and round_bai(D("4140")) == 4200
        assert precio_sugerido(1000, "normal", "blanco", iva_pct=21) == 1800        # 1.21×1.50=1815
        assert precio_sugerido(1000, "lacteo", "blanco", iva_pct=21) == 1700        # 1.21×1.40=1694
        assert precio_sugerido(1000, "refrigerado", "blanco", iva_pct=21) == 1700   # 冷藏杯装甜点 1.40
        assert precio_sugerido(1000, "lacteo", proveedor="La Serenisima") == 1800  # 1.28×1.40=1792
        assert precio_sugerido(1000, "normal", iva_pct=10.5) == 1700    # 1.105×1.50=1657.5
        assert precio_sugerido(1000, "helado", iva_pct=21) == 1800
        assert caja_a_unidades(1, 12, 6) == 72
        t_negro, f_negro = detect_tipo({"numero": "INV-4361", "tipo": "REMITO",
                                        "leyenda": "Documento no válido como factura"})
        assert t_negro == "negro" and len(f_negro) >= 3, f_negro
        t_blanco, f_blanco = detect_tipo({"numero": "0007-00082472", "cuit": "30-71774383-7",
                                          "cae": "86507425145379", "tipo": "FACTURA A"})
        assert t_blanco == "blanco" and not f_blanco, f_blanco
        t_b, f_b = detect_tipo({"numero": "0007-00082472", "cuit": "30-71774383-7",
                                "cae": "86507425145379", "tipo": "FACTURA B"})
        assert t_b == "negro" and any("大写 A" in x for x in f_b), f_b
        assert factor_por_tipo({"numero": "INV-4361", "leyenda": "sin factura"})[1] == D("1.00")
        try:
            tax_factor("blanco", None)
            raise AssertionError("无税分项不应默认 21%")
        except ValueError:
            pass
        # 票面税费合计：IVA 21% + IIBB 4% + Percep. IVA 3% = 28%
        assert tasa_efectiva("1103965.91", ["231832.84","44158.64","33118.95"]) == D("28.00")
        assert precio_sugerido(1000, "normal", iva_pct=28) == 1900   # 1.28×1.50=1920
        print("自检通过。用法：python3 reglas.py 成本 类别 [--iva 21] [--proveedor 名字] [--detalle]")
        print("类别:", " ".join(MARGEN))
        sys.exit(0)
    if a[0] == "--caja":
        print(fmt(caja_a_unidades(*a[1:])), "件")
        sys.exit(0)
    costo, cat = D(a[0]), (a[1] if len(a) > 1 else "normal")
    iva, prov, det = None, "", False
    if "--iva" in a:
        iva = a[a.index("--iva") + 1]
    if "--proveedor" in a:
        prov = a[a.index("--proveedor") + 1]
    if "--detalle" in a:
        det = True
    print(precio_sugerido(costo, cat, iva_pct=iva, proveedor=prov, detalle=det))
