# 供应商档案

> 比价与历史去重使用 `data/supplier_ids.csv` 中的 `supplier_id`（如 GRANIX / CARREFOUR / MORELLI），不再用下面的长显示名。

## Tufaro S.A.
- 抬头：Centro de Distribución Hugo R. Tufaro S.A.
- CUIT 30-70863131-3 ｜ IIBB 30708631331 ｜ 起运 01/01/2004
- 地址：José Melián 2869, Parque Industrial Burzaco ｜ WhatsApp 11.5184.1597
- 单据号格式：`0003-XXXXXXXX`（A 类发票）
- 税：IVA 21%；`Percep. IIBB` 栏常为空；无 abasto
- 数量写法：`1 x 12`、`1 x 15` = 1 箱 N 件；`UxB` 列是单件净重（0,22 = 220ml）
- 价格特征：单价 ×1.21 常刚好是整数（1.414,876→1.712,00），说明是含税价倒算净价
- 商品：Hellmann's、Knorr、CIF、Lux、Dove 等

## Borati S.A.
- 抬头：Borati S.A.（Lucena 945, B1869ACK Avellaneda）｜别名 BORATILAPAULINA
- CUIT 30-71192517-8 ｜ I.Brutos CM902-322542-5 ｜ 起运 13/07/2011
- 单据号格式：`0005-XXXXXXXX`（A 类发票 / PRESUPUESTO FCA0302...）
- 税：IVA 21%；**固定 Percep. IIBB 4%**；另有 abasto（Esteban Echeverría，0,18–0,73，凑整用）
- 数量写法：`Cantidad` = 件数；`Kilos` 列 = 总净重，`总重 ÷ 件数 = 单件规格`
- 主要商品：La Paulina 乳制品（queso rallado/crema/manteca/queso crema）、Q. hebras、McCain 冷冻薯条、冰淇淋（150g 小杯）
- 每单底部小字：`00xx-0000xxxx` 条码是**单据码**（含单号），不是商品 EAN

## 待补
- Serenísima 系供应商实际抬头（Mastellone Hnos. / Logística La Serenísima / 某个 Distribuidora）——见到单据后记名字，核价一律 ×1.28。

## 未识别：报价单 00029026（Vendedor GUO）
- 类型：PRESUPUESTO（印 `DOCUMENTO NO VALIDO COMO FACTURA`），单号 `00029026`，日期 10/12/2026
- 抬头、CUIT、CAE 均未打印；Carga 00009671；Transporte FEDERICO；表头 `C1 X22 32 W3 Maxi`
- 商品结构：fiambres/quesos 熟食奶酪（Barraza、Los Calvos、Tarantela、Paladini、Emperador、Cayfar）+ 代号 `42` / `214` 系列
- 计价：**全部按公斤价 × 公斤数**，Bonif. 全 0，无 IVA 分项，总额 1,817,980.00
- 规则：报价单只作**参考成本**，不得直接定死售价；口径未确认前按 ×1.21 试算并在待确认里写明
- 见到正式 Factura/Remito 后：补抬头与 CUIT，并把 42/214 代号对应到具体规格

## Coop. de Trab. Sinergia
- 抬头：Coop. de Trab. Sinergia（C. 1236-629 1888）｜BUENOS AIRES - Florencio Varela｜Responsable Inscripto
- CUIT 30-71774383-7 ｜起运 01/08/2022 ｜CAI 5260-1888（CAF 86507425145379）
- 单据号格式：`0007-XXXXXXXX`（A 类发票，1/1 单页）
- 客户识别：CHULING YAN（cliente 621662）｜Vendedor 074｜Rep 2003 JORGE｜Zona LUIS GUILLON viernes 328
- 税：IVA 21%（表尾统一加，行内不印税率）；**每行固定 DTO 12,00%**，SUBTOTAL 已是折后净额
- 附加：**Percep. IVA RG 5329 3%**（= 净额×3%，落在 PERC.IVA 栏）；IMP. INT. 0；无 IIBB、无 abasto
- 数量写法：`BULT` = 箱数，`UNID` = 件数；箱装行印 `1 / 0` 且 `PRECIO` 是**单件价**（SUBTOTAL = 单价 × 箱内件数 × 0.88）；
  散件行印 `0 / n` 且 `PRECIO` 是**整箱价**（SUBTOTAL = 箱价 × n × 0.88）。算出件数后必须用 SUBTOTAL 反除核对
- 主力商品：Milka、Beldent Confitados、Clight、Bull Dog、Royal / Tang（Mondelez 系）、Paseo、Dos Hermanos、Molinos Ala
- 首单 0007-00082472（11/12/2026）15 行 210 件，净额 156,454.31 / 总额 194,003.35，逐行对账一致

## 饮料批发商（抬头未印，待确认）
- 单据：送货单 `Fac.PRES 0001-XXXXXXXX`（首单 0001-01310802，12/12/2026）
- 特征：无抬头/CUIT/CAE/IVA 分项；客户 YAN CHUNLING（008667, CONSUMIDOR FINAL）；Vendedor ENRIQUE TOMAS；Carga 00036553；Fletero PAEZ LEANDRO；提示「CON MERCADO PAGO HASTA $600.000」
- 表头：`COD BULTO UNID DESCRIPCION PUNITARIO %BONIF SUBTOTAL`；底部 `TOTAL FINAL` + `Total Bultos`
- 税：票面无 IVA 分项 → 按白单 ×1.21 试算；出现过 %BONIF 15 但总额未扣、100% 让利零金额行、95%+ 让利象征行（Schneider 1.30）
- 商品：Colón 葡萄酒（箱规未印）、Warsteiner 1L 回瓶、Villa del Sur / Villavicencio 矿泉水
- 计价：按票面总额入成本；服务费（SERVICIOS ADMINISTRATIVOS）单独列不摊入单价

## CONURBANO (2)（报价单，供应商信息未印）
- 单据：`PRESUPUESTO 0135-XXXXXXXX`（首批 0135-00110839 / 0135-00110841，10/12/2026）
- 表头：抬头只印 `CONURBANO (2)`，**Tel / CUIT / IIBB 三栏全空**，无 CAE/CAI，无 `DOCUMENTO NO VALIDO COMO FACTURA` 小字
- 客户：709090-YAN CHUNLING ｜ CUIT 20-95408452-4 ｜ Gral. Rodríguez 874 E Garzón y Belgrano, MONTE GRANDE (Esteban Echeverría) ｜ Horario 0900 A 1330 ｜ Cond. Vta. CONTADO ｜ Vend. 065 ｜ Rep. PD09 ｜ Tel. 1124854605 ｜ Tipo IVA: Responsable Inscripto
- 印花 `ORIGINAL`，日期栏印 `10/12/2026 00:00:00`（含时间位，是系统打印单）
- 列头：`Codigo | DESCRIPCION | BULT | UxB | UND | PRECIO Un. | DESC | SUBTOTAL`
- 数量写法（实证）：`BULT × UxB + UND = 件数`。箱装行 `BULT=n, UxB=x12, UND=0`；散件行 `BULT=0, UxB=x0, UND=n`
- **DESC 列（43%/52%/53%/10%）不从小计里扣**：SUBTOTAL = 件数 × PRECIO Un.，行合计 = 票面 TOTAL。DESC 只作「已让利」标注 → 按票面金额作到手价，**不要重复打折**
- 判类：无 CUIT/CAE → 黑单 ×1.00（`detect_tipo` 因缺 CUIT、CAE 判 negro，单号虽合 AFIP 格式也不算白单）
- 商品：Poett 地板清洁液 900ml（50085/34324/34320/34336/36001/34338）、Selton 洗衣液、Ayudín 漂白水凝胶、Harpic 洁厕喷枪 —— 清洁用品，利润率 1.50
- 单价 1.343,85 是四舍五入后的印面值（真值 1.343,846），对账时会差几分，属正常
- 折扣处理：**DESC 百分比一律先按「未进金额」处理**，用 `TOTAL ÷ 件数` 反推单件进价核对（见 SKILL.md §3.4），反推不符才按折扣重算

## Carrefour Argentina（零售自采 · 三单实证 2026-12）
- 抬头：INC S.A. / CARREFOUR · CUIT 30-68731043-4 · IBUC(?) 30-68731043-4 · 起运 21/11/2011（Burzaco）/ 28/02/1996（Monte Grande）
- 门店：Burzaco 702（Av. Monte Verde 7008）；Monte Grande 016（Camino de Cintura 2200）
- 单据号：`FACTURA B (Cod.006)`，`P.V. Nro 17847 / 13217` + `Nro T. 00053827`（8 位，非 AFIP 格式）
- 税：**零售票价已含 IVA 21%**（`IVA Contenido` 单列）→ 成本不再乘 1.21
- 折扣：票面 `SUBTOTAL SIN DESCUENTOS` → `PROGRAMA MI COMPRON`（整单减）→ `TOTAL`
  括号里的 `(21.00%)` 是**税率不是折扣**；部分行另印 `-[16.41%]` 等同档优惠，**均未进行金额**
  → 一律用 `TOTAL ÷ SUBTOTAL SIN DESCUENTOS` 求整单折扣率，按行金额比例摊到每件成本
- 行结构：件数 × 单价 = 行金额（含税，无折扣）
- 三单实证：00053827 折 14.75%；00241624 折 26.29%；00053911 折 33.33%

## Cigarrillos Sur（香烟 · 2026-08-14）
- 抬头：CIGARRILLOS SUR, 1852 BUENOS AIRES, Burzaco ｜ CIGARRILLOSSUR@GMAIL.COM ｜ 1127083793
- 单据：`Recibo 26-200-001141`，无 CUIT / 无 CAE → 黑单 ×1.00；现金结算
- 行结构：`N × 单价 = 金额`，票面「Cantidad de artículos」= 行数不是件数
- 品牌：Marlboro（Crafted 蓝/红、Forward、Fusion XL、Red Box/KS、X12）、Philip Morris（Blue Span、Box、Select）、Red Point 促销

## Cunningham（汽水 · NOTA DE PEDIDO 00124916）
- 抬头未印，客户栏 `SUPERMERCADO LUNA Rodríguez 874 Monte Grande`；`Corredor 26`
- 单据：`NOTA DE PEDIDO 00124916`，无 CUIT / 无 CAE → 黑单 ×1.00
- 行结构：`CANTIDAD / ARTICULO / P. UNIT. / BONIF. / IMPORTE`；BONIF 5% **已进金额**（9.900 → 9.405）
- 商品：Cunningham 汽水 2¼L（可乐/青柠/汤力/西柚/橙 + 各 Light 版），票面无箱规 → 按 6 瓶/箱拆算

## Panadería Morelli（面包房 · Javier Morelli）
- 抬头：Javier Morelli ｜ CUIT 20206457466 ｜ 885 1223, Quilmes, 1879, Buenos Aires
- 单据：`Factura A Electrónica`，`A0004-00000925`（PtoVta 0004 → 0004-00000925）｜ CAE 86507524689221
- 税：IVA 21%（表尾统一加，行内不印）；退货行用**负数量**（−5 布丁）
- 位置：CHINO SU VECINO (LIN XUEYUN) RODRIGUEZ 878 MTE GDE, 1842
- 商品：现做面包（pan blanco/chico/integral、Oroweat、hamburguesa、panchos、rapiditas、salmas、pan dulce、budín）
- 单价常四舍五入到 2 位，行金额才是准数 → 用行金额反除得精确单价
