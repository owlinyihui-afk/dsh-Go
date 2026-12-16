## 9. 越用越熟练：三层记忆（每次报单都要维护）

模型本身不会记住上一单，**记忆存在文件里**，所以每次都必须读写这三层：

| 层 | 文件 | 何时写 | 何时读 |
|---|---|---|---|
| 规则层 | SKILL.md、workflows/、rules/pricing.json、scripts/ | 老板纠正规则、出现新票面写法/新倍率（先记候选，确认后改唯一来源） | 先读 SKILL 索引，按任务读模块 |
| 档案层 | data/suppliers.md、data/supplier_ids.csv、data/products.csv、data/historico.csv、data/reference_prices.csv | 见到新供应商/新商品、每次出卡后 | 读单前查供应商规则；核价后查采购历史；比价查参考价 |
| 错题层 | data/lecciones.md；候选在 runtime/<店>/assistant.sqlite 的 learning 表（早期手工日志 learning/candidates.jsonl 只查阅） | **每次被纠正**（一错一条） | 报单前扫一遍，同类错第二次即失误 |

固定动作（接 §0 第 5 步之后）：
- 只用 `commit.sh`，勿重复调用 `hist.py add`；历史不等于正式库存。只有可核验采购自动入历史；报价/价目单/订单入 `reference_prices.csv`。
- 查采购历史价：`python3 scripts/hist.py price <编码> [SUPPLIER_ID]`；查参考价：`python3 scripts/hist.py ref <编码或文本>`；跨单涨价/降价：`python3 scripts/hist.py changed`；历史/参考价重算：`python3 scripts/hist.py rebuild`
- 老板纠正任何一处（名称、倍率、含税口径、图、数量单位）→ 先写进 `data/lecciones.md`，并用 `scripts/assistant.py --store default learn <json>` 记候选（带证据、范围）；经老板确认且回归通过后，才更新唯一执行来源（`rules/pricing.json`、SKILL/模块或脚本）。同一事项只改一个执行来源，不同步改多处重复规则；旧错题本保留作历史。
- 候选审核：`python3 scripts/assistant.py --store default learning-review <json> --confirm`（status=confirmed/rejected/revoked，必须带 evidence）；`rules` 只列已确认规则，候选不自动生效。
- 新供应商首次出单经确认 → 在 `data/suppliers.md` 补一段（抬头、CUIT、单号格式、税与附加费、数量写法）
- 新商品经确认 → 进 `data/products.csv`，条码未核实就写 `UNCONFIRMED`

判断"有没有变熟练"的三个指标：`lecciones.md` 条数在涨但同类不重复；`historico.csv` 里同一编码能查到跨单价格趋势；`suppliers.md` 覆盖的单据不再靠猜。
