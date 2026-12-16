# 合并更新记录

## v1.8（2026-12-15）

以 v1.7 业务口径和真实数据为主干，并入 V3.0 包的工具线与防错机制。

### 并入
- `scripts/assistant.py`：逐行现金成本草稿、重复采购候选、历史/参考价/商品查询、商品映射、实际售价、改价任务、纠错候选审核、分店 SQLite 审计。
- `rules/pricing.json`：利润倍率与百位取整阈值的唯一执行来源。
- `knowledge/`、`learning/`、`tests/`：税务知识边界、纠错候选流程、回归与工具单测。
- `workflows/`：按任务加载的报单、商品、经营、西语模块。
- 脚本改进：无 IVA 不默认 21%；金额相对容差上限 1 ARS；待确认草稿禁入历史；卡片字体可由 `SUPER_FONT` 指定；安装器遇实体目录拒绝覆盖。

### 保留
- v1.7 的 `00_速查总览.md`、`data/待办总表.md`、`scripts/selfcheck.sh`、最新 `data/lecciones.md`。
- 手机默认路径：输出 `/sdcard/超市`、备份 `/sdcard/超市/备份`；保留 `SUPER_OUTPUT` / `SUPER_BACKUP` 覆盖。
- schema 1.6 与全部历史单据，不迁移、不重建。

### 清理
- 统一税率顺序为：已含税 → Serenísima → 票面税费合计 → 只印 IVA → 无分项待确认。
- 统一容差口径为 `max(绝对下限, min(1 ARS, 参考金额×1%))`。
- 把重复的旧版全文 `entry/legacy` 移入 `archive/legacy-docs/`，不参与加载。
- 修正 `workflows/memory.md` 与 `pipeline.md` 中“同时改多处规则”的旧指令，改为候选—确认—单源更新。

### 验证
- `python3 tests/regression.py`：17 份历史配对单据通过。
- `python3 tests/advanced.py`：分摊、混合税率、缺税/重复税、分店隔离通过。
- `bash scripts/selfcheck.sh`：核价器通过，17 份单据 0 BAD。
