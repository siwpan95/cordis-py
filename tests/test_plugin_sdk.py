"""插件 SDK（P2）：entry point 发现 + `dse plugin new` 脚手架。

不依赖网络、不真的安装发行物：用假 EntryPoint 钉住解析链；
脚手架产物用 importlib 直接加载校验。
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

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


def test_all_builtin_plugins_declare_config_schema():
    """P2-b：15 个内置插件全部声明 config_schema（空 schema 也要显式声明）。"""
    missing = [name for name, cls in sdk._BUILTIN_PLUGINS.items() if not isinstance(cls.config_schema, dict)]
    assert missing == []
    # 关键插件的配置键确实被声明（防漏写）
    keys = {
        "state": {"initial", "bounds", "fatal", "loopKeep"},
        "engine": {"entry", "seed", "maxHistory", "prompt"},
        "scenes": {"packs"},
        "save": {"dir"},
        "trade": {"goods", "schedule", "place"},
        "sound": {"mute", "sampleRate", "sounds", "dir"},
    }
    for name, expected in keys.items():
        declared = set(sdk._BUILTIN_PLUGINS[name].config_schema.get("properties", {}))
        assert expected <= declared, f"{name} 缺少 {expected - declared}"


def test_builtin_config_type_error_fails_before_start(tmp_path):
    """类型错误在 ctx.start() 前响亮报错（P2 的核心价值）。"""
    from dse_engine import Context

    with pytest.raises(ValueError, match="类型应为 list"):
        Context(root=tmp_path).use(sdk._BUILTIN_PLUGINS["scenes"], {"packs": "not-a-list"}).start()


def test_real_entry_point_distribution_e2e(tmp_path):
    """伪造一个已安装发行物（dist-info + entry_points.txt），子进程里真装配。

    不走 pip、不联网：只依赖 importlib.metadata 对 sys.path 上 dist-info 的发现规则。
    """
    site = tmp_path / "site"
    (site / "demo_pkg").mkdir(parents=True)
    (site / "demo_pkg" / "__init__.py").write_text("", encoding="utf-8")
    (site / "demo_pkg" / "plugin.py").write_text(
        "import os\n"
        "from pathlib import Path\n"
        "from dse_engine import Service\n\n"
        "class DemoService(Service):\n"
        "    name = 'demo-plugin'\n"
        "    def setup(self):\n"
        "        marker = os.environ.get('DEMO_MARKER')\n"
        "        if marker:\n"
        "            Path(marker).write_text('setup-ok', encoding='utf-8')\n",
        encoding="utf-8",
    )
    dist = site / "demo_pkg-0.1.0.dist-info"
    dist.mkdir()
    (dist / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: demo-pkg\nVersion: 0.1.0\n", encoding="utf-8"
    )
    (dist / "entry_points.txt").write_text(
        "[dse_core.plugins]\ndemo-plugin = demo_pkg.plugin:DemoService\n", encoding="utf-8"
    )

    proj = tmp_path / "proj"
    (proj / "content").mkdir(parents=True)
    (proj / "dse.yml").write_text(
        "- id: scenes\n  config:\n    packs: [./content/pack.yml]\n"
        "- id: state\n- id: io\n- id: engine\n- id: demo-plugin\n",
        encoding="utf-8",
    )
    (proj / "content" / "pack.yml").write_text(
        "pack: { id: t, name: t, version: 0.1.0, entry: start }\n"
        "scenes:\n  start:\n    text: 开始\n    choices:\n      - { text: 走, goto: end }\n"
        "  end:\n    text: 完\n",
        encoding="utf-8",
    )

    src = Path(__file__).resolve().parents[1] / "src"
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join([str(site), str(src)])
    env["DSE_INPUT"] = "1"
    marker = tmp_path / "marker.txt"
    env["DEMO_MARKER"] = str(marker)

    doctor = subprocess.run(
        [sys.executable, "-m", "dse_core.cli", "doctor", "--root", str(proj)],
        capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(tmp_path),
    )
    assert doctor.returncode == 0, doctor.stderr
    assert "demo-plugin" in doctor.stdout
    assert "entry point 插件" in doctor.stdout

    play = subprocess.run(
        [sys.executable, "-m", "dse_core.cli", "play", "--root", str(proj), "--input", "1"],
        capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(tmp_path),
    )
    assert play.returncode == 0, play.stderr
    assert marker.read_text(encoding="utf-8") == "setup-ok"


def test_builtin_takes_precedence_over_entry_point(monkeypatch):
    """内置插件名优先于同名 entry point（防第三方劫持基础服务）。"""
    monkeypatch.setattr(
        sdk, "_entry_point_map", lambda: {"state": FakeEntryPoint("state", "pkg:Dummy", Dummy)}
    )
    cls = sdk._resolve_plugin("state")
    assert cls.name == "state" and cls is sdk._BUILTIN_PLUGINS["state"]


def test_unknown_plugin_error_mentions_entry_group(monkeypatch):
    monkeypatch.setattr(sdk, "_entry_point_map", dict)
    with pytest.raises(ValueError, match="dse_core.plugins"):
        sdk._resolve_plugin("no-such-plugin")


def test_builtin_config_defaults_applied(tmp_path):
    """schema 的 default 与代码隐式默认一致（sound.sampleRate=22050）。"""
    from dse_engine import Context

    ctx = Context(root=tmp_path).use(sdk._BUILTIN_PLUGINS["sound"], {}).start()
    assert ctx.services["sound"].config["sampleRate"] == 22050
    ctx.dispose()


def test_plugin_new_prints_manifest_and_entry_point(tmp_path, capsys):
    assert main(["plugin", "new", "demo", "--root", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "- id: plugins.demo.DemoService" in out
    assert 'dse_core.plugins' in out


def test_scaffold_generated_plugin_assembles(tmp_path):
    """脚手架产物（含 inject state/io）能被真实装配为 ACTIVE。"""
    assert main(["plugin", "new", "demo", "--root", str(tmp_path)]) == 0
    sys.path.insert(0, str(tmp_path))
    try:
        import importlib

        module = importlib.import_module("plugins.demo")
        from dse_engine import Context

        ctx = Context(root=tmp_path)
        ctx.use(sdk._BUILTIN_PLUGINS["state"]).use(sdk._BUILTIN_PLUGINS["io"])
        ctx.use(module.DemoService, {})
        ctx.start()
        assert ctx.fiber("demo").state == "ACTIVE"
        ctx.dispose()
    finally:
        sys.path.remove(str(tmp_path))


def test_doctor_statically_validates_config(tmp_path, capsys):
    """doctor 静态校验配置：engine.maxHistory 写成字符串 → 退出码 1 且点名。"""
    proj = tmp_path / "proj"
    (proj / "content").mkdir(parents=True)
    (proj / "dse.yml").write_text(
        "- id: scenes\n  config:\n    packs: [./content/pack.yml]\n"
        "- id: state\n- id: io\n"
        "- id: engine\n  config:\n    maxHistory: many\n",
        encoding="utf-8",
    )
    (proj / "content" / "pack.yml").write_text(
        "pack: { id: t, name: t, version: 0.1.0, entry: start }\n"
        "scenes:\n  start:\n    text: 开始\n",
        encoding="utf-8",
    )
    rc = main(["doctor", "--root", str(proj)])
    err = capsys.readouterr().err
    assert rc == 1
    assert "maxHistory" in err and "配置校验失败" in err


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
