"""构建 DSEngine 内核独立 wheel，并验证「只装内核」也能跑（P1 验收）。

用法：python scripts/build_kernel_wheel.py [--skip-verify]

产物：dist/kernel/dse_engine-<version>-py3-none-any.whl（dist/ 已被 .gitignore 覆盖）。
验证：把 wheel 装进临时 target 目录，只用 `dse_engine` 跑 100 次启停，断言零残留。
不发布 PyPI —— 正式发布留给 0.8.0 发版窗口（见 STATUS.md §6）。
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KERNEL_VERSION = "0.1.0"
BUILD_DIR = ROOT / "build" / "kernel_pkg"
OUT_DIR = ROOT / "dist" / "kernel"

_PYPROJECT = f"""[build-system]
requires = ["setuptools>=77"]
build-backend = "setuptools.build_meta"

[project]
name = "dse-engine"
version = "{KERNEL_VERSION}"
description = "DSEngine —— Dictionary Scene Engine 的插件内核（Service / Context / Fiber）"
readme = "README.md"
requires-python = ">=3.10"
license = "MIT"
authors = [{{ name = "全哥 (siwpan)" }}]
classifiers = [
    "Programming Language :: Python :: 3",
    "Programming Language :: Python :: 3.10",
    "Programming Language :: Python :: 3.11",
    "Programming Language :: Python :: 3.12",
    "Programming Language :: Python :: 3.13",
    "Programming Language :: Python :: 3.14",
]

[tool.setuptools.packages.find]
where = ["src"]
"""

_README = """# DSEngine

Dictionary Scene Engine 的插件内核：`Service` / `Context` / `Fiber` / 事件五模式 / effect / isolate。
零第三方依赖，对齐 Cordis 4.0.0-rc.13 语义。应用层 `dse-core` 依赖本包。
"""

_VERIFY = """
import sys, asyncio
sys.path.insert(0, TARGET)
from dse_engine import Context, Service

class A(Service):
    name = "a"

class B(Service):
    name = "b"
    inject = ("a",)

for _ in range(100):
    ctx = Context(root=".")
    ctx.use(A).use(B).start()
    ctx.on("tick", lambda: None)
    ctx.dispose()
    assert ctx.services == {}, "服务未清空"
    assert ctx._listeners["tick"] == [], "监听器残留"
    assert ctx._children == [], "子域残留"

class AsyncA(Service):
    name = "a"
    async def async_setup(self):
        return None
    def setup(self):
        async def disposer():
            return None
        self.effect(lambda: disposer)

for _ in range(20):
    ctx = Context(root=".")
    ctx.use(AsyncA)
    asyncio.run(ctx.astart())
    asyncio.run(ctx.adispose())
    assert ctx.services == {}

print("kernel standalone ok: 100 sync cycles + 20 async cycles")
"""


def build() -> Path:
    if BUILD_DIR.exists():
        shutil.rmtree(BUILD_DIR)
    (BUILD_DIR / "src").mkdir(parents=True)
    shutil.copytree(ROOT / "src" / "dse_engine", BUILD_DIR / "src" / "dse_engine")
    (BUILD_DIR / "pyproject.toml").write_text(_PYPROJECT, encoding="utf-8")
    (BUILD_DIR / "README.md").write_text(_README, encoding="utf-8")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [sys.executable, "-m", "build", "--wheel", "--outdir", str(OUT_DIR), str(BUILD_DIR)],
        check=True,
    )
    wheels = sorted(OUT_DIR.glob(f"dse_engine-{KERNEL_VERSION}-*.whl"))
    if not wheels:
        raise SystemExit("未生成内核 wheel")
    return wheels[-1]


def verify(wheel: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="dse_kernel_") as tmp:
        target = Path(tmp) / "target"
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--quiet", "--no-deps",
             "--target", str(target), str(wheel)],
            check=True,
        )
        env = dict(os.environ)
        env.pop("PYTHONPATH", None)
        code = _VERIFY.replace("TARGET", repr(str(target)))
        subprocess.run([sys.executable, "-c", code], cwd=tmp, env=env, check=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--skip-verify", action="store_true")
    args = parser.parse_args()
    wheel = build()
    print(f"built: {wheel}")
    if not args.skip_verify:
        verify(wheel)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
