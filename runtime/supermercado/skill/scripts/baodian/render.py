"""调用技能的 card2.py 出卡：不复制分页/绘制规则。"""
from __future__ import annotations

import glob
import os
import re
import subprocess
import sys
from pathlib import Path

from .paths import FONT_PATH, SCRIPTS_DIR


def render_cards(record_path, out_base, maxh: int = 2400, single: bool = False) -> list[str]:
    record_path = Path(record_path).resolve()
    out_base = Path(out_base).resolve()
    out_base.parent.mkdir(parents=True, exist_ok=True)
    root, _ext = os.path.splitext(str(out_base))
    for old in glob.glob(root + "*.jpg"):
        try:
            os.remove(old)
        except OSError:
            pass
    env = os.environ.copy()
    if FONT_PATH.exists():
        env["SUPER_FONT"] = str(FONT_PATH)
    args = [
        sys.executable, str(SCRIPTS_DIR / "card2.py"), str(record_path),
        "-o", str(out_base), "--maxh", str(maxh),
    ]
    if single:
        args.append("--single")
    subprocess.run(args, check=True, stdout=subprocess.DEVNULL, env=env,
                   cwd=str(record_path.parent))
    main_file = str(out_base)
    if single:
        return [main_file] if Path(main_file).exists() else []
    pages = glob.glob(root + "_p*.jpg")
    pages.sort(key=lambda p: int(re.search(r"_p(\d+)\.jpg$", p).group(1)))
    if not pages and Path(main_file).exists():
        return [main_file]
    return pages
