## 0. 触发与一键执行
**触发**：单据附件（Factura/Remito/Pedido/Presupuesto/Lista de precios/PDF/照片/WhatsApp 截图），或「报单」「核价」「算一下」「这张单怎么报价」「这单赚多少」「建档」「比价」。
**快通道（默认走这条，上班用）**
1. `bash scripts/fast.sh 单据图.jpg` —— 0.1 秒：自动判方向摆正 + 切出〔表头 / 明细 / 合计〕三张放大图，**只读这三张**，不读全图缩略图；方向或裁剪不可靠时查看完整图，必要时请求清晰原图。
2. 抄行写 `单据/<单>_factura.json`（票面原文）+ `单据/<单>.json`（卡片数据）。
3. `bash scripts/commit.sh 单据/<单>.json` —— 离线预渲染、校验、仅把可核验采购记入历史、发布卡片。
   （补图独立：`python3 scripts/autoimg.py 单据/<单>.json`；旧命令 `pics.sh` 只是同一入口的别名，不再单独实现一套）
4. 回复：一行结论 + 卡片 + ≤3 行说明 + 明细表 + 待确认。
**禁令**：不许 `pip install`、不许投影/切行/逐块 OCR 试探、不许临场写图像处理代码——预处理只用 `fast.sh`。上班节奏目标：**单 20–30 秒**。

**固定动作**（顺序不要乱）：
1. 读单 → 抄头/抄行/对账三次（§1–§2）
2. 算成本与售价（§3），数量口径按 §4
3. 写 `单据/<单号>.json`（卡片数据）+ `单据/<单号>_factura.json`（票面原件留档：逐行原文金额，不许改）
4. `bash scripts/commit.sh 单据/<单号>.json` — 主流程，先校验后出卡，仅把可核验采购入历史；`run.sh` 走同一发布器，只多一个计时。核对有 BAD 或关键字段未确认 → 只出草稿卡（`card2.py` + 草稿副本 `status=待确认`），不调用 `commit.sh`。
5. 回复：顶部一行 + 贴卡片图 + ≤3 行说明 + 明细表 + 待确认
**自检**：`python3 scripts/reglas.py` 打印「自检通过」= 核价器可用；`python3 scripts/check.py --factura 单据/<单号>_factura.json --record 单据/<单号>.json` 无 BAD = 票面三次对账 + 卡片一致性 + 证据判定 + 逐项核对通过（容差内分位差显示为 INFO）；`commit.sh` 结尾返回 `CARD=` 路径 = 卡片可用；`bash scripts/selfcheck.sh` + `python3 tests/regression.py` + `python3 tests/advanced.py` 一键回归。
**配图独立（老板定版 2026-12-12）**：出单时不抓图，缺图一律走「无图」占位，**先出卡**；图放在出单之后单独补。
- 出单环节：`commit.sh` / `run.sh` 不抓图、不等图，缺图直接占位。
- 补图环节（事后，我自己跑，不用问老板）：`python3 scripts/autoimg.py 单据/<单>.json` —— 只补 img 为空或缺文件的行，已有图不动；品牌、容量/重量、口味/规格三项校验不过就保持无图。
- 生效方式：默认只回填记录 `img` 字段、不重出卡；加 `--render` 才会调用 `rebuild_cards.py` 重出卡片（不入历史）。下次再查这张单时图自动带上。
- `NO_AUTOIMG=1` 可整体关闭；旧的 `pics.sh` 已改为 `autoimg.py` 的薄别名，旧 `pics.py` 只保留校验库。
**改规则**：利润倍率/取整只改 `rules/pricing.json`；行为规则先记 `learning/` 候选，经确认和回归后改唯一执行来源（SKILL 或对应模块/脚本），不同时改多处重复规则。`~/.dsh/skills/supermercado-baodian` 是软链接，改完即生效，不用重装。
