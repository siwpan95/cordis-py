"""P8 导出端 AI：默认静态资产不破、--ai 才追加面板、密钥不内嵌、无 key 降级。"""

from __future__ import annotations

from pathlib import Path

import yaml

from dse_core.cli import main
from dse_core.export_html import _AI_PANEL, render_html

_SCENES = {
    "start": {"text": "起点", "choices": [{"text": "走", "goto": "end"}]},
    "end": {"text": "终点", "choices": [{"text": "再来", "goto": "@restart"}]},
}


def _html(ai=False):
    return render_html(_SCENES, "start", {}, title="t", ai=ai)


def test_default_export_has_no_ai_panel():
    html = _html(False)
    assert "ai-panel" not in html
    assert "chat/completions" not in html
    assert "AI 续写" not in html


def test_ai_panel_only_when_requested():
    html = _html(True)
    assert "ai-panel" in html
    assert "chat/completions" in html
    assert "AI 只产文本" in html and "不参与场景流转" in html


def test_ai_does_not_change_core_player():
    default = _html(False)
    ai = _html(True)
    assert ai.replace(_AI_PANEL, "") == default


def test_no_secret_is_embedded():
    html = _html(True)
    # 只有运行时输入框，没有 key 值，也没有环境变量名
    assert "DSE_AI_API_KEY" not in html
    assert "Bearer ' + key" in html  # key 来自页面输入
    assert "type=\"password\"" in html


def test_ai_panel_is_before_body_close():
    html = _html(True)
    assert html.index("ai-panel") < html.index("</body>")


def _project(tmp_path):
    proj = tmp_path / "proj"
    (proj / "content").mkdir(parents=True)
    (proj / "dse.yml").write_text(
        "- id: scenes\n  config:\n    packs: [./content/t.yml]\n- id: state\n- id: io\n- id: engine\n",
        encoding="utf-8",
    )
    pack = {"pack": {"id": "t", "name": "t", "version": "0.1.0", "entry": "start"},
            "scenes": _SCENES}
    (proj / "content" / "t.yml").write_text(yaml.safe_dump(pack, allow_unicode=True), encoding="utf-8")
    return proj


def test_cli_default_export_static(tmp_path):
    proj = _project(tmp_path)
    out = tmp_path / "a.html"
    assert main(["export-html", "--root", str(proj), "-o", str(out)]) == 0
    assert "ai-panel" not in out.read_text(encoding="utf-8")


def test_cli_ai_export(tmp_path):
    proj = _project(tmp_path)
    out = tmp_path / "b.html"
    assert main(["export-html", "--root", str(proj), "-o", str(out), "--ai"]) == 0
    text = out.read_text(encoding="utf-8")
    assert "ai-panel" in text and "chat/completions" in text


def test_ai_export_still_contains_static_data(tmp_path):
    proj = _project(tmp_path)
    out = tmp_path / "c.html"
    assert main(["export-html", "--root", str(proj), "-o", str(out), "--ai"]) == 0
    text = out.read_text(encoding="utf-8")
    assert '"scenes"' in text and '"readingExits"' in text


def test_ai_guide_and_releasing_docs_exist():
    root = Path(__file__).resolve().parents[1]
    ai = (root / "docs" / "AI-GUIDE.md").read_text(encoding="utf-8")
    rel = (root / "docs" / "RELEASING.md").read_text(encoding="utf-8")
    assert "AI 只产文本" in ai and "--ai" in ai
    assert "需授权" in rel and "twine upload" in rel
