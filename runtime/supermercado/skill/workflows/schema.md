## 10. 数据 schema v1.6（字段口径固定）

### 10.1 记录（`单据/<单号>.json`）必填
| 字段 | 口径 |
|---|---|
| `schema_version` | 固定 `"1.6"` |
| `doc_kind` | `factura` / `remito` / `recibo` / `presupuesto` / `lista_precios` / `pedido` / `nota_pedido` / `factura_presupuesto` / `otro` |
| `purchase_eligible` | 只有 factura / remito / recibo 为 `true`；报价、价目单、订单、factura_presupuesto 为 `false` |
| `supplier_id` | 短 ID，见 `data/supplier_ids.csv`；不再用长显示名做比价键 |
| `supplier` | 中文档案显示名；用于卡片和档案 |
| `numero` / `fecha` | 单号 / 日期 |
| `tipo_doc` | `blanco` / `negro`，由原件证据判定；黑/白不是备注 |
| `ya_con_iva` | 票面价已含税时为 `true`，`factor_coste` 必须 1.00 |
| `factor_coste` | 显式成本倍率：1.00 / 1.21 / 1.105 / 1.28 / 指定值 |
| `iva_legal_pct` | 法定 IVA：按票面（常见 21 / 10.5；27、0/免征照票面）；黑单 0；含税零售票可记 21 |
| `iva_pct` | 显示用成本税率，固定为 `(factor_coste−1)×100`（旧字段，保留兼容） |
| `neto` | 票面商品行小计合计（整单折扣前） |
| `descuento_total` | 整单折扣额（已按比例摊入 items 成本）；无则 0 |
| `taxes[]` | 票面附加税费分项，每项 `{name, monto, tasa?}`；兼容旧 `impuestos[]` |
| `taxes_total` | `taxes[]` 金额合计；卡片“税费 · IMP.”用 |
| `total` | 票面总额 |
| `costo` | 含成本倍率的采购总成本（items 净成本×factor 合计） |
| `items[]` | 每项必填 `code, cn, es, qty, unit, cost, iva, margen, price`；`cost` 是折后、乘 `factor_coste` 前的单件净成本 |
| `neto_productos` | `items` 的净成本合计（非商品行不摊入），供内部校验 |
| `factor_override` | 仅老板指定/历史定版例外时写，附原因 |
| `items_cost_normalized` | 旧记录成本口径已归一化时写 true |

### 10.2 原件（`单据/<单号>_factura.json`）必填
`schema_version`、`doc_kind`、`purchase_eligible`、`supplier_id`、`tipo_doc`、`neto`、`descuento_total`、`taxes`、`total`、`lineas`。
Carrefour 行：`pu`/`subtotal` 是票面原价，`pu_neto`/`subtotal_neto` 是整单折扣后的值；`neto` 是折扣前小计合计，`total` 是折后实付。

### 10.3 采购历史 / 参考价
- `data/historico.csv`：字段 `fecha,numero,proveedor,supplier_id,doc_kind,code,cn,es,qty,costo,price,cat,purchase_eligible,record`；只收可核验采购。
- `data/reference_prices.csv`：同字段；收报价/价目单/订单/混合单据，永不混进采购趋势。
- 供应商 ID 表：`data/supplier_ids.csv`；迁移记录见 `data/migration_v1.6_report.md`。

