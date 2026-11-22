# -*- coding: utf-8 -*-
"""SKILL.md 渐进披露的读取原语（借鉴 OpenFilm 的技能入口约定）。

DSE 的内容包是数据（YAML），插件是代码；``skilldocs`` 管的是第三类东西：
**写给 agent / 人看的说明书**。入口文件 ``SKILL.md`` 带 frontmatter
（``name`` / ``description``）只做选路，子技能按需读，避免一次把全部上下文塞满。

本模块只做纯读取与路径校验，不执行内容、不启动引擎。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

_FM = re.compile(r'^---\r?\n([\s\S]*?)\r?\n---\r?\n')
_LINK = re.compile(r'\[[^\]]+\]\(([^)]+\.md)\)')


class SkillDocError(ValueError):
    """技能文件格式或路径不合法。"""


@dataclass(frozen=True)
class SkillDoc:
    name: str
    description: str
    body: str
    path: Path

    @property
    def dir(self) -> Path:
        return self.path.parent


def parse_skill(path: str | Path) -> SkillDoc:
    p = Path(path)
    if not p.is_file():
        raise SkillDocError(f'技能入口不存在: {p}')
    text = p.read_text(encoding='utf-8')
    m = _FM.match(text)
    if not m:
        raise SkillDocError(f'{p}: 缺少 frontmatter')
    fields: dict[str, str] = {}
    for line in m.group(1).splitlines():
        kv = re.match(r'^([A-Za-z_][\w-]*):\s*(.*)$', line)
        if kv:
            fields[kv.group(1)] = kv.group(2).strip()
    name, desc = fields.get('name'), fields.get('description')
    if not name or not desc:
        raise SkillDocError(f'{p}: frontmatter 缺 name 或 description')
    return SkillDoc(name=name, description=desc, body=text[m.end():], path=p)


def load_skill_dir(path: str | Path) -> SkillDoc:
    """从目录读 ``SKILL.md``，并校验 frontmatter.name 与目录名一致。"""
    d = Path(path)
    doc = parse_skill(d / 'SKILL.md')
    if doc.name != d.name:
        raise SkillDocError(f'{d}: name={doc.name} 与目录名 {d.name} 不一致')
    return doc


def subskill_links(doc: SkillDoc) -> tuple[str, ...]:
    """列出入口正文里的相对 .md 子技能链接（保持原文顺序，去重）。"""
    seen: list[str] = []
    for m in _LINK.finditer(doc.body):
        if m.group(1) not in seen:
            seen.append(m.group(1))
    return tuple(seen)


def read_subskill(doc: SkillDoc, link: str) -> str:
    """按入口里的相对链接读子技能；允许 ``../`` 指向同级共享手册，但不得逃出 skills 根。

    skills 根 = 技能入口目录的父目录（``skills/<name>/SKILL.md`` → ``skills/``）。
    """
    root = doc.dir.resolve().parent
    target = (doc.dir / link).resolve()
    if target != root and root not in target.parents:
        raise SkillDocError(f'子技能路径越界: {link}')
    if not target.is_file():
        raise SkillDocError(f'子技能不存在: {link}')
    return target.read_text(encoding='utf-8')


__all__ = ['SkillDoc', 'SkillDocError', 'parse_skill', 'load_skill_dir',
           'subskill_links', 'read_subskill']
