## 1. 拿到单据先做这四件事
1. 判断单据类型：Factura A（老板叫“白单”）/ B / C、Remito（送货单，核对实到）、Pedido（订单，数量≠到货）、Presupuesto（**报价，不是发票，不能当成本定死**）、Lista de precios、WhatsApp 文字。
2. 抄下单据头：供应商、CUIT、单据号、日期、CAE、客户号、净额、IVA、percepción IIBB、abasto、总额。
3. 逐行抄商品：编码、西语原文、数量、每箱/每件、重量列、单价、折扣、行金额、IVA%。
4. **对账三次**：`数量×单价=行金额`；`行小计之和=neto（整单折扣前）`；`neto−descuento_total+taxes=总额`。票面分位差如实写出，不改原始数字；`check.py` 取绝对下限（行 0.05 / 总额 0.10）与 `min(1 ARS, 参考金额×1%)` 的较大者：容差内只作 INFO，超出为 BAD。相对容差上限 1 ARS，旧文档的无上限 1% 已废止。
