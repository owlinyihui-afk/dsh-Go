#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""手动换商品图 / 解除手动锁（供 dsh-go 面板调用）。

用法：
  python3 scripts/setimg.py 单据/<单>.json --index N --file 相册图.jpg
  python3 scripts/setimg.py 单据/<单>.json --index N --reset

- 相册图缩到 220px 存进记录的 img_dir，写回 items[].img，标 img_source=manual；
- 自动补图流程会跳过 manual 行，不会把它冲掉；
- --reset 清掉 manual 锁和旧图，之后由 autoimg 重新找。
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path

from PIL import Image


def atomic_write(path, data):
    p = Path(path)
    with tempfile.NamedTemporaryFile("w", dir=str(p.parent), delete=False, encoding="utf-8") as tmp:
        json.dump(data, tmp, ensure_ascii=False, indent=1)
        name = tmp.name
    os.replace(name, p)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("record")
    ap.add_argument("--index", type=int, required=True)
    ap.add_argument("--file")
    ap.add_argument("--reset", action="store_true")
    a = ap.parse_args()

    with open(a.record, encoding="utf-8") as f:
        rec = json.load(f)
    items = rec.get("items") or []
    if a.index < 1 or a.index > len(items):
        raise SystemExit(f"序号超出范围：{a.index}")
    it = items[a.index - 1]
    if a.reset:
        it["img"] = ""
        it["img_source"] = "auto"
        it["img_checked_at"] = ""
        atomic_write(a.record, rec)
        print(json.dumps({"ok": True, "index": a.index, "source": "auto", "img": ""}, ensure_ascii=False))
        return
    if not a.file:
        raise SystemExit("需要 --file 或 --reset")

    img_dir = rec.get("img_dir") or "/sdcard/超市/图片"
    os.makedirs(img_dir, exist_ok=True)
    es = it.get("es") or it.get("cn") or ""
    spec = it.get("spec") or ""
    prefix = hashlib.sha256(
        (str(rec.get("supplier")) + ":" + str(rec.get("numero")) + ":" + es + ":" + spec).encode()
    ).hexdigest()[:16]
    code = re.sub(r"[^0-9A-Za-z]+", "", str(it.get("code") or ""))[:12]
    fname = f"{prefix}_{a.index:02d}_{code or 'M'}_manual.jpg"
    path = os.path.join(img_dir, fname)
    with Image.open(a.file) as im:
        im = im.convert("RGB")
        im.thumbnail((220, 220))
        im.save(path, "JPEG", quality=85, optimize=True)
    it["img"] = fname
    it["img_source"] = "manual"
    it["img_checked_at"] = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    atomic_write(a.record, rec)
    print(json.dumps({"ok": True, "index": a.index, "source": "manual", "img": fname}, ensure_ascii=False))


if __name__ == "__main__":
    main()
