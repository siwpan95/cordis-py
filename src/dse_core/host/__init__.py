"""宿主与端侧骨架（P7）：会话运行器 + HTTP/SSE/Discord 三个薄适配层。

设计：所有宿主共用 :class:`SessionRunner`（内部用 P5 的 isolate 子域），
只替换 IO 适配器；同一内容包 + 同一输入脚本在三端得到同一最终场景。
"""

from .runner import BufferIO, SessionResult, SessionRunner

__all__ = ["BufferIO", "SessionResult", "SessionRunner"]
