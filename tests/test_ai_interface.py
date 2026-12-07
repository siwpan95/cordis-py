"""AI 回写接口回归（P1-c 契约钉）：

钉住"第三方插件 + `engine/command` + `state` 回写 + `{path}` 插值"这条真实路径——
`dict-scene-engine@python` 的 `plugins/ai_gen.py`（commit d1a538b）就是这么做的：
不改 schema、不改引擎、不新增 mode，AI 产物写进 state 供后续场景插值。

本测试**不依赖任何 AI 端点**：用本地假插件模拟"调 provider 后写回"，
保证以后内核抽包/重构不会把这条第三方扩展路径弄断。
"""

from __future__ import annotations

import os

from dse_core.sdk import create_engine

_PACK = """pack: { id: t, name: 接口测试, version: 0.1.0, entry: start }
scenes:
  start:
    title: 雾中
    text: 雾很浓，什么也看不清。
    choices:
      - { text: 继续, goto: mid }
  mid:
    title: 雾散
    text: |
      前情：{ai.last}
    choices:
      - { text: 走, goto: end }
  end:
    text: 完
    choices:
      - { text: 再来, goto: '@restart' }
"""

_DSE_YML = """- id: scenes
  config:
    packs:
      - ./content/pack.yml
- id: state
  config:
    initial: { ai: { last: '（还没有生成）' } }
- id: io
- id: engine
- id: ai_stub.AiStub
"""

_PLUGIN = '''"""假 AI 插件：只验证接口，不调任何网络。"""

from dse_core.runtime import Service


class AiStub(Service):
    name = "ai"
    inject = ("state", "io")

    def setup(self):
        self.on("engine/command", self._on_command)

    def _on_command(self, line, choices):
        text = (line or "").strip()
        if text == "ai" or text.startswith("ai "):
            self.ctx.state.set("ai.last", "雾里传来一声轻笑。")
            return {"type": "noop"}
        return None
'''


def _make_project(tmp_path):
    proj = tmp_path / "proj"
    (proj / "content").mkdir(parents=True)
    (proj / "dse.yml").write_text(_DSE_YML, encoding="utf-8")
    (proj / "content" / "pack.yml").write_text(_PACK, encoding="utf-8")
    (proj / "ai_stub.py").write_text(_PLUGIN, encoding="utf-8")
    return proj


def test_third_party_ai_plugin_writes_state_and_interpolates(tmp_path, monkeypatch, capsys):
    """模块.类名 插件 → 命令拦截 → state 回写 → 下一帧插值，全链路可用。"""
    proj = _make_project(tmp_path)
    monkeypatch.syspath_prepend(str(proj))  # 让 sdk 能 import ai_stub.AiStub

    os.environ["DSE_INPUT"] = "ai 写一段雾,1,1"
    try:
        ctx = create_engine(proj)
        state = ctx.services["state"]
        engine = ctx.services["engine"]
        engine.start()
    finally:
        os.environ.pop("DSE_INPUT", None)

    assert state.get("ai.last") == "雾里传来一声轻笑。"
    assert engine.current == "end"
    out = capsys.readouterr().out
    # 命令回写后引擎重绘，{ai.last} 插值生效
    assert "雾里传来一声轻笑。" in out
    ctx.dispose()


def test_third_party_plugin_resolves_by_module_path(tmp_path, monkeypatch):
    """`模块.类名` 解析路径是 P1 契约的一部分（第三方插件不在安装包里）。"""
    from dse_core.sdk import _resolve_plugin

    proj = _make_project(tmp_path)
    monkeypatch.syspath_prepend(str(proj))
    cls = _resolve_plugin("ai_stub.AiStub")
    assert cls.name == "ai"
    assert cls.inject == ("state", "io")
