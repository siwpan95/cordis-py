"""P8 收官一致性：命令清单 / 分类器 / 文档与 pkm 资产 / 待授权清单。"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from dse_core.cli import main

_ROOT = Path(__file__).resolve().parents[1]
_COMMANDS = [
    "play", "scenes", "info", "check", "packs", "saves", "doctor", "new", "plugin",
    "graph", "test", "export-html", "analyze", "explain", "inspect", "serve", "ai",
    "i18n-extract", "traverse", "coverage",
]


def test_readme_declares_19_commands():
    text = (_ROOT / "README.md").read_text(encoding="utf-8")
    assert "19 子命令" in text
    for command in ("serve", "inspect", "ai", "explain"):
        assert command in text


def test_every_documented_command_has_help():
    for command in _COMMANDS:
        with pytest.raises(SystemExit) as exc:
            main([command, "--help"])
        assert exc.value.code == 0, command


def test_beta_classifier_and_python314():
    text = (_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "Development Status :: 4 - Beta" in text
    assert "Programming Language :: Python :: 3.14" in text


def test_pkm_lists_core_docs():
    text = (_ROOT / "pkm.entry.yml").read_text(encoding="utf-8")
    for name in ("README.md", "STATUS.md", "PLAN.md", "ROADMAP.md", "CONTRACT.md",
                 "CHANGELOG.md", "docs/HOSTING.md", "docs/AI-GUIDE.md", "docs/RELEASING.md"):
        assert f"path: {name}" in text, name


def test_releasing_doc_lists_pending_authorizations():
    text = (_ROOT / "docs" / "RELEASING.md").read_text(encoding="utf-8")
    assert "待授权清单" in text
    for item in ("1.0.0", "tag", "PyPI"):
        assert item in text


def test_readme_mentions_ai_export_and_trust_boundary():
    text = (_ROOT / "README.md").read_text(encoding="utf-8")
    assert "--ai" in text
    assert "AI 只产文本" in text or "不参与场景流转" in text


def test_changelog_has_unreleased_section():
    text = (_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "## [Unreleased]" in text
    assert "P7" in text and "P8" in text or "宿主骨架" in text


def test_version_bumped_for_authorized_release():
    """授权后发版：pyproject / sdk 必须是 1.0.0，且 CHANGELOG 有对应小节。"""
    from dse_core.sdk import __version__

    assert __version__ == "1.0.0"
    text = (_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert re.search(r'^version = "1\.0\.0"$', text, re.M)
    assert "## [1.0.0]" in (_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
