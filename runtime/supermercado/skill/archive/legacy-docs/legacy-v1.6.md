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

## 0. 触发与一键执行
**触发**：单据附件（Factura/Remito/Pedido/Presupuesto/Lista de precios/PDF/照片/WhatsApp 截图），或「报单」「核价」「算一下」「这张单怎么报价」「这单赚多少」「建档」「比价」。
**快通道（默认走这条，上班用）**
1. `bash scripts/fast.sh 单据图.jpg` —— 0.1 秒：自动判方向摆正 + 切出〔表头 / 明细 / 合计〕三张放大图，**只读这三张**，不读全图缩略图。
2. 抄行写 `单据/<单>_factura.json`（票面原文）+ `单据/<单>.json`（卡片数据）。
3. `bash scripts/commit.sh 单据/<单>.json` —— 离线预渲染、校验、仅把可核验采购记入历史、发布卡片。
   （补图独立：`python3 scripts/autoimg.py 单据/<单>.json`；旧命令 `pics.sh` 只是同一入口的别名，不再单独实现一套）
4. 回复：一行结论 + 卡片 + ≤3 行说明 + 明细表 + 待确认。
**禁令**：不许 `pip install`、不许投影/切行/逐块 OCR 试探、不许临场写图像处理代码——预处理只用 `fast.sh`。上班节奏目标：**单 20–30 秒**。

**固定动作**（顺序不要乱）：
1. 读单 → 抄头/抄行/对账三次（§1–§2）
2. 算成本与售价（§3），数量口径按 §4
3. 写 `单据/<单号>.json`（卡片数据）+ `单据/<单号>_factura.json`（票面原件留档：逐行原文金额，不许改）
4. `bash scripts/run.sh 单据/<单号>.json` — 一条命令完成出卡 + 核对 + 采购单入历史；忽略旧图片配置，不联网
5. 回复：顶部一行 + 贴卡片图 + ≤3 行说明 + 明细表 + 待确认
**自检**：`python3 scripts/reglas.py` 打印「自检通过」= 核价器可用；`python3 scripts/check.py --factura 单据/<单号>_factura.json --record 单据/<单号>.json` 无 BAD = 票面三次对账 + 卡片一致性 + 证据判定 + 逐项核对通过（容差内分位差显示为 INFO）；`run.sh` 结尾返回 `CARD=` 路径 = 卡片可用。
**配图独立（老板定版 2026-12-12）**：出单时不抓图，缺图一律走「无图」占位，**先出卡**；图放在出单之后单独补。
- 出单环节：`commit.sh` / `run.sh` 不抓图、不等图，缺图直接占位。
- 补图环节（事后，我自己跑，不用问老板）：`python3 scripts/autoimg.py 单据/<单>.json` —— 只补 img 为空或缺文件的行，已有图不动；品牌、容量/重量、口味/规格三项校验不过就保持无图。
- 生效方式：补完只回填记录 `img` 字段，不重出卡；**下次再查这张单时图自动带上**。
- `NO_AUTOIMG=1` 可整体关闭；旧的 `pics.sh` 已改为 `autoimg.py` 的薄别名，旧 `pics.py` 只保留校验库。
**改规则**：只改本目录文件（SKILL.md / 01_手册 / scripts / data），`~/.dsh/skills/supermercado-baodian` 是软链接，改完即生效，不用重装。

## 1. 拿到单据先做这四件事
1. 判断单据类型：Factura A（老板叫“白单”）/ B / C、Remito（送货单，核对实到）、Pedido（订单，数量≠到货）、Presupuesto（**报价，不是发票，不能当成本定死**）、Lista de precios、WhatsApp 文字。
2. 抄下单据头：供应商、CUIT、单据号、日期、CAE、客户号、净额、IVA、percepción IIBB、abasto、总额。
3. 逐行抄商品：编码、西语原文、数量、每箱/每件、重量列、单价、折扣、行金额、IVA%。
4. **对账三次**：`数量×单价=行金额`；`行小计之和=neto（整单折扣前）`；`neto−descuento_total+taxes=总额`。票面分位差如实写出，不改原始数字；`check.py` 取绝对下限（行 0.05 / 总额 0.10）与参考金额 1% 的较大者：容差内只作 INFO，超出为 BAD。

## 2. 数字读法（每次都容易错）
阿根廷写法：**点号=千分位，逗号=小数点**。`21.504,45` = 21504.45。
回复里一律改成中文习惯：**千分位逗号、小数点句点**，即 `21,504.45`。货币写 ARS。

## 2.1 票面缩写必须展开（名字错一次，价格就会错一次）

报单里的西语缩写要按行业原义展开，写进中文名时不许猜、不许省：

| 票面缩写 | 原义 | 中文写法 |
|---|---|---|
| `D/P`、`DP` | Doypack（袋装自立袋） | 袋装 / 补充装 |
| `B.C.P` | Bajo Contenido de Polvo（低粉末） | 低粉末（**不是** con palo 带杆） |
| `INC`、`INC.` | Incoloro（无色） | 无色 |
| `ROJO` | 红色 | 红色 |
| `T.FEMENINA` | Toallita Femenina | 卫生巾 |
| `NOCTURNA` / `NORMAL` / `SECA` / `PROTECT` | 夜用 / 日用 / 干爽直条 / 护翼 | 夜用 / 日用 / Tela Seca / 护翼 |
| `GALLETITA` | 饼干（单数票面写法） | 饼干 |
| `UxB` | Unidades por Bulto | 每箱件数 |
| `P.Unit.c/IVA` | 含 IVA 单件价 | 含税单件价 |

品牌正确拼写（不许自造大小写）：**Ladysoft**、**Unión**、**Natura**、**CosmiCo**、**Ceramicol**、**Bonafide**、**La Serenísima**。
同一品牌多包装（Ladysoft 有 Nocturna Soft / Nocturna Normal / Normal Protect / Normal Tela Seca；Unión 有经典绿、蓝黄 liviana、4flex）时，**以票面完整描述为准**，描述不足以区分就列待确认，不拿相似包装顶替。

## 2.2 识图通道（图片 / PDF 怎么读）

模型声明不支持 image 时（常见提示「未声明识图」），图仍按**文件**走：本地工具当眼睛，模型只做判读和算术。三条硬规则：

1. **先旋转到文字水平再读**，别读歪图；
2. **分区裁剪放大**（表头 / 明细表 / 合计区分别读），全图缩略图只用来定位；
3. **同一编码多行必须逐行保留**——赠品、让利 100%、押金行最容易被合并或删掉（例：Warsteiner 1 箱收钱 + 1 箱让利 + 11 瓶让利，合并后单瓶成本从 4,552 掉到 1,560）。

做法：每行原文抄进 `单据/<单号>_factura.json`（`qty/pu/bonif/subtotal`，金额可写 `36.918,42`），再跑 `scripts/check.py` 对账；公式不适用的行（押金、零金额赠品）加 `exempt` 并写理由，非商品行写进 `excluir_de_productos`。
提示词模板：`prompts/识单提示词.md`。验收只问一句：**每个数字取自哪块裁剪图**——答不出来就是在猜。

## 3. 核价规则（v1.6）

### 3.0 先判黑白单，再套税率（硬步骤，不许跳过）
**顺序不能反**：拿到单先判黑/白，判不出来就是没读完单。

判**白单**需要三项齐全（缺一条即黑单）：
1. 单号是 AFIP 格式 `0000-00000000`（如 `0007-00082472`）；
2. 印 **CUIT**；
3. 印 **CAE / CAI**（含 CAF/vencimiento）。

任何一条命中即判**黑单**：
- 抬头写 **REMITO / REMITO INTERNO / PEDIDO**，或印 **「Documento no válido como factura」**；
- 单号是 `INV-XXXX`、`PRES-XXX` 这类自家编号；
- 无 CUIT、无 CAE/CAI；
- 供应商只留手机号/私人邮箱，无税务主体信息。

口径：白单按票面税费合计取成本倍率；黑单 / 已含税 / Serenísima 按下方优先级。法定 IVA 与经营倍率分开记录，不靠改 `iva_pct` 表示经营倍率。
代码：`reglas.detect_tipo(doc)` 判类型、`reglas.factor_por_tipo(doc)` 可直接拿倍率；记录必写 `tipo_doc`、`factor_coste`、`iva_legal_pct`、`taxes`；`check.py` 会用原件证据重算黑白单，并核对 `factor_coste` 与 `taxes/neto`。`iva_pct` 是显示用成本税率（派生 `(factor_coste−1)×100`），不是法定 IVA。

税/成本倍率（判完类型后）：
- **Serenísima 系供应商（La Serenísima / Mastellone / Logística La Serenísima）→ 未含税时优先 ×1.28（含黑单）**
- 白单看票面：每行 `IVA %` 印 21,00 → ×1.21；印 10,50 → ×1.105
- **票面税费合计（2026-12-14 老板定，GRANIX 0652-00139036 定版）**：票面同时有 IVA 和附加税/预扣（Percepción IIBB、Percepción IVA、RG 2408 等）时，税/成本倍率 = **1 + 票面全部税费税率之和**。例：IVA 21% + IIBB 4% + Percep. IVA 3% = **28% → 净成本 ×1.28**。核验：各税费金额合计 ÷ 净额 = 合计%（309,110.43 ÷ 1,103,965.91 = 28.00%），净额×(1+合计%) 与票面总额只差分位（1,413,076.36 vs 1,413,076.34）。用这条时附加税/预扣**已进成本**，记录 `factor_coste:1.28`、`iva_pct:28`、`iva_legal_pct:21`、`taxes[]` 全量税费、`taxes_total:309110.43`；禁止再写「IIBB/Percep 未进成本」待确认。票面 IVA 金额/总额保留原值，卡片「税费 · IMP.」显示合计、footer 注明「票面 IVA 21% + IIBB 4% + Percep. IVA 3% = 28%」。代码：`reglas.tasa_efectiva(neto, impuestos)`。
- **口径说明（2026-12-15 学税务后加）**：以上 `×1.21 / ×1.105 / ×(1+税费合计)` 是老板的**现金成本倍率**（付出去的钱全算成本）。税法上 Responsable Inscripto 的 IVA 进项（crédito fiscal）和 IVA/IIBB 预缴都可以抵，经济成本接近净价；Monotributo / 黑单 / 已含税才真是付多少算多少。出卡按老板口径算，但不要把成本倍率叫“法定税率”；若老板问“为什么 ×1.28”，就按这个区别解释。
- 票面**无 IVA 分项且无 taxes** → 标待确认，不再默认 ×1.21（旧默认已废）。票面出现 27% / 0% / 免征 → 按票面记 `iva_legal_pct`，算价前确认。
- 老板另行指定核算倍率时按指定执行：`factor_coste` 写指定值并加 `factor_override`（写明原因），`check.py` 只提示不擅自改。
- 黑单 → ×1.00（票面价就是到手成本，无进项可抵）；但 Serenísima 系按上一条优先 ×1.28，`factor_coste` 显式写 1.28。
- 票面金额已含税（印 `P.Unit.c/IVA` 或明确 iba incluido）→ `ya_con_iva:true`、`factor_coste:1.00`；Carrefour 零售小票 `iva_legal_pct:21`、`iva_pct:0`。

利润倍率（只看商品类别）：
普通 1.50 ｜ 卫生巾 1.60 ｜ 香烟 1.28 ｜ 乳制品 1.40 ｜ 冰淇淋（helado）1.50 ｜ 冷冻薯条等冷冻品 1.50

乳制品：牛奶、奶酪、芝士碎（Queso rallado）、拉丝芝士（Q. hebras）、奶油（crema）、奶油奶酪（queso crema）、酸奶、黄油（manteca）。
不算乳制品：Gatorade（运动饮料）、Levadura（酵母）、含芝士粉的速食面/预拌粉（普通商品）、冰淇淋。
拿不准就写判断依据并问，不要乱套倍率。

流程：**先扣折扣 → 再乘税/成本倍率 → 最后乘利润 → 百位三舍四入**。
- 行已折后：直接用折后金额，不重复扣。
- 整单折扣：按商品金额比例分摊，写出方法。
- 一切中间步骤不取整，只有最终售价取整。

### 3.4 折扣不明 → 先按实付反推（老板定，2026-12-12）
票面印了 `DESC` / `%BONIF` / `Dto` 百分比，但分不清是「已折后价」还是「折前价打了几折」时，**不许猜、不许二选一**，先做这一步：
1. `实付总额 ÷ 总件数`（单商品单）或 `行小计 ÷ 行件数`（多商品单）→ 得到实付单件进价；
2. 与印面单价比对：吻合 → 折扣未进金额，**票面价就是进价**；不吻合 → 才按折扣重算；
3. 两种口径的差额写进待确认，让老板一眼看到「若真扣会是多少」；
4. 报价单的 `DESC` 一律先当装饰性标注，**以金额为准，不以百分比为准**。
反推优先于任何折扣解读；金额没动过，成本就没变过。

百位三舍四入：余数 <40 向下，≥40 向上。3639→3600，3640→3700，4140→4200。

## 4. 数量口径（最容易错）
必须分清：箱数 / 每箱包装数 / 每包装件数 / 零售件总数 / 箱价 / 单件价。
- `1 x 12`、`1 x 15` = 1 箱 12/15 件，件数是 12/15，不是 1 箱也不是 12 箱。
- 重量列（Tufaro 的 `UxB`/`KGS`、Borati 的 `Kilos`）是**单件净重或总净重**，可反推规格：总重 ÷ 件数 = 单件重量。
- 实际成本 = 分摊到该商品的实际采购成本 ÷ 该商品**实际可销售数量**；多商品单禁止总额÷总件数。
- 赠品、隐藏商品、缺货单独列，同品赠品可摊薄，异品赠品不摊。

### 4.1 箱规：逐行看票面（老板 2026-12-15 定）；下表只是核对提示，**不自动套**
**每箱件数逐行读票面**：`xN`、`UxB`、`Caja`、包装说明写多少就是多少——有的一箱 20 个、有的一箱 10 个、有的一箱 24 个，**同一张单不同行都可能不同**。每行都要单独确认，`箱数 × 每箱件数 = 零售件数`，成本按零售件数除。

| 品类（仅作合理性核对，不是默认值） | 常见箱规 |
|---|---|
| 葡萄酒 / 香槟 750ml（含 Colón、Uvita、López、Trumpeter、Viñas de Balbo） | 6 瓶/箱 |
| 葡萄酒 1L | 12 瓶/箱（票面实证：Uvita 1L x 12） |
| 啤酒 1L 回瓶 | 12 瓶/箱（Warsteiner RET 1000 x 12） |
| 啤酒罐 473/710ml | 24 罐/箱（Schneider 473 x 24） |
| 矿泉水 500ml | 12 瓶/箱（Villavicencio CG 500 x 12） |
| 矿泉水 1.5–1.65L | 6 瓶/箱（Villa del Sur 1650 x 6） |

票面只写整箱价、没写每箱件数时 → **标待确认/问老板，不许按本表自动拆**；本表只在拿到票面数字后用来核对是否合理。票面印了 UxB/xN 的，以票面为准，不许拿“常见箱规”覆盖票面。拆算依据写进卡片 spec。

## 5. 输出格式（老板只看卡，其余越小越好）

**默认产出：一张核价卡片图 + 三行以内的说明 + 可折叠明细表。老板已确认以此为准。**

1. **顶部一行**：单号 · 单据类型 · 行数/件数 · 票面总额 · 核对状态。
2. **卡片图（必出，v2 三段式后台风）**：`python3 scripts/card2.py 单据/<单号>.json -o /sdcard/超市/卡片_<单号>.jpg`，正文用 `![](绝对路径)` 贴出。`scripts/run.sh` 已默认走 v2。
   - **默认分页**：每页高度 ≤ 2400px（1080×2.2，≈ 手机竖屏 1:2.17），老板打开即左右拉满、只需少量上下滑动；行数少自动单页。要整张长图加 `--single`，要更长/更短改 `--maxh`。
   - 分页文件 `卡片_<单号>_p1.jpg`、`_p2.jpg`…，页眉重复、汇总只在首页，明细角标 `共 N 项 · 1/2`，末页带备注。
   - 结构固定三块：**① 信息栏**（供应商 / 时间 / 单据号 / 发票类型徽标 / 对账状态）→ **② 财务汇总**（折后 NETO · 税费 IMP. · 成本税率 TASA · 总额 TOTAL 四栏；`neto` 先减 `descuento_total`）→ **③ 商品明细**（缩略图、西语原名、中文译名、单件规格、进货数量、成本、成本税率%、利润%、建议售价）
   - 明细每行字段：`img` `es` `cn` `spec` `qty` `unit` `cost` `iva` `margen` `price`；`margen` 写利润百分比（50 = ×1.50），缺省按 `factor_coste` 或 `price/cost/iva` 反推
   - 顶部字段：`supplier` `supplier_id` `tipo` `numero` `fecha` `status` `neto` `descuento_total` `iva_pct` `iva_legal_pct` `factor_coste` `taxes_total` `iva_monto` `total`；`neto/total` 缺省时回落 `costo/total_factura`；旧 `iva_monto` 在 `taxes_total` 缺失时兜底
   - 视觉规范：白卡 + 1px 描边 #E6EAF0、圆角 20、页间距 16、内边距 28；正文层级 15/16/22–24/30；唯一强调色 = 售价橙 #E4572E，总额同色，税率蓝 #1F4F7A；无阴影装饰、无水印
   - 列顺序（老板 2026-12-14 定）：**红色建议售价最左 → 图片 → 品名/规格 → 数量、成本、税率、利润（最右）**，手机一屏先看到价与图，不用右滑
   - 取图：唯一入口 `python3 scripts/autoimg.py 单据/<单号>.json`；先校验品牌、容量/重量、口味/规格三项，**任一不符就保持「无图」占位**
   - 旧版卡片 `scripts/card.py` 保留为双列网格备份，仅在老板明确要旧版时使用
3. 说明压成 3 行以内短句：成本口径、差额、待确认的最关键一条。
4. **明细表放最后**，普通 Markdown 表格（图 | 编码 | 品名 | 件数 | 成本 | 建议售价），供逐行核对。
5. 金额写 `2,600`，不要写 `2.600`。
6. 服务商未在档案里（如 LUVIK S.A.）照常出卡，只在待确认里提一句建档。

## 6. 待确认事项（宁问不猜）
图片看不清、规格口味不定、条码未验证、含税/未税不明、数量单位不明、折扣依据不足、实到≠单据数量、IIBB 要不要进成本——逐条写「读到什么 / 为什么不确定 / 需要确认什么」。
禁止：编条码、编规格、把相似包装当同品、把 Factura 当 Remito、重复打折、重复加税、把经营倍率说成法定 IVA、把估算说成精确值。

## 7. 权限边界
识别、翻译、计算、分类、建议售价 → 直接做。
新建/修改商品档案、改售价、正式库存入库 → 先给草稿让老板确认。
删除、付款、财务调整 → 明确授权才动。每次报单在 `单据/` 落一份 md 记录（单号、时间、结论），原件金额不得改动。

## 8. 已知供应商
- **Tufaro S.A.**（Centro de Distribución Hugo R. Tufaro，CUIT 30-70863131-3）：单号 0003-XXXXXXXX，IVA 21%，常见 `1 x N` 箱装格式，偶有 `Percep. IIBB` 空栏。
- **Borati S.A.**（CUIT 30-71192517-8，别名 BORATILAPAULINA）：单号 0005-XXXXXXXX，IVA 21%，固定加 **Percep. IIBB 4%** + abasto（几毛钱）。
详见 `data/suppliers.md`。

## 9. 越用越熟练：三层记忆（每次报单都要维护）

模型本身不会记住上一单，**记忆存在文件里**，所以每次都必须读写这三层：

| 层 | 文件 | 何时写 | 何时读 |
|---|---|---|---|
| 规则层 | SKILL.md、01_手册、scripts/ | 老板纠正规则、出现新票面写法/新倍率 | 每次开会话先加载 |
| 档案层 | data/suppliers.md、data/supplier_ids.csv、data/products.csv、data/historico.csv、data/reference_prices.csv | 见到新供应商/新商品、每次出卡后 | 读单前查供应商规则；核价后查采购历史；比价查参考价 |
| 错题层 | data/lecciones.md | **每次被纠正**（一错一条） | 报单前扫一遍，同类错第二次即失误 |

固定动作（接 §0 第 5 步之后）：
- 只用 `commit.sh`，勿重复调用 `hist.py add`；历史不等于正式库存。只有可核验采购自动入历史；报价/价目单/订单入 `reference_prices.csv`。
- 查采购历史价：`python3 scripts/hist.py price <编码> [SUPPLIER_ID]`；查参考价：`python3 scripts/hist.py ref <编码或文本>`；跨单涨价/降价：`python3 scripts/hist.py changed`；历史/参考价重算：`python3 scripts/hist.py rebuild`
- 老板纠正任何一处（名称、倍率、含税口径、图、数量单位）→ 当场写进 `data/lecciones.md`，并改对应的 SKILL.md / 手册 / 脚本，**只写错题本不改规则等于没学**
- 新供应商首次出单经确认 → 在 `data/suppliers.md` 补一段（抬头、CUIT、单号格式、税与附加费、数量写法）
- 新商品经确认 → 进 `data/products.csv`，条码未核实就写 `UNCONFIRMED`

判断"有没有变熟练"的三个指标：`lecciones.md` 条数在涨但同类不重复；`historico.csv` 里同一编码能查到跨单价格趋势；`suppliers.md` 覆盖的单据不再靠猜。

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

