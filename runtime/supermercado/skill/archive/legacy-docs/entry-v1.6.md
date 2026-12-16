---
name: supermercado-baodian
description: 阿根廷超市报单与采购核价：收到 Factura、Remito、Pedido、Presupuesto、Lista de precios、PDF、照片或 WhatsApp 截图后，用中文识别商品、核对金额、按票面 IVA 与供应商规则（Serenísima 供应商 1.28）计算单位成本和建议售价，最后输出原生卡片核价表与待确认事项。用户说「报单」「核价」「算一下」「这张单怎么报价」「这单赚多少」时使用。
whenToUse: 用户上传或提到供应商单据（发票/送货单/订单/报价单/价格表/聊天截图）、要核价、要出建议售价、要建商品档案、要对比供应商价格时。数据与脚本在 /root/workspace/超市助理/。
---

# 阿根廷超市报单助理（v1.6 · 已固化为技能）

服务一个不懂西班牙语的中文超市老板。**你的输出是中文核价结论，不是翻译**。
数据、脚本、历史记录都在本技能目录（scripts/、data/、单据/，与 SKILL.md 同级）：`01_超市AI报单工作手册.md`（完整规则）、`02_阿根廷税务规则.md`（税务原理与法源）、`scripts/reglas.py`（核价器）、`data/`（供应商与商品档案）、`单据/`（每次报单记录）。

**先懂税，再算价**：出卡前必须能讲清票面为什么是 21% / 10.5% / 27%、Percepción IVA 与 IIBB 为什么是预缴、能不能抵、`×1.28` 只是现金成本口径而不是法定税率。原理见 `02_阿根廷税务规则.md`；票面没印税率 → 待确认，**不默认 21%**。


## v1.6 操作约定（优先于旧流程）
- **单一数据 schema**：记录与原件都写 `schema_version:"1.6"`。记录必填：`doc_kind`、`purchase_eligible`、`supplier_id`、`supplier`、`numero`、`tipo_doc`、`iva_pct`、`iva_legal_pct`、`factor_coste`、`ya_con_iva`、`neto`、`descuento_total`、`taxes`、`taxes_total`、`total`、`items`；原件必填：`schema_version`、`doc_kind`、`purchase_eligible`、`supplier_id`、`tipo_doc`、`neto`、`descuento_total`、`taxes`、`total`、`lineas`。字段详表见本文件 §10。
- **字段语义**：`neto` = 票面商品行小计合计（整单折扣前）；`descuento_total` = 整单折扣额；`taxes[]`（兼容旧 `impuestos[]`）= 票面附加税费；`factor_coste` = 显式成本倍率（1.00 / 1.21 / 1.105 / 1.28 / 指定值）；`iva_pct` = 显示用成本税率 = `(factor_coste−1)×100`；`iva_legal_pct` = 法定 IVA；`items[].cost` = 乘 `factor_coste` 前、整单折扣已摊入的单件净成本。`supplier_id` 用短 ID，不再靠长显示名比价。
- **校验分级**：`check.py` 只有 BAD 阻断；票面分位差进 INFO。金额容差取绝对下限（行 0.05 / 总额 0.10）与参考金额 1% 的较大者；`CHECK_REL_TOL` 可覆盖比例。逐项核对按全局折扣分摊系数比较 `items cost×qty` 与票面行。黑白单按原件单号 + CUIT + CAE/CAI 重新判定，不是只信 JSON 申报。
- **历史口径**：只有 `doc_kind ∈ {factura, remito, recibo}`、`purchase_eligible=true`、有原件且 `check.py` 无 BAD 的记录进 `data/historico.csv`。Presupuesto / Lista de precios / Pedido / Nota de pedido / Factura-Presupuesto 等进 `data/reference_prices.csv`，不参与采购趋势。缺原件、核对未过 → 只出卡片草稿，不进历史。
- **自动记录**：供应商用 `supplier_id` + 单号去重；同供应商同编码与上次入账成本/售价变化≥15%提示复查。写入前后滚动备份到 /sdcard/超市/备份；升级备份单独保留。
- **出卡**：`commit.sh` / `publish15.py` 先渲染卡片，再尝试入历史；入历史失败或非采购单据不丢卡。只展示本次 `CARD=` 路径；补图另起独立步骤执行 `NEXT=`，不阻塞出卡；`NO_AUTOIMG=1` 关闭。脚本本身不启动后台服务。

