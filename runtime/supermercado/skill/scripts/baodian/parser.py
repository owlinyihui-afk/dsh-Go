"""把 OCR 文本行解析成票面（factura）与商品元数据。

原则：
- OCR 只负责给文本，价格/成本/售价计算全部在 pricing.py 里调用技能脚本；
- 原件金额不改：解析结果与票面不符时只记录 issue，交给对账/确认页；
- 同一编码多行、行后 Bonificación、整单 No roturas 都逐行保留。
"""
from __future__ import annotations

import csv
import difflib
import re
import unicodedata
from decimal import Decimal as D, InvalidOperation
from pathlib import Path
from typing import Any

from .paths import DATA_DIR, LEXICON_CSV

MONEY_TOKEN = re.compile(r"-?\s*\$?\s*\d+(?:\.\d{3})*,\d{2}")
# 无编码 Remito 的行金额/单价也常见 ASCII 小数点，例如 15183.00。
_MONEY_DEC = re.compile(r"(?<![0-9.,])-?\s*\$?\s*(?:\d{1,3}(?:\.\d{3})+|\d+)(?:[.,]\d{2})(?![0-9])")
_ITEM_QTY_ROW = re.compile(r"^\s*(\d{1,3})\s*(?:=|x|X|×)\s*(.*)$")
_MONTHS = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
    "julio": 7, "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10,
    "noviembre": 11, "diciembre": 12,
}


def compact(text: str) -> str:
    s = unicodedata.normalize("NFKD", str(text))
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    return re.sub(r"[^a-z0-9]", "", s.lower())


def norm_text(text: str) -> str:
    s = str(text or "")
    s = s.replace("\u00a0", " ").replace("\ufffd", "x").replace("×", "x").replace("✕", "x")
    s = s.replace("−", "-").replace("–", "-").replace("—", "-")
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def money(value: Any) -> D | None:
    """兼容阿根廷记法、普通小数、OCR 把最后一个逗号识别成句点的记法。"""
    if value is None:
        return None
    if isinstance(value, D):
        return value
    if isinstance(value, (int, float)):
        return D(str(value))
    s = str(value).strip().replace("$", "").replace(" ", "").replace("\u00a0", "")
    neg = s.startswith("-")
    s = s.lstrip("+-")
    s = re.sub(r"[^0-9.,]", "", s)
    if not s:
        return None
    if "," in s:
        # 逗号是阿式小数点；点号全部是千分位。
        s = s.replace(".", "").replace(",", ".")
    elif "." in s:
        parts = s.split(".")
        if len(parts) > 2:
            # 1.413.076.34 → 最后一个点当小数点（OCR 常见的逗号→句点）
            if len(parts[-1]) == 2:
                s = "".join(parts[:-1]) + "." + parts[-1]
            else:
                s = "".join(parts)
        elif len(parts[-1]) == 3:
            s = "".join(parts)
    try:
        d = D(s)
    except InvalidOperation:
        return None
    return -d if neg else d


def amount_close(a: Any, b: Any) -> bool:
    """金额误差：固定 5 分以内，或参照票面金额的 1% 以内。"""
    try:
        da, db = D(str(a)), D(str(b))
    except Exception:
        return False
    return abs(da - db) <= max(D("0.05"), abs(db) * D("0.01"))


def _line_rect(line: dict[str, Any]) -> tuple[float, float, float, float]:
    return float(line["x"]), float(line["y"]), float(line["w"]), float(line["h"])


def _expand_merged_rows(lines: list[dict[str, Any]], width: int) -> list[dict[str, Any]]:
    """ML Kit 有时把一整行表格输出成一个 Line；拆成虚拟价格/金额列。"""
    out: list[dict[str, Any]] = []
    for ln in lines:
        text = str(ln.get("text", ""))
        mt = re.match(r"^\s*(\d{4,6})\b(.*)$", text)
        tokens = MONEY_TOKEN.findall(text)
        if not mt or len(tokens) < 2:
            out.append(ln)
            continue
        code = mt.group(1)
        rest = mt.group(2)
        # 去掉末尾两个金额 token 与代码，剩余当描述
        desc = rest
        for tok in tokens[-2:]:
            idx = desc.rfind(tok)
            if idx >= 0:
                desc = desc[:idx] + " " + desc[idx + len(tok):]
        desc = norm_text(desc)
        conf = ln.get("conf", 1.0)
        y, h = ln.get("y", 0), ln.get("h", 0)
        base = {"y": y, "h": h, "conf": conf}
        out.append({**base, "text": code, "x": 0.05 * width, "w": 0.10 * width})
        if desc:
            out.append({**base, "text": desc, "x": 0.30 * width, "w": 0.36 * width})
        out.append({**base, "text": tokens[-2], "x": 0.74 * width, "w": 0.12 * width})
        out.append({**base, "text": tokens[-1], "x": 0.91 * width, "w": 0.12 * width})
    return out


def _split_code_desc_rows(lines: list[dict[str, Any]], width: int, height: int) -> list[dict[str, Any]]:
    """把 OCR 粘在一起的「编码 品名」拆成虚拟的编码行和描述行。

    ML Kit 有时会把左侧编码与后面的品名识别成一条 Line；拆开后，表格编码检测和
    描述列定位都能继续工作。原本就是纯编码或没有空格分隔的行保持不动。
    """
    out: list[dict[str, Any]] = []
    for ln in lines:
        t = str(ln.get("text", "")).strip()
        x, y, w, h = _line_rect(ln)
        m = re.match(r"^(\d{4,6})[ \t]+([A-Za-zÁÉÍÓÚÑáéíóúñ].*)$", t)
        if m and 0.18 * height < y < 0.86 * height and x < 0.35 * width:
            base = dict(ln)
            out.append({**base, "text": m.group(1)})
            out.append({**base, "text": norm_text(m.group(2)),
                        "x": max(0.23 * width, x + 0.02 * width),
                        "w": max(0.25 * width, w - 0.04 * width)})
        else:
            out.append(ln)
    return out


def _find_table(lines: list[dict[str, Any]], width: int, height: int, supplier: str = ""):
    codes = []

    def is_code_text(t: str) -> bool:
        is_clean = bool(re.fullmatch(r"\d{4,6}", t))
        # ML Kit 偶发把 45307 识别成 A3J07；接受 5 位、至少 3 个数字的编码候选，
        # 后续用品名与档案做高阈值纠错。
        is_noisy = (4 <= len(t) <= 6 and re.fullmatch(r"[0-9A-Za-z]{4,6}", t) is not None
                    and sum(ch.isdigit() for ch in t) >= 3)
        return is_clean or is_noisy

    for ln in lines:
        t = str(ln.get("text", "")).strip()
        x, y, w, h = _line_rect(ln)
        if x < 0.22 * width and 0.20 * height < y < 0.80 * height:
            if is_code_text(t):
                codes.append(ln)
    # 该供应商以前确认过的版面规则：编码列可能落在标准 22% 以外的位置。
    # 与标准规则合并去重：若标准区只扫到一条被误识别的编码，学习规则仍能补齐其余行。
    seen = {id(ln) for ln in codes}
    if supplier:
        try:
            from .learning import get_layout_rule
            rule = get_layout_rule(supplier)
        except Exception:
            rule = None
        if rule:
            xr = rule.get("code_x") or [0, 0.22]
            yr = rule.get("code_y") or [0.2, 0.8]
            for ln in lines:
                t = str(ln.get("text", "")).strip()
                x, y, w, h = _line_rect(ln)
                if (id(ln) not in seen
                        and xr[0] * width <= x <= xr[1] * width
                        and yr[0] * height <= y <= yr[1] * height
                        and is_code_text(t)):
                    codes.append(ln)
                    seen.add(id(ln))
    codes.sort(key=lambda z: (z["y"], z["x"]))
    if not codes:
        raise ValueError("未找到商品编码行")
    first_y = codes[0]["y"]
    last_y = codes[-1]["y"]
    table_end = last_y + 250
    for ln in lines:
        c = compact(ln.get("text", ""))
        if ln["y"] > last_y and ("subtotal" in c or "importetotal" in c):
            table_end = min(table_end, ln["y"])
    return codes, first_y, table_end


def _pick_desc(lines: list[dict[str, Any]], code_y: float, next_y: float, width: int) -> dict[str, Any] | None:
    cands = []
    lo, hi = code_y - 22, max(code_y - 22, next_y - 6)
    for ln in lines:
        c = compact(ln.get("text", ""))
        x, y, w, h = _line_rect(ln)
        if 0.22 * width <= x <= 0.72 * width and lo <= y <= hi:
            if "bonificacion" in c or "descripcion" in c or not re.search(r"[A-Za-z]", ln.get("text", "")):
                continue
            cands.append(ln)
    if not cands:
        return None
    # 有些票面的编码比同一行品名低十几像素；按“本行描述”的位置（code_y+8）
    # 取最近的一条，避免把上一行描述归到本行。
    cands.sort(key=lambda z: (abs(z["y"] - (code_y + 8)), -len(z.get("text", ""))))
    return cands[0]


def _price_candidates(price_text: str, amount: D) -> list[tuple[D, int, int]]:
    """根据 金额÷箱价=整数箱 反推 OCR 漏掉一位的箱价。返回 (cand, boxes, edits)。"""
    base = money(price_text)
    out: dict[D, tuple[int, int]] = {}

    def check(v: D, edits: int):
        if v <= 0:
            return
        boxes = amount / v
        nb = int(round(float(boxes)))
        if nb <= 0 or nb > 500:
            return
        if abs(boxes - nb) <= D("0.000001"):
            prev = out.get(v)
            if prev is None or edits < prev[1]:
                out[v] = (nb, edits)

    if base is not None:
        check(base, 0)
        # 以“分”为单位的数字串，尝试插入/删除/替换一位数字。
        cents = str((base * 100).quantize(D("1")))
        if cents.endswith(".00"):
            cents = cents[:-3]
        variants: set[str] = set()
        for pos in range(len(cents) + 1):
            for d in "0123456789":
                variants.add(cents[:pos] + d + cents[pos:])
        for pos in range(len(cents)):
            variants.add(cents[:pos] + cents[pos + 1:])
            for d in "0123456789":
                variants.add(cents[:pos] + d + cents[pos + 1:])
        for s in variants:
            try:
                v = D(s) / 100
            except InvalidOperation:
                continue
            check(v, 1)
        # 有些 OCR 把小数点后的两位整个丢了
        for mult in (D(10), D(100)):
            check(base * mult, 2)
    # 如果价格文本乱码，直接取数字串作为整数价
    if base is None:
        digits = re.sub(r"[^0-9]", "", price_text)
        if digits:
            check(D(digits), 2)
    # 箱数常见为 1..50，优先接近 OCR 价格，其次 edits 少
    vals = []
    for v, (nb, edits) in out.items():
        vals.append((edits, abs(v - (base if base is not None else v)), nb, v))
    # 票面单价绝大多数是整数比索（,00）；OCR 漏一位时应优先整数价，
    # 避免把 13.296,00 的漏字误修成 1.329,60。
    vals.sort(key=lambda z: (z[0], 0 if v_is_integer(z[3]) else 1, z[1], z[2]))
    return [(v, nb, edits) for edits, _, nb, v in vals]


def v_is_integer(v: D) -> bool:
    return v == v.to_integral_value()


def _parse_units_from_text(text: str, width: int) -> int | None:
    t = norm_text(text)
    # 优先“数字 x 数字 重量单位”，且取最靠后的一组（避开 3 EN 1 的 1）
    # 支持 24*250g、24×250g、24 x 250 g 等票面常见写法。
    matches = list(re.finditer(r"(\d+)\s*[xX*]\s*(\d+)\s*(kg|g|ml|cc|l)\b", t, re.I))
    if matches:
        m = matches[-1]
        return int(m.group(1))
    # OCR 丢空格版：SALVADO3EN18X720g → 取 x 前最后 1-2 位数字
    m = re.search(r"(\d{1,2})[xX*](\d{2,3})(kg|g|ml|cc|l)", t, re.I)
    if m:
        return int(m.group(1))
    # 无单位版：10x400、5X1、X6、x 24 等（El Tanque 的 Remito 常这样写）。
    matches = list(re.finditer(r"(?<![0-9.])(\d{1,3})\s*[xX*×]\s*(\d{1,4})(?![0-9])", t))
    if matches:
        return int(matches[-1].group(1))
    m = re.search(r"(?:^|[\s.])(?:[xX*×])\s*(\d{1,3})(?![0-9])", t)
    if m:
        return int(m.group(1))
    # OCR 会把空格全去掉：SALX6 / ACEITEx24 / PUGLISIX6un。
    m = re.search(r"(?<=[A-Za-z])[xX*×]\s*(\d{1,3})(?![0-9])", t)
    if m:
        return int(m.group(1))
    return None


def _parse_boxes_from_text(text: str) -> int | None:
    """从描述里识别箱数，例如 “14 cajas frutigran 24*250g” → 14。"""
    t = norm_text(text)
    m = re.search(r"(\d{1,4})\s*(?:cajas?|caj\.?|bultos?|bolsas?|paquetes?|packs?)\b", t, re.I)
    if m:
        return int(m.group(1))
    m = re.search(r"(?:cajas?|bultos?|bolsas?|paquetes?|packs?)\s*[:#]?\s*(\d{1,4})\b", t, re.I)
    if m:
        return int(m.group(1))
    return None


def load_lexicon() -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    if LEXICON_CSV.exists():
        with open(LEXICON_CSV, encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                out[str(row["供应商编码"]).strip()] = {
                    "cn": row["中文名"], "es": row["西语原名"], "spec": row["规格"],
                    "cat": row["类别"], "unit": row["单位"],
                }
    # 合并用户确认过的商品词条，让本地下次能直接复用中文名、规格和类别。
    try:
        from .learning import get_learned_products
        learned = get_learned_products()
    except Exception:
        learned = {}
    for code, v in learned.items():
        if not isinstance(v, dict):
            continue
        out[str(code)] = {
            "cn": v.get("cn") or v.get("es") or str(code),
            "es": v.get("es") or v.get("cn") or str(code),
            "spec": v.get("spec") or "",
            "cat": v.get("cat") or "normal",
            "unit": v.get("unit") or "袋",
        }
    return out


def load_products() -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    p = DATA_DIR / "products.csv"
    if p.exists():
        with open(p, encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                code = str(row.get("供应商编码") or "").strip()
                if code:
                    out[code] = row
    return out


def _header_fields(lines: list[dict[str, Any]], w: int, h: int) -> dict[str, Any]:
    top = [ln for ln in lines if ln["y"] < 0.22 * h]
    supplier = ""
    # 供应商名常带引号（例如 "El Tanque"），优先于“CENTRO DE DISTRIBUCIÓN”这类抬头说明。
    for ln in sorted(top, key=lambda z: (z["y"], z["x"])):
        m = re.search(r'["“”]([^"“”]{2,40})["“”]', ln["text"])
        if not m:
            m = re.match(r'\s*["“”]\s*(.{2,40})$', ln["text"])
        if m:
            supplier = norm_text(m.group(1))
            break
    if not supplier:
        for ln in sorted(top, key=lambda z: (z["y"], z["x"])):
            x, y, bw, bh = _line_rect(ln)
            if x < 0.35 * w and re.search(r"[A-Za-zÁÉÍÓÚÑáéíóúñ]", ln["text"]) and len(ln["text"].strip()) >= 4:
                supplier = norm_text(ln["text"])
                break

    numero = ""
    nums = []
    for ln in lines:
        if ln["y"] < 0.18 * h:
            shifted = re.sub(r"\b(\d{4})\s+(\d{8})\b", r"\1-\2", ln["text"])
            shifted = re.sub(r"^(\d{4})(\d{8})$", r"\1-\2", shifted.strip())
            for m in re.findall(r"\b\d{4}-\d{8}\b", shifted):
                nums.append((ln["y"], -ln["x"], m))
    if nums:
        nums.sort()
        numero = nums[0][2]

    fecha = ""
    for ln in sorted(lines, key=lambda z: z["y"]):
        if ln["y"] > 0.30 * h:
            break
        m = re.search(r"(\d{1,2})\s*de\s*([A-Za-zÁÉÍÓÚÑáéíóúñ]+)\s*de\s*(\d{4})", ln["text"], re.I)
        if m:
            mon = m.group(2).lower().replace("é", "e")
            if mon in _MONTHS:
                fecha = f"{int(m.group(1)):02d}/{_MONTHS[mon]:02d}/{m.group(3)}"
                break
    if not fecha:
        for ln in sorted(lines, key=lambda z: z["y"]):
            if ln["y"] > 0.30 * h:
                break
            if "vencimiento" in compact(ln["text"]):
                continue
            m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", ln["text"])
            if m:
                fecha = f"{int(m.group(1)):02d}/{int(m.group(2)):02d}/{m.group(3)}"
                break

    # CUIT：优先取 11 位且以 30 开头的完整数字串
    cuit = ""
    for ln in sorted(lines, key=lambda z: z["y"]):
        if ln["y"] > 0.22 * h:
            break
        m = re.search(r"\b(\d{2})-(\d{8})-(\d)\b", ln["text"])
        if m and (m.group(1) in ("30", "33", "34") or "cuit" in compact(ln["text"])):
            cuit = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
            break
    if not cuit:
        for ln in sorted(lines, key=lambda z: z["y"]):
            if ln["y"] > 0.22 * h:
                break
            for digits in re.findall(r"\d{11}", ln["text"]):
                if digits.startswith("30"):
                    cuit = f"{digits[:2]}-{digits[2:10]}-{digits[10:]}"
                    break
            if cuit:
                break
    if not cuit:
        # OCR 有时把 “CUIT N°” 与号码拆成同一行的两段；按 y 找同排号码。
        for ln in sorted(lines, key=lambda z: z["y"]):
            if ln["y"] > 0.22 * h:
                break
            if "cuit" in compact(ln["text"]):
                for other in sorted(lines, key=lambda z: abs(z["y"] - ln["y"])):
                    if abs(other["y"] - ln["y"]) > 30:
                        break
                    m = re.search(r"\b(\d{2})-(\d{8})-(\d)\b", other["text"])
                    if m:
                        cuit = f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
                        break
                if cuit:
                    break

    cae = ""
    for ln in sorted(lines, key=lambda z: -z["y"]):
        c = compact(ln["text"])
        if "cae" in c or "c.a.e" in ln["text"].lower():
            m = re.search(r"(\d{14})", ln["text"])
            if m:
                cae = m.group(1)
                break
    if not cae:
        for ln in sorted(lines, key=lambda z: -z["y"]):
            if ln["y"] > 0.75 * h:
                for digits in re.findall(r"\d{14}", ln["text"]):
                    cae = digits
                    break
            if cae:
                break

    cae_venc = ""
    for ln in sorted(lines, key=lambda z: -z["y"]):
        if "vencimiento" in compact(ln["text"]) or "cae" in compact(ln["text"]):
            m = re.search(r"(\d{1,2}/\d{1,2}/\d{4})", ln["text"])
            if m:
                cae_venc = m.group(1)
                break

    factura_letter = ""
    code_letter = {"001": "A", "006": "B", "011": "C"}
    for ln in lines:
        c = compact(ln["text"])
        m = re.search(r"codigo0*(\d{1,3})", c)
        if m:
            factura_letter = code_letter.get(m.group(1).zfill(3), factura_letter)
    tipo = "Factura Electrónica"
    top_text = " ".join(ln["text"] for ln in top)
    if "remito" in compact(top_text):
        tipo = "Remito"
    if factura_letter:
        tipo = f"Factura {factura_letter} Electrónica"
    elif re.search(r"factura\s+a\b", top_text, re.I):
        tipo = "Factura A Electrónica"

    return {
        "supplier": supplier, "numero": numero, "fecha": fecha,
        "cuit": cuit, "cae": cae, "cae_venc": cae_venc, "tipo": tipo,
    }


def _near_amount(lines: list[dict[str, Any]], y: float, w: int, x0: float = 0.65,
                 x1: float = 0.86, dy: float = 40) -> tuple[D | None, dict[str, Any] | None]:
    cands = []
    for ln in lines:
        x, ly, bw, bh = _line_rect(ln)
        if x0 * w <= x <= x1 * w and abs(ly - y) <= dy:
            v = money(ln["text"])
            if v is not None:
                cands.append((abs(ly - y), ln, v))
    if not cands:
        return None, None
    cands.sort(key=lambda z: z[0])
    return cands[0][2], cands[0][1]


def _summary_fields(lines: list[dict[str, Any]], w: int, h: int) -> dict[str, Any]:
    out: dict[str, Any] = {}
    # 表尾标签行
    subtotal_label = no_rot_label = iva_label = iibb_label = perc_iva_label = total_label = None
    for ln in lines:
        c = compact(ln["text"])
        # OCR 常把 I 认成 L / 1、把 o 认成 6；只在标签识别时做归一化。
        ck = (c.replace("6", "o").replace("lva", "iva").replace("libb", "iibb")
               .replace("1va", "iva"))
        y = ln["y"]
        if y < 0.60 * h:
            continue
        if "subtotal" in c and subtotal_label is None:
            subtotal_label = ln
        if "noroturas" in c or ("bonificacion" in c and "roturas" in c):
            no_rot_label = ln
        if "percepcion" in ck and "iva" in ck:
            if perc_iva_label is None or y > perc_iva_label["y"]:
                perc_iva_label = ln
        elif re.match(r"^(?:i\.?v\.?a\.?|1\.?v\.?a\.?)\s*\d", ck) and iva_label is None:
            iva_label = ln
        if "iibb" in ck or "libb" in ck or ("percepcion" in ck and "ibb" in ck):
            if iibb_label is None or y > iibb_label["y"]:
                iibb_label = ln
        if "importetotal" in c:
            total_label = ln

    # neto：No roturas 行的右侧正数；或 Subtotal + 负数折扣
    sub_val = None
    if subtotal_label:
        sub_val = None
        # 同一行 token 优先
        toks = [money(t) for t in MONEY_TOKEN.findall(subtotal_label["text"]) if money(t) is not None]
        if toks:
            sub_val = toks[-1]
        if sub_val is None:
            v, _ = _near_amount(lines, subtotal_label["y"], w, 0.80, 1.0, 40)
            sub_val = v
    no_rot_val = None
    if no_rot_label:
        for tok in MONEY_TOKEN.findall(no_rot_label["text"]):
            # 跳过百分比里的 0,40，只认负数金额
            after = no_rot_label["text"][no_rot_label["text"].find(tok) + len(tok):].lstrip()
            v = money(tok)
            if v is not None and v < 0 and not after.startswith("%"):
                no_rot_val = v
                break
        if no_rot_val is None:
            # 标签行右侧最近的负数
            cands = []
            for ln in lines:
                x, y, bw, bh = _line_rect(ln)
                if x > 0.65 * w and abs(y - no_rot_label["y"]) <= 35:
                    v = money(ln["text"])
                    if v is not None and v < 0:
                        cands.append((abs(y - no_rot_label["y"]), v))
            if cands:
                cands.sort()
                no_rot_val = cands[0][1]
        if no_rot_val is None and no_rot_label:
            # ML Kit 有时漏掉负号；No roturas 行中间金额列的正数按整单折扣处理。
            cands = []
            for ln in lines:
                x, y, bw, bh = _line_rect(ln)
                if 0.68 * w <= x <= 0.86 * w and abs(y - no_rot_label["y"]) <= 30:
                    v = money(ln["text"])
                    if v is not None and v > 0:
                        cands.append((abs(y - no_rot_label["y"]), v))
            if cands:
                cands.sort()
                no_rot_val = -cands[0][1]
    neto_val = None
    if neto_val is None and sub_val is not None and no_rot_val is not None:
        neto_val = sub_val + no_rot_val

    iva_pct = None
    iva_monto = None
    if iva_label:
        m = re.search(r"(\d+(?:[.,]\d+)?)\s*%", iva_label["text"])
        if m:
            iva_pct = money(m.group(1))
        iva_monto, _ = _near_amount(lines, iva_label["y"], w, 0.65, 0.84, 35)
    iibb_monto = None
    if iibb_label:
        iibb_monto, _ = _near_amount(lines, iibb_label["y"], w, 0.65, 0.84, 40)
    perc_iva_monto = None
    if perc_iva_label:
        perc_iva_monto, _ = _near_amount(lines, perc_iva_label["y"], w, 0.65, 0.84, 40)

    total_val = None
    if total_label:
        toks = [money(t) for t in MONEY_TOKEN.findall(total_label["text"]) if money(t) is not None]
        if toks:
            total_val = toks[-1]
        else:
            # 同 y 附近右侧最大的金额
            cands = []
            for ln in lines:
                x, y, bw, bh = _line_rect(ln)
                if x > 0.70 * w and abs(y - total_label["y"]) <= 45:
                    v = money(ln["text"])
                    if v is not None:
                        cands.append((abs(y - total_label["y"]), -v, v))
            if cands:
                cands.sort()
                total_val = cands[0][2]
    if total_val is None:
        # 右下角最大的金额
        vals = []
        for ln in lines:
            if ln["y"] > 0.70 * h and ln["x"] > 0.75 * w:
                v = money(ln["text"])
                if v is not None:
                    vals.append(v)
        if vals:
            total_val = max(vals)

    out.update({
        "subtotal": sub_val, "no_roturas": no_rot_val, "neto": neto_val,
        "iva_pct": iva_pct, "iva_monto": iva_monto,
        "perc_iibb": iibb_monto, "perc_iva": perc_iva_monto, "total": total_val,
    })
    for key, val in list(out.items()):
        if isinstance(val, D):
            out[key] = float(val)
    return out



def _parse_no_code_remito(lines: list[dict[str, Any]], width: int, height: int,
                          header: dict[str, Any], summary: dict[str, Any]) -> dict[str, Any] | None:
    """支持没有商品编码列的 Remito（例如 El Tanque）。

    以右侧金额列为行锚点，找回同 y 的单价列和左侧品名/数量。ML Kit 有时把
    “1= 品名”“1 品名”粘成一行，有时数量单独一行甚至会漏掉数量；以金额行
    为准可以避免漏行，并用品名/数量/单价/金额反推找回缺失的箱数。
    """
    issues: list[str] = ["票面无商品编码，已按数量、品名、单价、金额解析"]
    # 表头“DESCRIPCION”到表尾（Cantidad de Bultos / Total 等）之间才是商品行。
    desc_header = None
    for ln in sorted(lines, key=lambda z: (z["y"], z["x"])):
        if "descripcion" in compact(ln.get("text", "")):
            desc_header = ln["y"]
            break
    table_start = (desc_header + 8) if desc_header is not None else 0.22 * height
    table_end = 0.86 * height
    for ln in sorted(lines, key=lambda z: (z["y"], z["x"])):
        if ln["y"] <= table_start:
            continue
        c = compact(ln.get("text", ""))
        if any(k in c for k in ("cantidaddebultos", "importetotal", "subtotal",
                                "mercad", "cae", "vencimiento")):
            table_end = min(table_end, ln["y"] - 4)
    if table_end <= table_start:
        table_end = 0.86 * height
    tol = max(18.0, 0.012 * height)
    tol_price = max(12.0, 0.008 * height)
    tol_qty = max(12.0, 0.007 * height)

    def tokens() -> list[dict[str, Any]]:
        out = []
        for ln in lines:
            if not (table_start <= ln["y"] <= table_end):
                continue
            text = str(ln.get("text", ""))
            for mt in _MONEY_DEC.finditer(text):
                v = money(mt.group(0))
                if v is None or v <= 0:
                    continue
                ratio = mt.start() / max(len(text), 1)
                out.append({
                    "value": v, "y": ln["y"], "x": ln["x"] + ln["w"] * ratio,
                    "line": ln,
                })
        return out

    all_tokens = tokens()
    # 金额在右列；单价在中间列。阈值按票宽取相对位置，兼容不同拍摄比例。
    anchors = sorted((t for t in all_tokens if t["x"] >= 0.80 * width),
                     key=lambda z: (z["y"], z["x"]))
    if not anchors:
        return None

    desc_candidates = []
    for ln in lines:
        if not (table_start <= ln["y"] <= table_end):
            continue
        x, y, bw, bh = _line_rect(ln)
        if 0.08 * width <= x < 0.45 * width and bh < 0.03 * height:
            if len(re.findall(r"[A-Za-zÁÉÍÓÚÑáéíóúñ]", ln.get("text", ""))) >= 2:
                desc_candidates.append(ln)
    qty_candidates = []
    for ln in lines:
        if not (table_start <= ln["y"] <= table_end):
            continue
        x, y, bw, bh = _line_rect(ln)
        t = str(ln.get("text", "")).strip()
        if x < 0.17 * width and re.fullmatch(r"\d{1,3}\s*[^\dA-Za-z]*", t):
            qty_candidates.append(ln)

    items_meta: list[dict[str, Any]] = []
    factura_lines: list[dict[str, Any]] = []
    subtotal_calc = D(0)
    for n, anchor in enumerate(anchors, 1):
        y = anchor["y"]
        amount = anchor["value"]
        # 单价：金额左侧、同一行的带分金额。
        pcands = [t for t in all_tokens
                  if 0.40 * width <= t["x"] < anchor["x"] - 0.02 * width
                  and abs(t["y"] - y) <= tol_price]
        pcands.sort(key=lambda z: (abs(z["y"] - y), -z["x"]))
        price = pcands[0]["value"] if pcands else (amount / D(2))
        # 品名：左侧含字母的行，排除二维码/水印大块（高度过滤）。
        dcands = [ln for ln in desc_candidates if abs(ln["y"] - y) <= tol]
        dcands.sort(key=lambda z: (abs(z["y"] - y), -len(z.get("text", ""))))
        desc_ln = dcands[0] if dcands else None
        desc_raw = str(desc_ln.get("text", "")) if desc_ln else ""
        # 若数量与描述粘在一行（1,MAIZ... / 1MAIZ... / 1。POROTO...），先拆出来。
        qty = None
        m = re.match(r"^(\d{1,3})\s*[.,。=]*\s*([A-Za-zÁÉÍÓÚÑáéíóúñ].*)$", desc_raw)
        if m:
            qty = int(m.group(1))
            desc_raw = m.group(2)
        if qty is None:
            ref_y = desc_ln["y"] if desc_ln is not None else y
            qcands = [ln for ln in qty_candidates if abs(ln["y"] - ref_y) <= tol_qty]
            qcands.sort(key=lambda z: abs(z["y"] - ref_y))
            if qcands:
                mm = re.match(r"^(\d{1,3})", str(qcands[0].get("text", "")).strip())
                if mm:
                    qty = int(mm.group(1))
        desc = norm_text(_MONEY_DEC.sub(" ", desc_raw)).strip(" .:-")
        if len(re.findall(r"[A-Za-zÁÉÍÓÚÑáéíóúñ]", desc)) < 2:
            # 描述没对齐时，选同 y 最近的下一条品名候选，排除数量行。
            fallback = [ln for ln in desc_candidates if abs(ln["y"] - y) <= 1.5 * tol]
            fallback.sort(key=lambda z: abs(z["y"] - y))
            if fallback:
                desc = norm_text(_MONEY_DEC.sub(" ", str(fallback[0].get("text", ""))))
                desc = re.sub(r"^\d{1,3}\s*[.,。=]*\s*", "", desc).strip(" .:-")

        boxes_estimated = False
        if qty is None or qty < 1:
            ratio = amount / price if price > 0 else D(0)
            qi = int(round(float(ratio)))
            qty = qi if qi > 0 and qi <= 999 else 1
            boxes_estimated = True
        if price <= 0:
            price = amount / D(qty)
        if not amount_close(price * D(qty), amount):
            # 单价或箱数有一个 OCR 失真：用金额/单价或金额/数量反推。
            ratio = amount / price if price > 0 else D(0)
            if ratio > 0 and abs(ratio - ratio.to_integral_value()) <= D("0.02"):
                qty = int(ratio)
            else:
                price = amount / D(qty)
            boxes_estimated = True
            issues.append(f"第 {n} 行 单价×数量 ≠ 行金额：{desc}")
        if not desc:
            desc = "(未识别品名)"
        upb = _parse_units_from_text(desc, width)
        upb_estimated = upb is None
        if upb is None:
            upb = 1
        code = f"SIN-{n:03d}"
        confs = [float(anchor["line"].get("conf", 1.0))]
        if pcands:
            confs.append(float(pcands[0]["line"].get("conf", 1.0)))
        if desc_ln is not None:
            confs.append(float(desc_ln.get("conf", 1.0)))
        conf = min(confs) if confs else 1.0
        low = bool(upb_estimated or boxes_estimated or conf < 0.90)
        factura_lines.append({
            "code": code, "desc": desc, "qty": qty,
            "pu": float(price.quantize(D("0.01"))),
            "caja": f"{qty} x {upb}（零售 {qty * upb} 件）",
            "bonif": 0, "subtotal": float(amount.quantize(D("0.01"))),
        })
        items_meta.append({
            "code": code, "code_ocr": "", "cn": desc, "es": desc, "spec": "",
            "cat": "normal", "unit": "件",
            "boxes": qty, "upb": int(upb), "boxes_text": qty,
            "qty": qty * int(upb), "retail_qty": qty * int(upb),
            "boxes_estimated": boxes_estimated, "upb_estimated": upb_estimated,
            "base_amount": amount, "discount_amount": D(0), "net_amount": amount,
            "pu": price, "bonif_pct": D(0), "confidence": conf,
            "low_confidence": low, "corrected_price": False, "code_corrected": False,
            "desc_raw": desc, "cat_raw": "normal",
        })
        subtotal_calc += amount

    if not items_meta:
        return None

    neto_calc = subtotal_calc
    parsed_total = summary.get("total")
    total_use = D(str(parsed_total)) if parsed_total is not None and amount_close(parsed_total, neto_calc) else neto_calc
    if parsed_total is not None and not amount_close(parsed_total, total_use):
        issues.append(f"票面总额 {parsed_total} ≠ 行合计 {subtotal_calc}")
    factura = {
        "numero": header.get("numero") or "", "fecha": header.get("fecha") or "",
        "tipo": header.get("tipo") or "Remito",
        "tipo_doc": "", "proveedor": header.get("supplier") or "",
        "cuit": header.get("cuit") or "", "cae": header.get("cae") or "",
        "cae_venc": header.get("cae_venc") or "",
        "neto": float(neto_calc.quantize(D("0.01"))), "impuestos": [],
        "total": float(total_use.quantize(D("0.01"))), "lineas": factura_lines,
    }
    meta = {
        "items": items_meta, "issues": issues, "summary": summary, "header": header,
        "subtotal_calc": str(subtotal_calc), "neto_calc": str(neto_calc),
        "no_roturas": "0", "line_bonif_total": "0",
        "global_discount_factor": "1", "iva_pct": summary.get("iva_pct"),
        "total_calc": str(neto_calc), "width": width, "height": height,
    }
    return {"factura": factura, "meta": meta}


def parse_ocr(data: dict[str, Any]) -> dict[str, Any]:
    width, height = int(data["width"]), int(data["height"])
    raw_lines = []
    for ln in data.get("lines", []):
        raw_lines.append({
            "text": norm_text(ln.get("text", "")),
            "x": float(ln.get("x", 0)), "y": float(ln.get("y", 0)),
            "w": float(ln.get("w", 0)), "h": float(ln.get("h", 0)),
            "conf": float(ln.get("conf", 1.0)),
        })
    raw_lines.sort(key=lambda z: (z["y"], z["x"]))
    lines = _expand_merged_rows(raw_lines, width)
    lines = _split_code_desc_rows(lines, width, height)
    lines.sort(key=lambda z: (z["y"], z["x"]))

    header = _header_fields(lines, width, height)
    summary = _summary_fields(lines, width, height)
    try:
        codes, first_y, table_end = _find_table(lines, width, height, header.get("supplier") or "")
    except ValueError as no_code:
        if "未找到商品编码行" in str(no_code):
            fallback = _parse_no_code_remito(lines, width, height, header, summary)
            if fallback is not None:
                return fallback
        raise
    last_code_y = codes[-1]["y"]
    table_end = min(table_end, last_code_y + 70)

    prices: list[dict[str, Any]] = []
    amounts: list[dict[str, Any]] = []
    for ln in lines:
        x, y, bw, bh = _line_rect(ln)
        if not (first_y - 90 <= y <= table_end - 5):
            continue
        t = ln["text"].strip()
        if x >= 0.68 * width and x < 0.86 * width:
            if re.search(r"\d", t) and "precio" not in compact(t) and "importe" not in compact(t):
                if len(re.findall(r"\d", t)) >= 3:
                    prices.append(ln)
        elif x >= 0.86 * width:
            if "importe" in compact(t):
                continue
            if re.search(r"\d", t) and ("." in t or "," in t):
                amounts.append(ln)
    prices.sort(key=lambda z: (z["y"], z["x"]))
    amounts.sort(key=lambda z: (z["y"], z["x"]))

    # 描述列也按“行顺序”对齐，避免手机拍摄轻微倾斜导致跨列 y 坐标不一致。
    desc_rows: list[dict[str, Any]] = []
    for ln in lines:
        x, y, bw, bh = _line_rect(ln)
        c = compact(ln["text"])
        if 0.22 * width <= x <= 0.72 * width and first_y - 40 <= y <= table_end - 5:
            if not re.search(r"[A-Za-z]", ln.get("text", "")):
                continue
            if "bonificacion" in c or "descripcion" in c or c in ("cantidad", "articulo"):
                continue
            desc_rows.append(ln)
    desc_rows.sort(key=lambda z: (z["y"], z["x"]))
    desc_by_index = len(desc_rows) == len(codes)

    issues: list[str] = []
    positives = [a for a in amounts if (money(a["text"]) or D(0)) >= 0]
    negatives = [a for a in amounts if (money(a["text"]) or D(0)) < 0]
    if len(positives) != len(codes):
        issues.append(f"金额行数 {len(positives)} ≠ 编码行数 {len(codes)}")
    if len(prices) != len(codes):
        issues.append(f"单价行数 {len(prices)} ≠ 编码行数 {len(codes)}")

    lexicon = load_lexicon()
    products = load_products()
    items_meta: list[dict[str, Any]] = []
    factura_lines: list[dict[str, Any]] = []
    product_subtotal = D(0)
    line_bonif_total = D(0)

    for i, code_ln in enumerate(codes):
        code_ocr = code_ln["text"].strip()
        code = code_ocr
        price_ln = prices[i] if i < len(prices) else None
        if price_ln is None:
            nearest = sorted(prices, key=lambda z: abs(z["y"] - code_ln["y"]))
            price_ln = nearest[0] if nearest else None
        amount_ln = positives[i] if i < len(positives) else None
        if amount_ln is None:
            nearest = sorted(positives, key=lambda z: abs(z["y"] - code_ln["y"]))
            amount_ln = nearest[0] if nearest else None
        if price_ln is None or amount_ln is None:
            issues.append(f"{code} 缺单价或金额")
            continue

        base_amount = money(amount_ln["text"]) or D(0)
        # 折扣行：位于本条金额之后、下一条金额之前
        next_amount_y = positives[i + 1]["y"] if i + 1 < len(positives) else 1e12
        disc_lines = [n for n in negatives if amount_ln["y"] < n["y"] < next_amount_y - 3]
        disc_amt = abs(sum((money(n["text"]) or D(0)) for n in disc_lines))
        net_amount = base_amount - disc_amt
        bonif_pct = (disc_amt / base_amount * 100) if base_amount else D(0)

        cands = _price_candidates(price_ln["text"], base_amount)
        corrected = False
        boxes_estimated = False
        if cands:
            pu, boxes, edits = cands[0]
            corrected = edits > 0
            if not amount_close(pu * boxes, base_amount):
                issues.append(f"{code} 箱价×箱数 ≠ 行金额")
                boxes_estimated = True
        else:
            pu = money(price_ln["text"]) or D(0)
            boxes = max(1, int(round(float(base_amount / pu)))) if pu else 1
            issues.append(f"{code} 无法由行金额反推整数箱数")
            corrected = True
            boxes_estimated = True

        if desc_by_index:
            desc_ln = desc_rows[i]
        else:
            desc_ln = _pick_desc(lines, code_ln["y"],
                                 (codes[i + 1]["y"] if i + 1 < len(codes) else code_ln["y"] + 60),
                                 width)
        desc_raw = desc_ln["text"] if desc_ln else ""
        lex = lexicon.get(code)
        prod = products.get(code)
        # 编码 OCR 可能错一位（如 45307→45007）：用品名与档案做一次高阈值纠错。
        code_corrected = False
        if not lex and desc_raw:
            target = compact(desc_raw)
            best_code, best_ratio = None, 0.0
            for k, v in lexicon.items():
                ratio = difflib.SequenceMatcher(None, target, compact(v["es"])).ratio()
                if ratio > best_ratio:
                    best_code, best_ratio = k, ratio
            if best_code and best_ratio >= 0.88:
                code, lex, code_corrected = best_code, lexicon[best_code], True
        if lex:
            cn, es, spec, cat, unit = lex["cn"], lex["es"], lex["spec"], lex["cat"], lex["unit"]
        elif prod:
            cn = prod.get("中文名") or desc_raw
            es = prod.get("西语原名") or desc_raw
            spec = prod.get("规格") or ""
            cat_name = prod.get("类别") or "普通"
            cat = {"普通": "normal", "乳制品": "lacteo", "冷藏甜点": "refrigerado",
                   "冷藏": "refrigerado", "卫生巾": "toallita", "香烟": "cigarro",
                   "冰淇淋": "helado", "冷冻品": "congelado",
                   "葡萄酒": "vino", "红酒": "vino", "啤酒": "cerveza"}.get(cat_name, "normal")
            unit = "袋"
        else:
            cn, es, spec, cat, unit = desc_raw or code, desc_raw or code, "", "normal", "袋"
            issues.append(f"{code} 未在商品档案中匹配中文名/规格")
            lex = None

        # 每箱零售件数：优先档案 spec 的“N 袋/箱”
        upb = None
        upb_estimated = False
        m = re.search(r"(\d+)\s*(?:袋|件|瓶|罐|包)/箱", spec or "")
        if m:
            upb = int(m.group(1))
        if upb is None:
            upb = _parse_units_from_text(desc_raw, width)
        if upb is None:
            upb = 1
            issues.append(f"{code} 无法确定每箱件数，暂按 1")
            upb_estimated = True
        # 描述文本里明确写了“14 cajas”时，记录识别到的箱数；
        # 金额÷箱价反推的 boxes 更可靠，二者冲突时只提示、不擅自改金额。
        boxes_text = _parse_boxes_from_text(desc_raw)
        if boxes_text and boxes_text != int(boxes):
            issues.append(f"{code} 描述识别 {boxes_text} 箱，金额反推 {int(boxes)} 箱")
        retail_qty = int(boxes) * int(upb)

        confs = [code_ln.get("conf", 1.0), price_ln.get("conf", 1.0), amount_ln.get("conf", 1.0)]
        if desc_ln:
            confs.append(desc_ln.get("conf", 1.0))
        min_conf = min(confs) if confs else 1.0
        low = corrected or min_conf < 0.90
        low = low or code_corrected

        factura_lines.append({
            "code": code,
            "desc": es,
            "qty": int(boxes),
            "pu": float(pu.quantize(D("0.01"))),
            "caja": f"{int(boxes)} x {int(upb)}（零售 {retail_qty} 件）",
            "bonif": float(bonif_pct.quantize(D("0.01"))),
            "subtotal": float(net_amount.quantize(D("0.01"))),
        })
        items_meta.append({
            "code": code, "code_ocr": code_ocr, "cn": cn, "es": es, "spec": spec, "cat": cat, "unit": unit,
            "boxes": int(boxes), "upb": int(upb), "boxes_text": boxes_text if boxes_text else int(boxes),
            "qty": retail_qty, "retail_qty": retail_qty,
            "boxes_estimated": bool(boxes_estimated), "upb_estimated": bool(upb_estimated),
            "base_amount": base_amount, "discount_amount": disc_amt,
            "net_amount": net_amount, "pu": pu, "bonif_pct": bonif_pct,
            "confidence": float(min_conf), "low_confidence": bool(low),
            "corrected_price": bool(corrected), "code_corrected": bool(code_corrected), "desc_raw": desc_raw,
            "cat_raw": cat,
        })
        product_subtotal += net_amount
        line_bonif_total += disc_amt

    # 整单 No roturas 行：保留为 factura 的负数行（不放进 excluir_de_productos）
    no_rot = D(str(summary.get("no_roturas") or 0))
    if no_rot:
        factura_lines.append({
            "code": "BONIF_NO_ROTURAS",
            "desc": "Bonificación por No roturas 0,40%",
            "qty": 1, "pu": float(no_rot), "bonif": 0,
            "subtotal": float(no_rot),
            "exempt": f"整单折扣行：按行金额比例分摊到每件成本",
        })

    subtotal_calc = sum((money(x["subtotal"]) or D(0) for x in factura_lines if x["code"] != "BONIF_NO_ROTURAS"), D(0))
    neto_calc = subtotal_calc + no_rot
    parsed_subtotal = summary.get("subtotal")
    parsed_neto = summary.get("neto")
    parsed_total = summary.get("total")
    iva_pct = summary.get("iva_pct")
    if parsed_subtotal is not None and not amount_close(parsed_subtotal, subtotal_calc):
        issues.append(f"票面 Subtotal {parsed_subtotal} ≠ 行合计 {subtotal_calc}")
    if parsed_neto is not None and not amount_close(parsed_neto, neto_calc):
        issues.append(f"票面净额 {parsed_neto} ≠ 计算净额 {neto_calc}")
    if parsed_subtotal is not None and amount_close(parsed_subtotal, subtotal_calc):
        subtotal_use = D(str(parsed_subtotal))
    else:
        subtotal_use = subtotal_calc
    neto_use = D(str(parsed_neto)) if parsed_neto is not None and amount_close(parsed_neto, neto_calc) else neto_calc

    impuestos = []
    if summary.get("iva_monto") is not None:
        impuestos.append({"name": f"IVA {float(iva_pct or 0):,.2f}%".replace(",", "."), "monto": summary["iva_monto"]})
    if summary.get("perc_iibb") is not None:
        impuestos.append({"name": "Percepción IIBB DNB (ARBA) 01/2004 4,00%", "monto": summary["perc_iibb"]})
    if summary.get("perc_iva") is not None:
        impuestos.append({"name": "Percepción I.V.A. RG (ARCA) 2408 3,00%", "monto": summary["perc_iva"]})
    tax_sum = sum((money(x["monto"]) or D(0) for x in impuestos), D(0))
    total_calc = neto_use + tax_sum
    total_use = D(str(parsed_total)) if parsed_total is not None and amount_close(parsed_total, total_calc) else total_calc
    if parsed_total is not None and not amount_close(parsed_total, total_calc):
        issues.append(f"票面总额 {parsed_total} ≠ 净额+税 {total_calc}")

    factura = {
        "numero": header["numero"] or "",
        "fecha": header["fecha"] or "",
        "tipo": header["tipo"] or "Factura Electrónica",
        "tipo_doc": "",  # pricing 阶段用 reglas.detect_tipo 填
        "proveedor": header["supplier"] or "",
        "cuit": header["cuit"] or "",
        "cae": header["cae"] or "",
        "cae_venc": header["cae_venc"] or "",
        "neto": float(neto_use.quantize(D("0.01"))),
        "impuestos": impuestos,
        "total": float(total_use.quantize(D("0.01"))),
        "lineas": factura_lines,
    }
    meta = {
        "items": items_meta,
        "issues": issues,
        "summary": summary,
        "header": header,
        "subtotal_calc": str(subtotal_calc),
        "neto_calc": str(neto_calc),
        "no_roturas": str(no_rot),
        "line_bonif_total": str(line_bonif_total),
        "global_discount_factor": str((neto_use / subtotal_use) if subtotal_use else D(1)),
        "iva_pct": iva_pct,
        "total_calc": str(total_calc),
        "width": width, "height": height,
    }
    return {"factura": factura, "meta": meta}
