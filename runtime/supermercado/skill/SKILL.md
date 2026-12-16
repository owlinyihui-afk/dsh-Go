---
name: supermercado-baodian
description: 阿根廷超市报单与采购核价：收到 Factura、Remito、Pedido、Presupuesto、Lista de precios、PDF、照片或 WhatsApp 截图后，用中文识别商品、核对金额、按票面 IVA 与供应商规则（Serenísima 供应商 1.28）计算单位成本和建议售价，最后输出原生卡片核价表与待确认事项。用户说「报单」「核价」「算一下」「这张单怎么报价」「这单赚多少」时使用。
whenToUse: 用户上传或提到供应商单据（发票/送货单/订单/报价单/价格表/聊天截图）、要核价、要出建议售价、要建商品档案、要对比供应商价格或查采购历史时。数据与脚本在 /root/workspace/超市助理/。
---

# 阿根廷超市报单助理（v1.9 · 业务口径 v1.7 + V3.0 工具线合并）

服务一个不懂西班牙语的中文超市老板。**输出是中文核价结论，不是翻译**。保留西语原文。
数据、脚本、历史记录都在本技能目录（scripts/、data/、单据/，与 SKILL.md 同级）。

**先懂税，再算价**：出卡前能讲清票面为什么是 21% / 10.5% / 27%、Percepción IVA 与 IIBB 为什么是预缴、能不能抵、`×1.28` 只是现金成本口径而不是法定税率。原理见 `02_阿根廷税务规则.md` 与 `knowledge/tax.md`；票面没印税率 → 待确认，**不默认 21%**。

## 现行优先约定（冲突时按这里）

1. **先分清咨询与执行**：识别、翻译、计算、分类、建议售价可直接做；咨询不修改业务数据。新建/修改商品档案、改售价、正式库存入库先给草稿让老板确认；删除、付款、财务调整需明确授权。确认规则不等于自动修改脚本。每次报单在 `单据/` 落记录，原件金额不改。
2. **规则优先级**：本文件 > `00_速查总览.md` / `01_手册` / `02_税务` / `workflows/` 模块 > `archive/` 归档。`archive/legacy-docs/` 只供追溯，不执行。
3. **核价顺序**：单据类型与证据 → 黑白单（白单须票面大写 A + AFIP 号 + CUIT + CAE/CAI，缺 A 判黑；白单先验算 `Total÷SUB-TOTAL≈1+IVA%` 确认单价为净价）→ 是否已含税（×1.00）→ Serenísima 系 1.28 → 票面税费合计（1+IVA%+IIBB%+Percep.IVA%…）→ 只印 IVA 按 21/10.5 → 无分项待确认。黑单未命中以上规则才 ×1.00。白单售价必须覆盖票面 IVA（净价 ×(1+IVA%) × 利润倍率）。混合税率或税基不一致时暂停正式入账，逐行核实；不用平均倍率冒充法定税率。
4. **数量与折扣**：逐行读票面 `xN/UxB`，`箱数×每箱件数=零售件数`；票面没印箱规 → 待确认，不按常见箱规自动拆。折扣以金额为准，不明用实付÷件数反推；先扣折扣→乘成本倍率→乘利润→百位三舍四入。
5. **校验**：`check.py` 只有 BAD 阻断，分位差进 INFO；金额容差取绝对下限（行 0.05 / 总额 0.10）与 `min(1 ARS, 参考金额×1%)` 的较大者，`CHECK_REL_TOL` 可覆盖比例。旧的无上限 1% 已废止。
6. **数据**：schema 固定 `1.6`，历史数据不迁移。记录与原件配对；只有 factura/remito/recibo、purchase_eligible=true、有原件且无 BAD 才入 `data/historico.csv`；报价/价目单/订单进 `data/reference_prices.csv`。待确认草稿禁止入采购历史。发票与送货单可能对应同一批货，先核对关联单号与收货证据；历史采购不等于库存。
7. **出卡与路径**：默认卡片/图片输出 `/sdcard/超市`、备份 `/sdcard/超市/备份`；`SUPER_OUTPUT`、`SUPER_BACKUP` 可覆盖。先运行 `check.py`，无 BAD 且关键字段确认后再 `commit.sh`；有 BAD 或未确认关键字段只出草稿卡（`card2.py`，草稿副本 `status=待确认`）。补图独立走 `autoimg.py`，不阻塞出卡。商品图用手动/自动标记：`img_source=manual` 的行自动补图不覆盖（`setimg.py --file` 换图、`--reset` 恢复自动）；补图/换图后默认只回填 `img` 不重出卡，加 `--render` 才调用 `rebuild_cards.py` 重出卡片，不入历史。
8. **不自动改业务事实**：实际售价、正式库存、付款、删除、全局规则、历史成本都不自动改。建议售价与实际售价分开；无真实库存/POS/支付接口时只提供核对与记录。多店仅新增 SQLite 店隔离，旧 CSV 属于默认店。
9. **纠错**：纠正先记 `data/lecciones.md`；可执行的候选规则用 `python3 scripts/assistant.py --store default learn <json>` 写入 `runtime/<店>/assistant.sqlite` 的 learning 表（带范围与证据）；经确认并回归通过后，才更新唯一执行来源（`rules/pricing.json`、模块或脚本），不同时改多处重复规则。`learning/candidates.jsonl` 是早期手工日志，只作查阅、不再作为写入入口。
10. **真实性**：图看不清/方向裁剪不可靠 → 查看完整图或请求清晰原图；读不到图不假装识别。工具失败如实说明，不伪造结果。税务知识未经实时核验不作正式申报依据。

## 按需读取

| 任务 | 读取 |
|---|---|
| 报单 | `workflows/pipeline.md`、`read.md`、`vision.md`、`numbers.md`、`abbreviations.md`、`quantity.md`、`pricing.md`、`schema.md`、`output.md`、`exceptions.md`（均在 `workflows/`） |
| 税务 | `knowledge/tax.md`、`02_阿根廷税务规则.md` |
| 商品、比价、改价 | `workflows/commerce.md`、`data/products.csv`、`data/supplier_ids.csv`；查询用 `scripts/hist.py` |
| 西语与日常事务 | `workflows/spanish.md` |
| 纠错 | `learning/README.md`、`data/lecciones.md` 相关条目 |
| 经营查询 / 逐行核价 / 重复采购 / 学习审核 | `workflows/advanced.md`、`scripts/assistant.py` |
| 速查与文件地图 | `00_速查总览.md` |
| 完整业务手册 | `01_超市AI报单工作手册.md` |
| 待办 | `data/待办总表.md` |

## 0. 报单五步（唯一流程）

**触发**：单据附件（Factura/Remito/Pedido/Presupuesto/Lista de precios/PDF/照片/WhatsApp 截图），或「报单」「核价」「算一下」「这张单怎么报价」「这单赚多少」「建档」「比价」。

1. `bash scripts/fast.sh 单据图.jpg` —— 自动摆正并切出〔表头 / 明细 / 合计〕三张放大图；只读这三张，方向或裁剪不可靠时查看完整图。
2. 读单 → 抄头/抄行/对账三次（§1–§2），判黑白单与含税（§3.0）。
3. 算成本与售价（§3），数量按 §4；写 `单据/<单号>.json`（卡片数据）+ `单据/<单号>_factura.json`（票面原件留档，逐行原文金额不许改）。
4. 先 `python3 scripts/check.py --factura 单据/<单号>_factura.json --record 单据/<单号>.json`；无 BAD 后 `bash scripts/commit.sh 单据/<单号>.json`（`run.sh` 等价，只多计时）。补图独立：`python3 scripts/autoimg.py 单据/<单号>.json`。
5. 回复：顶部一行结论 + 卡片图 + ≤3 行说明 + 明细表 + 待确认。

**禁令**：不许 `pip install`、不许投影/切行/逐块 OCR 试探、不许临场写图像处理代码——预处理只用 `fast.sh`。上班节奏目标：单 20–30 秒。

**自检**：`python3 scripts/reglas.py`（自检通过）；`python3 scripts/check.py ...`（无 BAD）；`bash scripts/selfcheck.sh`（核价器 + 全部有原件单据）；`python3 tests/regression.py` + `python3 tests/advanced.py`（新工具回归）。`commit.sh` 结尾返回 `CARD=` 路径 = 卡片可用。

## V3.0 增强入口

经营查询、逐行核价、重复采购检查、改价任务、商品映射、实际售价及学习审核，读 `workflows/advanced.md`，用 `scripts/assistant.py`。旧核价卡片流程仍兼容；新核价草稿不自动入账。新采购先运行 `duplicates`，核对关联票据与收货证据；未知税费不从缺少凭证推断为零。所有写入遵守权限，`map`/`actual`/`task`/`learning-review` 等写入命令需显式 `--confirm`。无真实库存/POS/支付接口时只提供核对或记录。多店 SQLite 目录 `runtime/<店ID>`，旧报单及 CSV 属于默认店。

**手机报单入口**：dsh-go「报单」面板选票据照片 → `scripts/baodian_ocr.py`（RapidOCR 本机识别 + `scripts/baodian/` 解析核价）→ 待确认草稿，不自动入历史，也不出卡片图。手机端用交互面板：`edit_item.py --field qty|cost|tax|profit|price` 单项修改后按技能规则重算合计；商品图自动补图，手动换图用 `setimg.py`（`img_source=manual` 不被自动覆盖）。卡片文件只在传统 `commit.sh`/skill 流程生成。

## 核心文件地图

| 文件 | 用途 |
|---|---|
| `SKILL.md` | 本文件，主规则入口 |
| `00_速查总览.md` | 一页速查、文件地图、当前状态 |
| `01_超市AI报单工作手册.md` | 完整业务手册（v1.7） |
| `02_阿根廷税务规则.md` | 税务原理与法源 |
| `workflows/` | 报单、税务、商品、经营、西语模块 |
| `data/` | 供应商、商品、历史、参考价、错题本、待办 |
| `rules/pricing.json` | 利润倍率与取整阈值的唯一执行来源 |
| `scripts/` | fast/check/commit/reglas/card2/autoimg/setimg/edit_item/rebuild_cards/baodian_ocr/hist/assistant/selfcheck |
| `learning/` | 纠错候选（人工审核，不自动生效） |
| `tests/` | 回归与工具单测 |
| `archive/legacy-docs/` | 旧版全文归档，不执行 |
| `单据/` | 每次报单的卡片 JSON 与票面原件留档 |

## 变更记录

- **v1.9（2026-12-16 · 老板口径）**：白单前置条件加票面大写 A（缺 A 判黑，B/C 也按黑单）；白单先验 `Total÷SUB-TOTAL≈1+IVA%` 确认净价，售价必须 ×(1+IVA%)；`PRESUPUESTO` 列入黑单抬头；冷藏杯装甜点按 1.40（`refrigerado`）；`reglas.detect_tipo` 与自检同步。
- **v1.8（2026-12-15 · 合并 V3.0 工具线）**：保留 v1.7 业务口径、数据、速查、待办与手机默认路径；并入 `assistant.py`、`rules/pricing.json`、`learning/`、`knowledge/`、`workflows/`、`tests/`；采用 V3.0 的无 IVA 报错、容差 1 ARS 上限、草稿禁入历史、安全安装器与字体环境变量；统一税率顺序与容差文档；旧全文重复文档归档到 `archive/legacy-docs/`。
- **v1.7（2026-12-15）**：新增速查与待办总表、唯一五步流程、倍率顺序对齐、错题本现行状态、`selfcheck.sh`。
- **v1.6（2026-12-14）**：schema v1.6；历史分流；黑白单复核；税费合计倍率；逐行折扣核对。
