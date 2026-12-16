#!/usr/bin/env bash
# 超市助理技能安装器：脚本放在哪，就链接哪，不依赖固定路径
set -e
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DST="$HOME/.dsh/skills/supermercado-baodian"
mkdir -p "$HOME/.dsh/skills"
if [ -e "$DST" ] || [ -L "$DST" ]; then
  echo "目标已存在，先移除：$DST"
  if [ -L "$DST" ]; then rm "$DST"; else echo "现有实体目录，请先手动备份迁移"; exit 1; fi
fi
ln -s "$SRC" "$DST"
echo "已安装：$DST -> $SRC"
echo "—— 校验 ——"
head -3 "$SRC/SKILL.md"
ls "$SRC/scripts" "$SRC/data"
echo "回到 App 新开一个会话即可看到技能 supermercado-baodian。"
