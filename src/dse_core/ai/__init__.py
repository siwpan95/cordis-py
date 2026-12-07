"""AI 工具链（P3）：离线生成 / 报错解释 / 回归脚本 / 本地化。

设计约束：
- provider 只做 HTTP/本地/stub 三实现，**零厂商 SDK、零新增依赖**；
- key 只读环境变量，不进仓、不进存档、不进 telemetry；
- 生成物先过扫描与六道门禁才允许落内容目录，坏包不落盘（--force 也只写 draft）；
- stub 保证 CI 断网、无密钥全链路可跑。
"""

from .provider import ProviderError, get_provider
from .spec import load_spec, normalize_spec, validate_spec

__all__ = ["ProviderError", "get_provider", "load_spec", "normalize_spec", "validate_spec"]
