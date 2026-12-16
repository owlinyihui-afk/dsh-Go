"""确认后的本地学习：样本、商品词条和版面规则。

只保存已经出卡确认的数据，限制样本数量；不训练模型权重，也不执行 AI 生成的代码。
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any

from .paths import LEARN_DIR

MAX_SAMPLES = 200


def _root() -> Path:
    d = Path(os.environ.get("BAODIAN_LEARN_DIR", str(LEARN_DIR)))
    d.mkdir(parents=True, exist_ok=True)
    return d


def _read(name: str, default: Any) -> Any:
    p = _root() / name
    if not p.exists():
        return default
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def _write(name: str, value: Any) -> None:
    p = _root() / name
    data = json.dumps(value, ensure_ascii=False, indent=1)
    fd, tmp = tempfile.mkstemp(prefix=name + ".", dir=str(p.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(data)
        os.replace(tmp, p)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _key(text: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text or "").lower())


def _num(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except Exception:
        return default


def get_learned_products() -> dict[str, dict[str, str]]:
    data = _read("products.json", {})
    return data if isinstance(data, dict) else {}


def get_layout_rule(supplier: str) -> dict[str, Any] | None:
    rules = _read("rules.json", {})
    if not isinstance(rules, dict):
        return None
    rule = rules.get(_key(supplier))
    return rule if isinstance(rule, dict) and rule.get("code_x") else None


def get_ai_examples(supplier: str, limit: int = 2) -> list[dict[str, Any]]:
    """返回少量已确认样例，供 AI 兜底时参考版面和该供应商写法。"""
    samples = _read("samples.json", [])
    if not isinstance(samples, list):
        return []
    sk = _key(supplier)
    chosen = [s for s in samples if isinstance(s, dict) and (not sk or _key(s.get("supplier")) == sk)]
    if not chosen and not sk:
        chosen = [s for s in samples if isinstance(s, dict)]
    chosen = sorted(chosen, key=lambda s: s.get("updated", 0), reverse=True)[:max(0, int(limit))]
    out = []
    for s in chosen:
        lines = s.get("lineas") or []
        out.append({
            "supplier": s.get("supplier", ""),
            "document_type": s.get("tipo", ""),
            "numero": s.get("numero", ""),
            "fecha": s.get("fecha", ""),
            "lineas": lines[:40],
        })
    return out


def learn_from_confirmed(record: dict[str, Any], factura: dict[str, Any],
                         ocr: dict[str, Any] | None, source: str = "local") -> dict[str, Any]:
    """把出卡成功的记录变成可复用的本地知识。

    - 已验证样本：最多保留 MAX_SAMPLES 张，按供应商+单号去重；
    - 商品词条：中文名、规格、类别等，供本地解析器和 AI 提示复用；
    - 版面规则：从成功单据的 OCR 中归纳编码列范围，供本地解析兜底。
    """
    supplier = str(record.get("supplier") or factura.get("proveedor") or "").strip()
    numero = str(record.get("numero") or factura.get("numero") or "").strip()
    now = int(time.time())

    products = _read("products.json", {})
    if not isinstance(products, dict):
        products = {}
    added_products = 0
    for it in record.get("items") or []:
        code = str(it.get("code") or "").strip()
        if not code or code == "BONIF_NO_ROTURAS":
            continue
        products[code] = {
            "cn": it.get("cn") or it.get("es") or code,
            "es": it.get("es") or it.get("cn") or code,
            "spec": it.get("spec") or "",
            "cat": it.get("cat") or "normal",
            "unit": it.get("unit") or "袋",
            "supplier": supplier,
            "updated": now,
        }
        added_products += 1
    _write("products.json", products)

    samples = _read("samples.json", [])
    if not isinstance(samples, list):
        samples = []
    sample_key = f"{_key(supplier)}|{numero}"
    sample = {
        "key": sample_key,
        "supplier": supplier,
        "numero": numero,
        "tipo": factura.get("tipo") or record.get("tipo") or "",
        "fecha": factura.get("fecha") or record.get("fecha") or "",
        "source": source,
        "lineas": [
            {k: ln.get(k) for k in ("code", "desc", "qty", "pu", "bonif", "subtotal")}
            for ln in (factura.get("lineas") or []) if isinstance(ln, dict)
        ],
        "updated": now,
    }
    samples = [s for s in samples if isinstance(s, dict) and s.get("key") != sample_key]
    samples.append(sample)
    samples = sorted(samples, key=lambda s: s.get("updated", 0), reverse=True)[:MAX_SAMPLES]
    _write("samples.json", samples)

    layout_updated = False
    if ocr and supplier:
        rule = _derive_layout_rule(ocr, factura)
        if rule:
            rules = _read("rules.json", {})
            if not isinstance(rules, dict):
                rules = {}
            old = rules.get(_key(supplier)) or {}
            rule["samples"] = int(old.get("samples") or 0) + 1
            rule["supplier"] = supplier
            rule["updated"] = now
            rules[_key(supplier)] = rule
            _write("rules.json", rules)
            layout_updated = True

    return {
        "ok": True, "supplier": supplier, "numero": numero,
        "samples": len(samples), "products": len(products),
        "learned_products": added_products, "layout_updated": layout_updated,
    }


def _derive_layout_rule(ocr: dict[str, Any], factura: dict[str, Any]) -> dict[str, Any] | None:
    try:
        width, height = float(ocr.get("width") or 0), float(ocr.get("height") or 0)
    except Exception:
        return None
    if width <= 0 or height <= 0:
        return None
    codes = {
        str(ln.get("code") or "").strip()
        for ln in (factura.get("lineas") or [])
        if isinstance(ln, dict) and str(ln.get("code") or "").strip() not in ("", "BONIF_NO_ROTURAS")
    }
    xs, ys = [], []
    for ln in ocr.get("lines") or []:
        try:
            if str(ln.get("text") or "").strip() not in codes:
                continue
            x, y = float(ln.get("x") or 0), float(ln.get("y") or 0)
        except Exception:
            continue
        if 0 <= x / width <= 0.5 and 0.1 <= y / height <= 0.9:
            xs.append(x / width)
            ys.append(y / height)
    if len(xs) < 2:
        return None
    code_x = [max(0.0, min(xs) - 0.025), min(0.5, max(xs) + 0.025)]
    code_y = [max(0.05, min(ys) - 0.03), min(0.95, max(ys) + 0.03)]
    if code_x[1] - code_x[0] > 0.35:
        return None
    return {
        "code_x": [round(code_x[0], 4), round(code_x[1], 4)],
        "code_y": [round(code_y[0], 4), round(code_y[1], 4)],
    }
