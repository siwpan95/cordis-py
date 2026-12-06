"""DSEngine —— Dictionary Scene Engine 的插件内核（独立包）。

本包**不依赖任何 dse 概念**：只有 `Service` / `Context` / `Fiber` 与事件总线。
应用层（`dse_core`）通过 `dse_core.runtime` 兼容 shim 继续使用旧 import。
上游对齐目标：Cordis 4.0.0-rc.13（见仓根 CORDIS-RC13-MATRIX.md）。
"""

from .runtime import Context, Fiber, Service

__all__ = ["Context", "Fiber", "Service"]
