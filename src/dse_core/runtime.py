"""兼容 shim —— 插件内核已迁至独立包 :mod:`dse_engine`（P1）。

`dse_core.runtime` 的旧 import 一律不破：

    from dse_core.runtime import Context, Service

P1 起内核契约、异步生命周期与 fiber 控制面都在 `dse_engine`，
本模块只做重导出；保留至少一个大版本（CONTRACT §8）。
"""

from __future__ import annotations

from dse_engine.runtime import Context, Fiber, Service

__all__ = ["Context", "Fiber", "Service"]
