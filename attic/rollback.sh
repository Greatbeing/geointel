#!/bin/bash
# 把 attic/ 中的脚本移回原路径（与 MANIFEST.md 对应）
set -e
cd "$(dirname "$0")/.."
git mv attic/decide-nvidia.py decide-nvidia.py
git mv attic/decide-bilingual.py decide-bilingual.py
echo "rolled back; commit to persist"
