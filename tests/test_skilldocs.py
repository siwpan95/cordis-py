# -*- coding: utf-8 -*-
"""SKILL.md 渐进披露读取原语测试。"""
from pathlib import Path

import pytest

from dse_core.skilldocs import (
    SkillDocError, load_skill_dir, parse_skill, read_subskill, subskill_links,
)


def _skill_dir(tmp_path: Path) -> Path:
    d = tmp_path / 'dse'
    d.mkdir()
    (d / 'SKILL.md').write_text(
        '---\nname: dse\ndescription: DSE 内容包入口\n---\n\n'
        '# DSE\n\n按需读 [写内容包](content.md) 与 [运行手册](../runbook.md)。\n',
        encoding='utf-8',
    )
    (d / 'content.md').write_text('# 写内容包\n', encoding='utf-8')
    (tmp_path / 'runbook.md').write_text('# 运行手册\n', encoding='utf-8')
    return d


def test_parse_and_load_skill(tmp_path):
    d = _skill_dir(tmp_path)
    doc = load_skill_dir(d)
    assert doc.name == 'dse'
    assert doc.description == 'DSE 内容包入口'
    assert '按需读' in doc.body


def test_name_must_match_directory(tmp_path):
    d = _skill_dir(tmp_path)
    (d / 'SKILL.md').write_text('---\nname: other\ndescription: x\n---\n', encoding='utf-8')
    with pytest.raises(SkillDocError, match='不一致'):
        load_skill_dir(d)


def test_subskill_links_and_read(tmp_path):
    d = _skill_dir(tmp_path)
    doc = load_skill_dir(d)
    assert subskill_links(doc) == ('content.md', '../runbook.md')
    assert read_subskill(doc, 'content.md').startswith('# 写内容包')
    assert '运行手册' in read_subskill(doc, '../runbook.md')


def test_traversal_and_missing(tmp_path):
    d = _skill_dir(tmp_path)
    doc = load_skill_dir(d)
    with pytest.raises(SkillDocError, match='越界'):
        read_subskill(doc, '../../secrets.md')
    with pytest.raises(SkillDocError, match='不存在'):
        read_subskill(doc, 'nope.md')


def test_frontmatter_required(tmp_path):
    p = tmp_path / 'plain.md'
    p.write_text('# 没有 frontmatter\n', encoding='utf-8')
    with pytest.raises(SkillDocError, match='缺少 frontmatter'):
        parse_skill(p)
