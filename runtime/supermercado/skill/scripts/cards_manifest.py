#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 /sdcard/超市/cards.manifest.json。

卡片生成/发布后自动重建清单：卡片文件、页码范围、票据日期、对应原单。
插件面板只读这份清单，不再靠文件名猜对应关系。

用法：
  python3 scripts/cards_manifest.py [卡片目录]
"""
import json, os, re, sys
from datetime import datetime
from pathlib import Path

CARD_RE = re.compile(r"^卡片_(.+?)(?:_p(\d+))?\.(jpe?g)$", re.I)
ORIG_RE = re.compile(r"\.(jpe?g|png)$", re.I)

DEFAULT_OUT = Path(os.environ.get("DSH_SUPER_CARDS_DIR", "/sdcard/超市"))
DEFAULT_DOCS = Path(__file__).resolve().parent.parent / "单据"


def parse_fecha(value):
    """12/12/2026 或 2026-12-12 → 2026-12-12。"""
    text = str(value or "").strip()
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            pass
    return ""


def business_date(source_dir, group):
    for name in (f"{group}.json", f"{group}_factura.json"):
        p = Path(source_dir) / name
        try:
            data = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        d = parse_fecha(data.get("fecha"))
        if d:
            return d
    return ""


def read_links(out_dir):
    # 可选的逐页对应表：{单号: [[第1页的原单文件名…], [第2页…]]}
    for p in (Path(out_dir) / "原单对应.json", Path(out_dir) / "links.json"):
        try:
            data = json.load(open(p, encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            continue
    return {}


def originals_for_page(group, page, total_pages, originals, links):
    explicit = links.get(group)
    if isinstance(explicit, list):
        files = explicit[page - 1] if page - 1 < len(explicit) else None
        if isinstance(files, list):
            picked = [f for f in originals if f in set(map(os.path.basename, map(str, files)))]
            if picked:
                return picked
    if not originals:
        return []
    n = len(originals)
    i = max(0, min(page - 1, total_pages - 1))
    if n <= total_pages:
        return [originals[min(n - 1, (i * n) // total_pages)]]
    start = (i * n) // total_pages
    end = max(start + 1, ((i + 1) * n) // total_pages)
    return originals[start:end]


def original_files(orig_dir, group):
    try:
        names = [n for n in os.listdir(orig_dir) if ORIG_RE.search(n)]
    except OSError:
        return []

    def idx(name):
        base = os.path.splitext(name)[0]
        if base == group:
            return 0
        if base.startswith(group + "_") and base[len(group) + 1:].isdigit():
            return int(base[len(group) + 1:])
        return None

    hits = [(idx(n), n) for n in names if idx(n) is not None]
    hits.sort()
    return [n for _, n in hits]


def build_manifest(out_dir=None, source_dir=None):
    out_dir = Path(out_dir or DEFAULT_OUT)
    source_dir = Path(source_dir or DEFAULT_DOCS)
    orig_dir = out_dir / "原单"
    links = read_links(out_dir)
    groups = {}
    try:
        names = os.listdir(out_dir)
    except OSError:
        names = []
    for name in names:
        m = CARD_RE.match(name)
        if not m:
            continue
        group, page = m.group(1), int(m.group(2) or 1)
        groups.setdefault(group, []).append((page, name))

    cards = []
    for group in sorted(groups):
        items = sorted(groups[group])
        total = len(items)
        origs = original_files(orig_dir, group)
        date = business_date(source_dir, group)
        for page, name in items:
            p = out_dir / name
            try:
                st = p.stat()
            except OSError:
                continue
            cards.append({
                "id": f"{group}·p{page}",
                "group": group,
                "page": page,
                "totalPages": total,
                "file": name,
                "businessDate": date,
                "mtime": round(st.st_mtime_ms) if hasattr(st, "st_mtime_ms") else round(st.st_mtime * 1000),
                "size": st.st_size,
                "originals": originals_for_page(group, page, total, origs, links),
            })

    manifest = {
        "version": 1,
        "updatedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
        "cards": cards,
    }
    target = out_dir / "cards.manifest.json"
    tmp = out_dir / f".cards.manifest.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    os.replace(tmp, target)
    return manifest


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else None
    m = build_manifest(out)
    print(f"manifest cards={len(m['cards'])} -> {Path(out or DEFAULT_OUT) / 'cards.manifest.json'}")
