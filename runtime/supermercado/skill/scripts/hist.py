#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""历史价格库 v2.0（schema v1.6）—— 只记真实采购；报价/价目单/订单另存参考价

用法：
  python3 scripts/hist.py add 单据/0005-00018804.json       # 出卡后自动入账（仅采购单）
  python3 scripts/hist.py add 单据/x.json --force           # 覆盖重录
  python3 scripts/hist.py rebuild                           # 全部重算采购历史 + 参考价
  python3 scripts/hist.py price 51081 [SUPPLIER_ID]         # 某编码的真实采购历史
  python3 scripts/hist.py ref <编码或文本>                   # 报价/价目单参考价
  python3 scripts/hist.py changed                           # 最近两次采购售价变化
  python3 scripts/hist.py top 20                            # 采购累计件数

规则：
  - 只有 doc_kind ∈ {factura, remito, recibo}、purchase_eligible=true、
    有对应原件、且 check.py 无硬错误的记录才进 historico.csv。
  - presupuesto / lista_precios / pedido / nota_pedido / factura_presupuesto 等
    非采购单据进 reference_prices.csv，永不混入采购趋势。
  - 供应商身份用 supplier_id，不再用长显示名；同供应商+编码才做 15% 变化提醒。
"""
import csv, json, os, sys, tempfile, fcntl, tarfile
from pathlib import Path
from check import main as validate, money
from decimal import Decimal as D

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "historico.csv"
REF_DB = ROOT / "data" / "reference_prices.csv"
DOCS = ROOT / "单据"
FIELDS = ["fecha", "numero", "proveedor", "supplier_id", "doc_kind",
          "code", "cn", "es", "qty", "costo", "price", "cat",
          "purchase_eligible", "record"]
PURCHASE_KINDS = {"factura", "remito", "recibo"}


def load(db=DB):
    if not db.exists():
        return []
    with open(db, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def save(rows, db=DB):
    os.makedirs(db.parent, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=db.parent, delete=False,
                                     encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in FIELDS})
    os.replace(f.name, db)


def clean(s):
    return str(s).replace(",", " ").replace("\n", " ").strip()


def rel_record(path):
    p = Path(path).resolve()
    try:
        return str(p.relative_to(ROOT.resolve()))
    except ValueError:
        return str(path)


def make_row(spec, it, path):
    return {
        "fecha": spec.get("fecha", ""),
        "numero": spec.get("numero", ""),
        "proveedor": spec.get("supplier", ""),
        "supplier_id": spec.get("supplier_id", ""),
        "doc_kind": spec.get("doc_kind", ""),
        "code": str(it.get("code", "")),
        "cn": clean(it.get("cn", "")),
        "es": clean(it.get("es", "")),
        "qty": str(it.get("qty", "")),
        "costo": str(it.get("cost", "")),
        "price": str(it.get("price", "")),
        "cat": clean(it.get("cat", "")),
        "purchase_eligible": "true" if spec.get("purchase_eligible") else "false",
        "record": rel_record(path),
    }


def snapshot(name_out):
    folder = Path(os.getenv("SUPER_BACKUP", "/sdcard/超市/备份"))
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as tmp:
        with tarfile.open(fileobj=tmp, mode="w:gz") as out:
            for name in ["data", "单据", "scripts", "SKILL.md", "01_超市AI报单工作手册.md"]:
                p = ROOT / name
                if p.exists():
                    out.add(p, arcname=name,
                            filter=lambda t: None if "__pycache__" in t.name or t.name.endswith(".lock") else t)
    os.replace(tmp.name, folder / name_out)


def _eligible(spec):
    return (bool(spec.get("purchase_eligible")) and
            str(spec.get("doc_kind") or "").lower() in PURCHASE_KINDS)


def cmd_add(path, force=False):
    spec = json.load(open(path, encoding="utf-8"))
    if any(x in str(spec.get("status", "")) for x in ("待确认", "草稿", "待核")):
        sys.exit("待确认记录禁止入采购历史")
    numero = str(spec.get("numero", "")).strip()
    if not numero:
        sys.exit("单据 JSON 缺 numero")
    if Path(numero).name != numero or not str(spec.get("supplier_id") or "").strip():
        sys.exit("单号或 supplier_id 异常")
    if not _eligible(spec):
        sys.exit(f"非采购单据（doc_kind={spec.get('doc_kind')}），未计入采购历史；报价/价目单/订单进入 reference_prices.csv")
    fact = Path(path).with_name(Path(path).stem + "_factura.json")
    if not fact.is_file():
        sys.exit("缺票面原件，暂停写入历史")
    if validate(["--quiet", "--factura", str(fact), "--record", path]):
        sys.exit("对账存在硬错误，暂停写入历史")
    if spec.get("tipo_doc") not in ("blanco", "negro") or spec.get("iva_pct") is None or spec.get("factor_coste") is None:
        sys.exit("缺黑白单/税率/factor_coste，暂停写入历史")

    lock = open(str(DB) + ".lock", "a")
    fcntl.flock(lock, fcntl.LOCK_EX)
    rows = load()
    supplier_id = str(spec.get("supplier_id") or "")
    same = lambda r: str(r.get("supplier_id") or "") == supplier_id and str(r.get("numero") or "") == numero
    prior = [r for r in rows if same(r)]
    prev = {}
    for r in rows:
        if not same(r) and str(r.get("supplier_id") or "") == supplier_id and r.get("code"):
            prev[str(r.get("code"))] = r
    add = [make_row(spec, it, path) for it in spec.get("items", [])]
    if prior and not force:
        if prior != add:
            sys.exit("同供应商同单号内容不同，暂停覆盖，请核对")
        print("重复单据，已跳过")
        return
    for r in add:
        if not r["code"]:
            continue
        old = prev.get(r["code"])
        if not old:
            continue
        for field, label in [("costo", "成本"), ("price", "售价")]:
            a, b = money(old.get(field)), money(r.get(field))
            if a and a > 0 and b is not None and abs(b - a) >= a * D("0.15"):
                print(f"[提醒] {r['code']} {label} {a} → {b} ({(b/a-1)*100:+.1f}%)，请核对规格")
    try:
        snapshot("最近写入前.tar.gz")
    except OSError as e:
        print("警告：写入前备份失败", e)
    save([r for r in rows if not same(r)] + add, DB)
    try:
        snapshot("最新档案.tar.gz")
    except OSError as e:
        print("警告：历史已写入，最新备份失败", e)
    print(f"+ {len(add)} 行入账 · 库内共 {len(rows)-len(prior)+len(add)} 行 → {DB}")


def cmd_rebuild():
    """重算历史：采购单须有原件且 check 通过；非采购单进入参考价。"""
    history, ref, excluded = [], [], []
    for p in sorted(DOCS.glob("*.json")):
        if p.name.endswith(("_factura.json", "_imgs.json")):
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception as e:
            excluded.append((str(p), f"JSON 读取失败: {e}"))
            continue
        rel = str(p.relative_to(ROOT))
        kind = str(d.get("doc_kind") or "")
        purchase = bool(d.get("purchase_eligible"))
        fact = p.with_name(p.stem + "_factura.json")
        if purchase:
            if kind not in PURCHASE_KINDS:
                excluded.append((rel, f"采购标记但 doc_kind={kind} 不在采购类型"))
                continue
            if not fact.is_file():
                excluded.append((rel, "缺原件"))
                continue
            if validate(["--quiet", "--factura", str(fact), "--record", str(p)]):
                excluded.append((rel, "核对存在硬错误"))
                continue
            for it in d.get("items", []):
                history.append(make_row(d, it, p))
        else:
            for it in d.get("items", []):
                ref.append(make_row(d, it, p))

    try:
        snapshot("重建历史前.tar.gz")
    except OSError as e:
        print("警告：重建前备份失败", e)
    save(history, DB)
    save(ref, REF_DB)
    try:
        snapshot("最新档案.tar.gz")
    except OSError as e:
        print("警告：重建后备份失败", e)
    print(f"REBUILD 采购历史={len(history)} 行 / {len(set(r['numero'] for r in history))} 单；参考价={len(ref)} 行 / {len(set(r['numero'] for r in ref))} 单；未入历史={len(excluded)} 份")
    for p, why in excluded:
        print(f"  排除 {Path(p).name}: {why}")
    return 0


def cmd_price(code, supplier_id=None):
    rows = [r for r in load() if r.get("code") == str(code)]
    if supplier_id:
        rows = [r for r in rows if r.get("supplier_id") == supplier_id]
    if not rows:
        print(f"无 {code} 的真实采购历史记录")
        return
    print(f"编码 {code} · {rows[-1]['cn']}（{rows[-1]['es']}）")
    prev = None
    for r in rows:
        chg = ""
        if prev and prev.get("price"):
            a, b = D(prev["price"]), D(r.get("price") or 0)
            if b:
                pct = (b - a) / a * 100
                chg = f"  ({'+' if pct >= 0 else ''}{pct:.1f}%)"
        print(f"  {r['fecha']:<11} {r['numero']:<15} {r.get('supplier_id',''):<12} {r['qty']:>4}件  净成本 {r['costo']:>9}  售价 {r['price']:>7}{chg}")
        prev = r


def cmd_ref(code):
    rows = load(REF_DB)
    key = str(code or "").lower()
    hit = [r for r in rows if key in " ".join(str(r.get(k, "")) for k in ("code", "cn", "es", "numero")).lower()]
    if not hit:
        print(f"无参考价匹配：{code}")
        return
    for r in hit[:50]:
        print(f"{r['fecha']:<11} {r['numero']:<15} {r.get('doc_kind',''):<15} {r['code']:<8} {r['cn'][:26]:<28} 成本 {r['costo']:>9} 售价 {r['price']:>7}")


def cmd_changed():
    seen = {}
    for r in load():
        if not r.get("code"):
            continue
        key = (r.get("supplier_id", ""), r["code"])
        seen.setdefault(key, []).append(r)
    n = 0
    for (sid, code), rs in seen.items():
        if len(rs) < 2:
            continue
        a, b = rs[-2], rs[-1]
        if a.get("price") and b.get("price") and a["price"] != b["price"]:
            try:
                pct = (D(b["price"]) - D(a["price"])) / D(a["price"]) * 100
            except Exception:
                continue
            print(f"{sid:<12} {code:>8}  {b['cn'][:26]:<28} {a['price']:>7} → {b['price']:>7}  {'+' if pct>=0 else ''}{pct:.1f}%")
            n += 1
    if not n:
        print("暂无跨单变动（同一供应商同一编码至少出现两次）")


def cmd_top(k=20):
    agg = {}
    for r in load():
        if not r.get("code"):
            continue
        try:
            agg[r["code"]] = agg.get(r["code"], 0) + float(r["qty"] or 0)
        except ValueError:
            pass
    for code, q in sorted(agg.items(), key=lambda x: -x[1])[:int(k)]:
        print(f"{q:8.0f} 件  {code}")


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a:
        print(__doc__)
        sys.exit(0)
    c = a[0]
    if c == "add" and len(a) > 1:
        cmd_add(a[1], "--force" in a)
    elif c == "rebuild":
        cmd_rebuild()
    elif c == "price" and len(a) > 1:
        cmd_price(a[1], a[2] if len(a) > 2 else None)
    elif c == "ref" and len(a) > 1:
        cmd_ref(a[1])
    elif c == "changed":
        cmd_changed()
    elif c == "top":
        cmd_top(a[1] if len(a) > 1 else 20)
    else:
        print(__doc__)
        sys.exit(2)
