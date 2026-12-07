"""S1 内容包/DSL 骨架：模板 12 个、requires 双向核对、--list/--dry-run、遍历结算。

验收口径（ROADMAP S1）：每个新模板生成后 check / doctor / traverse 三连全过；
requires.plugins 缺装时 doctor 点名；新增 ≥12 用例。
"""

from __future__ import annotations

import pytest

from dse_core.cli import _TEMPLATES, main
from dse_core.loader import load_pack_file
from dse_core.manifest import validate_manifest

_NEW_TEMPLATES = ["puzzle", "achievement-pack", "i18n-pack", "telemetry-pack", "ai-scene"]

_BASE = """- id: scenes
  config:
    packs: []
- id: state
  config:
    initial: { visits: {} }
- id: io
- id: engine
"""


def _project(tmp_path, name="proj"):
    proj = tmp_path / name
    proj.mkdir()
    (proj / "dse.yml").write_text(_BASE, encoding="utf-8")
    return proj


def _pack_entry(proj, pack_name):
    raw, _ = load_pack_file(proj / "content" / f"{pack_name}.yml")
    return raw.get("entry") or "start"


@pytest.mark.parametrize("template", _NEW_TEMPLATES)
def test_new_template_passes_all_gates(tmp_path, template, monkeypatch, capsys):
    monkeypatch.setenv("DSE_TELEMETRY", "0")
    proj = _project(tmp_path, template)
    pack = f"demo-{template}"

    assert main(["new", pack, "--template", template, "--root", str(proj)]) == 0
    capsys.readouterr()

    assert main(["check", "--root", str(proj)]) == 0, capsys.readouterr().err
    assert main(["doctor", "--root", str(proj)]) == 0, capsys.readouterr().err

    entry = _pack_entry(proj, pack)
    assert main(["traverse", "--root", str(proj), "--entry", entry]) == 0, capsys.readouterr().err
    assert main(["coverage", "--root", str(proj), "--entry", entry]) == 0, capsys.readouterr().err


def test_battle_template_auto_enables_combat(tmp_path, capsys):
    proj = _project(tmp_path)
    assert main(["new", "demo-battle", "--template", "battle", "--root", str(proj)]) == 0
    text = (proj / "dse.yml").read_text(encoding="utf-8")
    assert "- id: combat" in text
    assert "wolf" in text  # 最小敌人配置一并写入
    assert main(["doctor", "--root", str(proj)]) == 0, capsys.readouterr().err


def test_new_lists_all_templates(capsys):
    assert main(["new", "--list"]) == 0
    out = capsys.readouterr().out
    for template in _TEMPLATES:
        assert template in out
    assert len(_TEMPLATES) == 12


def test_new_dry_run_writes_nothing(tmp_path, capsys):
    proj = _project(tmp_path)
    assert main(["new", "demo", "--template", "puzzle", "--dry-run", "--root", str(proj)]) == 0
    assert not (proj / "content" / "demo.yml").exists()
    out = capsys.readouterr().out
    assert "[dry-run]" in out and "demo.yml" in out


def test_new_requires_explicit_root(capsys):
    """不给 --root 时落到安装包示例目录 → 必须拒绝，防止写进 site-packages。"""
    assert main(["new", "demo"]) == 1
    assert "请用 --root" in capsys.readouterr().err


def test_check_names_missing_required_plugin(tmp_path, capsys):
    proj = _project(tmp_path)
    (proj / "content").mkdir()
    (proj / "content" / "p.yml").write_text(
        "pack:\n  id: t\n  name: t\n  version: 0.1.0\n  entry: start\n"
        "  requires:\n    plugins: [combat]\n"
        "scenes:\n  start:\n    text: 开始\n",
        encoding="utf-8",
    )
    (proj / "dse.yml").write_text(_BASE.replace("packs: []", "packs: [./content/p.yml]"), encoding="utf-8")
    assert main(["check", "--root", str(proj)]) == 1
    assert "combat" in capsys.readouterr().err


def test_check_names_missing_required_state(tmp_path, capsys):
    proj = _project(tmp_path)
    (proj / "content").mkdir()
    (proj / "content" / "p.yml").write_text(
        "pack:\n  id: t\n  name: t\n  version: 0.1.0\n  entry: start\n"
        "  requires:\n    state: [gold]\n"
        "scenes:\n  start:\n    text: 开始\n",
        encoding="utf-8",
    )
    (proj / "dse.yml").write_text(_BASE.replace("packs: []", "packs: [./content/p.yml]"), encoding="utf-8")
    assert main(["check", "--root", str(proj)]) == 1
    err = capsys.readouterr().err
    assert "gold" in err and "未预声明" in err


def test_check_warns_unused_installed_plugin(tmp_path, capsys):
    proj = _project(tmp_path)
    (proj / "content").mkdir()
    (proj / "content" / "p.yml").write_text(
        "pack: { id: t, name: t, version: 0.1.0, entry: start }\n"
        "scenes:\n  start:\n    text: 开始\n",
        encoding="utf-8",
    )
    (proj / "dse.yml").write_text(
        _BASE.replace("packs: []", "packs: [./content/p.yml]") + "- id: combat\n",
        encoding="utf-8",
    )
    assert main(["check", "--root", str(proj)]) == 0
    assert "已装配但没有任何内容包声明使用" in capsys.readouterr().err


def test_manifest_declaration_types():
    assert any("必须是数组" in p for p in validate_manifest({"id": "x", "modes": "battle"}))
    assert any("requires.plugins" in p for p in validate_manifest(
        {"id": "x", "requires": {"plugins": "combat"}}
    ))
    assert any("未注册的模式" in p for p in validate_manifest({"id": "x", "modes": ["unknown-mode"]}))


def test_traverse_simulates_onenter(tmp_path, capsys):
    """onEnter 效果必须参与遍历求值：否则依赖它的选项会被当成死路。"""
    proj = _project(tmp_path)
    (proj / "content").mkdir()
    (proj / "content" / "p.yml").write_text(
        "pack: { id: t, name: t, version: 0.1.0, entry: start }\n"
        "scenes:\n"
        "  start:\n"
        "    text: 开始\n"
        "    onEnter: { 'flags.entered': true }\n"
        "    choices:\n"
        "      - { text: 只有进过才可见, if: 'flags.entered', goto: end }\n"
        "  end:\n    text: 完\n",
        encoding="utf-8",
    )
    (proj / "dse.yml").write_text(
        _BASE.replace("initial: { visits: {} }", "initial: { flags: {} }")
        .replace("packs: []", "packs: [./content/p.yml]"),
        encoding="utf-8",
    )
    assert main(["traverse", "--root", str(proj)]) == 0, capsys.readouterr().err


def test_traverse_simulates_visits(tmp_path, capsys):
    """visits 计数必须随遍历递增；否则依赖 visits 的深层分支永远走不到。"""
    proj = _project(tmp_path)
    (proj / "content").mkdir()
    (proj / "content" / "p.yml").write_text(
        "pack: { id: t, name: t, version: 0.1.0, entry: gate }\n"
        "scenes:\n"
        "  gate:\n"
        "    text: '第 {visits.gate} 次'\n"
        "    choices:\n"
        "      - { text: 再来, if: 'visits.gate < 3', goto: gate }\n"
        "      - { text: 深入, if: 'visits.gate >= 3', goto: end }\n"
        "  end:\n    text: 完\n",
        encoding="utf-8",
    )
    (proj / "dse.yml").write_text(
        _BASE.replace("packs: []", "packs: [./content/p.yml]"), encoding="utf-8"
    )
    assert main(["traverse", "--root", str(proj), "--entry", "gate"]) == 0, capsys.readouterr().err
    assert "end" in capsys.readouterr().out
