"""插件 SDK（P2）：entry point 发现 + `dse plugin new` 脚手架。

不依赖网络、不真的安装发行物：用假 EntryPoint 钉住解析链；
脚手架产物用 importlib 直接加载校验。
"""

from __future__ import annotations

import importlib.util
import sys

import pytest

from dse_core import sdk
from dse_core.cli import main
from dse_core.runtime import Service


class Dummy(Service):
    name = "dummy-ep"


class NotAService:
    pass


class FakeEntryPoint:
    def __init__(self, name, value, obj):
        self.name = name
        self.value = value
        self._obj = obj

    def load(self):
        return self._obj


def test_entry_point_resolution(monkeypatch):
    monkeypatch.setattr(
        sdk, "_entry_point_map", lambda: {"dummy-ep": FakeEntryPoint("dummy-ep", "pkg:Dummy", Dummy)}
    )
    assert sdk._resolve_plugin("dummy-ep") is Dummy


def test_entry_point_rejects_non_service(monkeypatch):
    monkeypatch.setattr(
        sdk, "_entry_point_map", lambda: {"bad": FakeEntryPoint("bad", "pkg:Bad", NotAService)}
    )
    with pytest.raises(TypeError, match="不是 Service 的子类"):
        sdk._resolve_plugin("bad")


def test_dotted_path_still_works(monkeypatch):
    monkeypatch.setattr(sdk, "_entry_point_map", dict)
    assert sdk._resolve_plugin("dse_core.plugins.state.StateService").name == "state"


class BrokenEntryPoint(FakeEntryPoint):
    def load(self):
        raise ImportError("missing-dep")


def test_list_entry_point_plugins_reports_load_errors(monkeypatch):
    monkeypatch.setattr(
        sdk, "_entry_point_map", lambda: {
            "ok": FakeEntryPoint("ok", "pkg:Dummy", Dummy),
            "broken": BrokenEntryPoint("broken", "pkg:Broken", None),
        }
    )
    report = {item["name"]: item for item in sdk.list_entry_point_plugins()}
    assert "error" not in report["ok"]
    assert "missing-dep" in report["broken"]["error"]


def test_plugin_new_scaffold(tmp_path):
    rc = main(["plugin", "new", "my-ai", "--root", str(tmp_path)])
    assert rc == 0
    plugin_file = tmp_path / "plugins" / "my_ai.py"
    test_file = tmp_path / "tests" / "test_my_ai.py"
    assert plugin_file.is_file() and test_file.is_file()
    assert (tmp_path / "plugins" / "__init__.py").is_file()

    spec = importlib.util.spec_from_file_location("my_ai_plugin", plugin_file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    cls = module.MyAiService
    assert issubclass(cls, Service)
    assert cls.name == "my-ai"
    assert "greeting" in cls.config_schema["properties"]

    # 生成的测试模板至少语法正确、能导入
    source = test_file.read_text(encoding="utf-8")
    compile(source, str(test_file), "exec")


def test_plugin_new_refuses_overwrite(tmp_path):
    assert main(["plugin", "new", "demo", "--root", str(tmp_path)]) == 0
    assert main(["plugin", "new", "demo", "--root", str(tmp_path)]) == 1


def test_plugin_new_rejects_bad_name(tmp_path):
    assert main(["plugin", "new", "Bad Name", "--root", str(tmp_path)]) == 1


def test_doctor_lists_entry_points(tmp_path, monkeypatch, capsys):
    # 最小工程（包内示例）+ 假 entry point
    monkeypatch.setattr(
        sdk, "_entry_point_map", lambda: {"demo-ep": FakeEntryPoint("demo-ep", "pkg:Dummy", Dummy)}
    )
    rc = main(["doctor"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "entry point 插件" in out
    assert "demo-ep" in out
