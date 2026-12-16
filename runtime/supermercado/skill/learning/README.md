# 纠错学习
`data/lecciones.md` 是历史经验。现行纠错候选写入 `runtime/<店>/assistant.sqlite` 的 `learning` 表：`python3 scripts/assistant.py --store default learn <json>`（字段 scope/supplier/code/field/value/evidence），审核用 `learning-review <json> --confirm`（status=confirmed/rejected/revoked）。scope 可为 document/product/supplier_product/supplier/category/store/global。默认 candidate；确认且通过回归后才生效。此版本是人工审核工作流，不自动应用候选规则。

`learning/candidates.jsonl` 是 2026-12 早期的手工候选日志（id/date/scope/supplier_id/product_code/field/old_value/new_value/evidence/status），保留查阅，不再写入；里面已确认的条目只作历史证据。当前票面明确证据优先于旧箱规。冲突时暂停，保留原规则和回滚记录。
