# schema v1.6 迁移报告（2026-12-14）

## 已执行
- 备份：`/sdcard/超市/备份/升级前_v1.6_20261214_200653.tar.gz`（真实技能目录 133 KB）。
- 20 份卡片记录、23 份原件 JSON 统一到 `schema_version: "1.6"`。
- 新增字段：`doc_kind`、`purchase_eligible`、`supplier_id`、`factor_coste`、`iva_legal_pct`、`neto`、`descuento_total`、`taxes`、`taxes_total`、`neto_productos`；`iva_pct` 改为派生显示值。
- Carrefour 三张零售小票：票面原价 -> `subtotal/pu`，折后值 -> `subtotal_neto/pu_neto`；`neto` 保留整单折扣前口径。
- GRANIX `BONIF_NO_ROTURAS` 标为 `excluir_de_productos`，逐项核对只匹配 24 个商品项。
- Morelli 0004 原件补记已有档案中的 CUIT/CAE（`20-20645746-6` / `86507524689221`）。
- `scripts/hist.py rebuild` 重算：采购历史 **93 行 / 7 单**；参考价 **143 行 / 10 单**；未入历史 3 份（缺原件）。

## 采购历史（7 单）
- 0004-00000925 Morelli：12 行
- 00053827 / 00053911 / 00241624 Carrefour：10 / 6 / 5 行
- 0652-00139036 GRANIX：24 行
- 26-200-001141 Cigarrillos Sur：14 行
- INV-4361 Mayorista Lin：22 行

## 参考价（10 单，不参与采购趋势）
- 00029026 GUO、0001-02998122、0135-00110839/41、LISTA-FARGO-1212、00124916、MG-0001-00017551、0001-01310802、P0003-01374348、PEX1212-6单。

## 未入历史（缺原件）
- 0003-00205880 PEHUENIA
- 0005-00018804 LUVIK
- 0007-00082472 Sinergia
  -> 三张卡片记录仍保留，内部校验通过；补齐原件后再跑 `hist.py rebuild` 即可进入历史。

## 保留的历史口径例外
- 0005-00018804：票面税费合计为 28%，但旧记录成本按净额×1.21；保留 `factor_coste:1.21` + `factor_override`，理由写入字段。旧 `items[].cost` 已由含税值还原为乘倍率前净成本。
- 0007-00082472：票面税费合计为 24%，旧成本按×1.21；保留 `factor_coste:1.21` + `factor_override`。它缺原件，不入历史。
- 两张均可在补齐原件后由老板决定是否按票面合计重算。

## 校验结果
- 17 份有原件的记录配对：`check.py` 全部 0 BAD（票面分位差进 INFO）。
- 3 份缺原件记录：记录内部 `check.py` 通过，但不入历史。
- 待补图：192 行 / 18 单；`data/pending_imgs.json` 已刷新。
- 0003 商品项补齐 `unit/iva/margen/cat`；MG-0001 的零价换货行补 `margen:0`。
