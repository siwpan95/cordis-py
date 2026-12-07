#!/usr/bin/env bash
# dse-core 统一质量门（本地 CI 等价入口）。
#
# 用法（仓库根目录）：bash scripts/ci.sh
# 环境变量：
#   PYTHON=<解释器>   缺省 python
#   SKIP_INSTALL=1    跳过依赖安装（离线且依赖已齐时用）
#   SKIP_BUILD=1      跳过 build/twine check（仅需快速回归时用）
#
# 门禁顺序即 PLAN/P0 口径：pytest → check → traverse → coverage → build → twine → 版本三方核对。
# 不接发版：本脚本绝不执行 twine upload，也不需要任何密钥。

set -euo pipefail
cd "$(dirname "$0")/.."

PYTHON="${PYTHON:-python}"
export PYTHONPATH="src${PYTHONPATH:+:$PYTHONPATH}"
# 部分机器全局装有会在 Python 3.13+ 崩溃的 pytest 自动加载插件；与本项目无关，统一禁用。
export PYTEST_DISABLE_PLUGIN_AUTOLOAD=1

echo "== [1/7] dependencies =="
if [ "${SKIP_INSTALL:-0}" != "1" ]; then
  "$PYTHON" -m pip install --quiet --disable-pip-version-check \
    "PyYAML>=6.0" "jsonschema>=4.0" "pytest>=7.0" build twine
else
  echo "（SKIP_INSTALL=1，跳过安装）"
fi

echo "== [2/7] pytest =="
"$PYTHON" -m pytest -q

echo "== [3/7] dse check（静态门） =="
"$PYTHON" -m dse_core.cli check

echo "== [4/7] dse traverse（动态门） =="
"$PYTHON" -m dse_core.cli traverse

echo "== [5/7] dse coverage（结局覆盖门） =="
"$PYTHON" -m dse_core.cli coverage

if [ "${SKIP_BUILD:-0}" != "1" ]; then
  echo "== [6/7] build + twine check =="
  "$PYTHON" -m build
  # 只查分发包文件：dist/kernel/ 是内核 wheel 子目录，twine 会把目录当非法分发包
  "$PYTHON" -m twine check dist/*.whl dist/*.tar.gz
  if [ "${SKIP_KERNEL:-0}" != "1" ]; then
    echo "== [6b/7] 内核独立 wheel（DSEngine）+ 100 次启停验证 =="
    "$PYTHON" scripts/build_kernel_wheel.py
  fi
  if [ "${SKIP_BENCH:-0}" != "1" ]; then
    echo "== [6c/7] 1000 场景运行时基线（装配/check/traverse） =="
    PYTHONPATH=src "$PYTHON" scripts/bench_runtime.py --scenes 1000 --json dist/bench-runtime.json
  fi
else
  echo "== [6/7] build（SKIP_BUILD=1，跳过） =="
fi

echo "== [7/7] 版本三方核对（pyproject / sdk / git tag） =="
"$PYTHON" scripts/check_version.py

echo "CI gates all passed: dse-core"
