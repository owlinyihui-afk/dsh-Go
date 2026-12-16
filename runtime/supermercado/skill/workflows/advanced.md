# V3.0 本地工具与经营任务
所有命令从技能根目录运行。先区分咨询与授权。不得把建议当作真实执行。
- `python3 scripts/assistant.py search 关键词`：旧采购历史；reference 查报价；products 查商品。仅 default 店可读旧 CSV。其他店尚未接入采购历史。
- `calculate 输入.json`：生成核价草稿。输入 lines，每行 net（行折后、整单折扣前金额）、qty（零售件数）、category（原利润分类）、cash_factor 或 cash_tax（二选一）、tax_included 可选；整单 discount 可选。按分位最大余数分摊整单折扣；混合税率逐行显式给定，不猜税率。退货走独立人工核对。结果不是旧卡片 schema，不直接入账。
- `duplicates 记录.json`：查同供应商同单号、关联单号、同日近似金额；命中需人工核实，不自动合并。
- `--store 店ID learn 输入.json`：scope、supplier、code、field、value、evidence，写候选。`learning-review 输入.json --confirm` 输入 id/status/evidence，确认、拒绝或撤销。rules 列已确认经验；AI按范围与最新票面核对，不能自动覆盖全局配置。
- `map 输入.json --confirm`：supplier/code/product/evidence，保存人工确认的商品映射。product 为稳定的自定义商品ID，不能凭相似名称合并。
- `actual 输入.json --confirm`：product/price/evidence，记录已核实实际售价，不调用收银系统。
- `reprice 输入.json`：product/suggested/cost/source，输出实际售价与建议优先级；实际售价未知不宣称亏损。
- `task 输入.json --confirm`：id/product/old/new/source/status；pending、pos_done、label_done、completed、deferred。只记录人工确认的状态；tasks 查询。
- SQLite 独立店目录 runtime/<店ID>，变更写 audit。备份时关闭写入或使用 SQLite backup API。旧 CSV 不自动迁移或改写。
## 经营咨询
收货：按订单、送货单、实收三列对照；记录缺货、破损、批次、重量，不能把发票当实收。退货：核对原采购、数量、Nota de Crédito、押金及退款，不自行抵账。欠款：按供应商、到期日、已付凭证核对，缺凭证标未知。库存：仅凭实盘和销售数据计算，采购累计不等于库存。临期：使用实际 vencimiento、批次和冷链情况，按先到期先出。采购：统一规格、可售单位、实付成本、账期、运费及赠品；不混报价与实购。支付：区分手续费、IVA、预扣、到账时间与退款；以结算明细为准。促销：计算组合实际收入、单位成本和价差，不把加价率当毛利率。西语：保留原词，给阿根廷常用表达与中文解释。税务：ARCA/ARBA/当地市政官方资料优先，注明查询日期及适用身份；未核实不声称合规。
