#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自动补图 v1.2 —— 只补缺图行，已有图不动，手动换过的图永不覆盖；校验不过就留「无图」

用法：
  python3 scripts/autoimg.py 单据/<单>.json [--limit N] [--dry] [--index N] [--render] [--out DIR]
  环境变量 NO_AUTOIMG=1 可整体关闭（run.sh 会遵守）

判定「缺图」：img 字段为空，或 img_dir 里对应文件不存在；img_source=manual 的行跳过。
来源：VTEX 公开接口（Jumbo / MásOnline）。命中后用 pics.compatible 做三重校验：
  ①品牌（记录 brand 或票面首词锚点）在候选品名里；
  ②容量/重量一致，候选缺容量时也不收；
  ③去除通用品类词/包装码后，口味与规格关键词逐项在候选品名里。
任一不过即放弃该行并打印 MISS，绝不拿相似包装顶替。
"""
import io, json, os, re, sys, urllib.request, subprocess, datetime
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from imgs import search                     # noqa: E402
from pics import compatible                 # noqa: E402

UA = {"User-Agent": "Mozilla/5.0"}
VOLW = re.compile(r"(\d+(?:[.,]\d+)?)\s*(ml|lts|lt|l|cc|gr|g|kg)\b", re.I)
STOP = {"promo", "pack", "x", "un", "uni", "oferta"}


def clean(s):
    s = re.sub(r"[,\s]+", " ", s or "").strip()
    return s


def queries(es):
    """由票面原文生成搜索词：全串 / 去促销号 / 品牌+容量。"""
    t = clean(es)
    q = [t[:60]]
    body = re.sub(r"\b(PROMO|X\d+|\d{2,4})\b", " ", t, flags=re.I)
    body = re.sub(r"\s+", " ", body).strip()
    if body and body != t:
        q.append(body[:60])
    words = t.split()
    vols = VOLW.findall(t)
    if words and vols:
        q.append(f"{words[0]} {vols[0][0]}{vols[0][1]}")
    out = []
    for x in q:
        x = x.strip()
        if x and x.lower() not in [y.lower() for y in out]:
            out.append(x)
    return out[:3]


def pick_checked(es, spec, brand=""):
    """在多个搜索词里找一个通过品牌+容量校验的候选。
    brand：单据级品牌（记录里 write "brand" 字段），必须出现在商品名里。"""
    for term in queries(es):
        try:
            cands = search("https://www.masonline.com.ar", term, 10)
        except Exception:
            cands = []
        if not cands:
            try:
                cands = search("https://www.jumbo.com.ar", term, 10)
            except Exception:
                cands = []
        for p in cands:
            name = p.get("productName", "")
            ok, why = compatible(es, spec, name, brand)
            if not ok:
                continue
            return p, name
    return None, ""


def download(p, path):
    url = p["items"][0]["images"][0]["imageUrl"]
    raw = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30).read()
    im = Image.open(io.BytesIO(raw)).convert("RGB")
    im.thumbnail((220, 220))
    im.save(path, "JPEG", quality=85, optimize=True)
    return path


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    if os.getenv('NO_AUTOIMG')=='1': return 0
    rec_path = argv[0]
    limit = int(argv[argv.index("--limit") + 1]) if "--limit" in argv else None
    only = int(argv[argv.index("--index") + 1]) if "--index" in argv else None
    dry = "--dry" in argv
    rec = json.load(open(rec_path, encoding="utf-8"))
    img_dir = rec.get("img_dir") or "/sdcard/超市/图片"
    os.makedirs(img_dir, exist_ok=True)

    todo = []
    for i, it in enumerate(rec.get("items", []), 1):
        if only is not None and i != only:
            continue
        if it.get("img_source") == "manual":
            continue                                     # 手动换图优先，自动流程不碰
        f = it.get("img") or ""
        if f and os.path.exists(os.path.join(img_dir, f)):
            continue                                     # 已有图，不动
        todo.append((i, it))
    if limit:
        todo = todo[:limit]
    if not todo:
        print("AUTOIMG=0/0 全部已有图，无需补图")
        return 0

    ok = 0
    import hashlib, tempfile
    found = {}
    for n, (idx, it) in enumerate(todo, 1):
        code = str(it.get("code") or f"L{idx:02d}")
        es = it.get("es") or it.get("cn") or ""
        spec = it.get("spec") or ""
        prefix=hashlib.sha256((str(rec.get("supplier"))+":"+str(rec.get("numero"))+":"+es+":"+spec).encode()).hexdigest()[:16]
        fname = f"{prefix}_{idx:02d}_{re.sub(r'[^0-9A-Za-z]+','',code)[:12]}.jpg"
        path = os.path.join(img_dir, fname)
        try:
            p, name = pick_checked(es, spec, str(rec.get("brand") or ""))
        except Exception as e:
            p, name = None, f"ERROR {e}"
        if not p:
            print(f"MISS {code} | {es[:40]}")
            continue
        if dry:
            print(f"DRY  {code} -> {name}")
            continue
        try:
            download(p, path)
        except Exception as e:
            print(f"FAIL {code} | {e}")
            continue
        found[idx] = fname
        ok += 1
        print(f"OK   {code} -> {name}")

    if not dry and ok:
        # 写回前重新读一次记录：找图期间用户可能刚手动换过图，手动图优先，不能被旧数据覆盖。
        try:
            with open(rec_path, encoding="utf-8") as fh:
                fresh = json.load(fh)
        except Exception:
            fresh = rec
        stamp = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
        for idx, fname in found.items():
            items = fresh.get("items") or []
            if idx < 1 or idx > len(items):
                continue
            it = items[idx - 1]
            if it.get("img_source") == "manual":
                continue
            it["img"] = fname
            it["img_source"] = "auto"
            it["img_checked_at"] = stamp
        rec = fresh
        with tempfile.NamedTemporaryFile('w',dir=os.path.dirname(os.path.abspath(rec_path)),delete=False,encoding='utf8') as tmp:
            json.dump(rec,tmp,ensure_ascii=False,indent=1)
        os.replace(tmp.name,rec_path)
    if not dry and ok and "--render" in argv:
        out = argv[argv.index("--out") + 1] if "--out" in argv else os.getenv("SUPER_OUTPUT", "/sdcard/超市")
        try:
            subprocess.run([sys.executable, os.path.join(HERE, "rebuild_cards.py"), rec_path, out],
                           check=False, timeout=180)
        except Exception as e:
            print(f"RENDER_FAIL {e}")
    print(f"AUTOIMG={ok}/{len(todo)}  RECORD={rec_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
