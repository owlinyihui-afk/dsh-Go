#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""出卡 + 核验 + 可选入历史（v1.6）

- 先离线渲染并校验卡片，再决定是否入历史；
- 非采购单据（报价/价目单/订单）或核对有硬错误：仍可出“待确认”草稿卡，但不入历史；
- 入历史失败不再导致本次卡片丢失；
- 同单号旧的 _pN.jpg 会先清理，避免多页改单页后残留旧页。
"""
import sys, tempfile, subprocess, os
from pathlib import Path
from PIL import Image
from hist import cmd_add

j, out, num = sys.argv[1:4]
out = Path(out)
out.mkdir(parents=True, exist_ok=True)

with tempfile.TemporaryDirectory(dir=out) as d:
    target = Path(d) / f"卡片_{num}.jpg"
    subprocess.run([sys.executable, str(Path(__file__).with_name("card2.py")),
                    j, "-o", str(target)], check=True, stdout=subprocess.DEVNULL)
    files = sorted(Path(d).glob("*.jpg"))
    if not files:
        sys.exit("未生成卡片")
    for f in files:
        with Image.open(f) as im:
            im.verify()

    try:
        cmd_add(j)
        hist_status = "OK"
    except SystemExit as e:
        hist_status = f"SKIPPED: {e}"
    except Exception as e:
        hist_status = f"ERROR: {e}"
    if hist_status != "OK":
        print("HISTORY_SKIPPED=" + hist_status)

    # 清理同单号旧页，防止 _p2.jpg 残留
    for old in list(out.glob(f"卡片_{num}.jpg")) + list(out.glob(f"卡片_{num}_p*.jpg")):
        try:
            old.unlink()
        except FileNotFoundError:
            pass
    for f in files:
        dest = out / f.name
        os.replace(f, dest)
        print("CARD=" + str(dest))

    # 卡片发布后重建清单：插件面板按清单显示卡片与原单关系。
    try:
        from cards_manifest import build_manifest
        build_manifest(out)
    except Exception as e:
        print("MANIFEST_SKIPPED=" + repr(e))
