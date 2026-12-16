#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""只重出卡片：换图或补图后，让卡片 JPG 跟着记录里的 img 更新；不入历史。

用法：
  python3 scripts/rebuild_cards.py 单据/<单号>.json [输出目录]
"""
import os
import re
import sys
import tempfile
import subprocess
from pathlib import Path

from PIL import Image


def main(j, out, num):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as d:
        target = Path(d) / f"卡片_{num}.jpg"
        subprocess.run(
            [sys.executable, str(Path(__file__).with_name("card2.py")), j, "-o", str(target)],
            check=True, stdout=subprocess.DEVNULL,
        )
        files = sorted(Path(d).glob("*.jpg"))
        if not files:
            sys.exit("未生成卡片")
        for f in files:
            with Image.open(f) as im:
                im.verify()
        for old in list(out.glob(f"卡片_{num}.jpg")) + list(out.glob(f"卡片_{num}_p*.jpg")):
            try:
                old.unlink()
            except FileNotFoundError:
                pass
        for f in files:
            dest = out / f.name
            os.replace(f, dest)
            print("CARD=" + str(dest))
    try:
        from cards_manifest import build_manifest
        build_manifest(out)
    except Exception as e:
        print("MANIFEST_SKIPPED=" + repr(e))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    record = sys.argv[1]
    out = sys.argv[2] if len(sys.argv) > 2 else os.getenv("SUPER_OUTPUT", "/sdcard/超市")
    import json
    with open(record, encoding="utf-8") as f:
        num = str(json.load(f).get("numero") or "")
    if not re.fullmatch(r"[\w.-]+", num):
        sys.exit("记录缺少合法单号")
    main(record, out, num)
