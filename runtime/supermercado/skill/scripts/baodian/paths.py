from __future__ import annotations

import os
import sys
from pathlib import Path

# 本包放在技能的 scripts/ 下：规则、数据只用技能这一份，不再带 APK 的 vendor 副本。
PIPELINE_DIR = Path(__file__).resolve().parent
SCRIPTS_DIR = PIPELINE_DIR.parent
DATA_DIR = Path(os.environ.get("BAODIAN_DATA_DIR", str(SCRIPTS_DIR.parent / "data")))
LEXICON_CSV = Path(os.environ.get("BAODIAN_LEXICON", str(DATA_DIR / "baodian_lexicon.csv")))
FONT_PATH = Path(os.environ.get("BAODIAN_FONT", str(DATA_DIR / "MiSansVF.ttf")))
LEARN_DIR = Path(os.environ.get("BAODIAN_LEARN_DIR", str(DATA_DIR / "learned")))

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

os.environ.setdefault("BAODIAN_FONT", str(FONT_PATH))
