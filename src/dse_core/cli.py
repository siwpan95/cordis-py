"""命令行 dse —— 16 个子命令：play / scenes / info / check / packs / saves /
doctor / new / plugin / graph / test / export-html / analyze / i18n-extract /
traverse / coverage。

移植自 dse-core(Node) cli.js。约定：stdout 只放结果，诊断走 stderr；
check / traverse / coverage 发现问题退出码 1。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

from . import __version__, graph
from .loader import load_pack_file, load_project, load_yaml, read_plugin_config
from .plugins.scenes import find_dangling, validate_scenes
from .sdk import engine_root, inspect_project, load_dict, load_packs, play
from .schema import validate_pack

# ------------------------------------------------------------ 脚手架模板（dse new）


_TEMPLATES: dict[str, str] = {
    "hub": """pack:
  id: {name}
  name: {title}
  version: 0.1.0
  entry: start
scenes:
  start:
    title: 枢纽
    text: （写你的开场正文）
    choices:
      - text: 分支甲
        goto: branch-a
      - text: 分支乙
        goto: branch-b
  branch-a:
    title: 分支甲
    text: （写分支甲的内容）
    choices:
      - text: 回到枢纽
        goto: start
  branch-b:
    title: 分支乙
    text: （写分支乙的内容）
    choices:
      - text: 结局
        goto: end
  end:
    title: 结局
    text: （写结局正文）
""",
    "battle": """pack:
  id: {name}
  name: {title}
  version: 0.1.0
  entry: start
  modes: [battle]
  requires:
    plugins: [combat]
scenes:
  start:
    title: 遭遇前
    text: （写遭遇前的铺垫；敌人配置在 dse.yml 的 combat.enemies）
    choices:
      - text: 拔剑
        goto: fight
  fight:
    title: 战斗
    text: （写战斗开场）
    mode: battle
    battle: {{ enemy: wolf, onWin: win, onLose: lose, onFlee: start }}
  win:
    title: 胜利
    text: （写胜利后的内容）
  lose:
    title: 失败
    text: （写失败后的内容）
""",
    "branch": """pack:
  id: {name}
  name: {title}
  version: 0.1.0
  entry: start
scenes:
  start:
    title: 抉择
    text: （写正文）
    choices:
      - text: 答应
        do: {{ 'flags.{name}.agreed': true }}
        goto: end-yes
      - text: 拒绝
        if: 'gold >= 10'
        goto: end-no
  end-yes:
    title: 结局 · 应下
    text: （写正文）
  end-no:
    title: 结局 · 拒了
    text: （写正文）
""",
    "loop": """pack:
  id: {name}
  name: {title}
  version: 0.1.0
  entry: start
scenes:
  start:
    title: 循环起点
    text: （写正文；clues.loop.* 下的知识跨轮保留，见 dse.yml 的 state.loopKeep）
    choices:
      - text: 进入循环
        goto: '@loop:start'
""",
    "diary": """pack:
  id: {name}
  name: {title}
  version: 0.1.0
  entry: start
  modes: [diary]
  requires:
    plugins: [diary]
scenes:
  start:
    title: 夜读
    text: （写正文；diary 插件接管回溯，未安装时引擎会响亮报错）
    mode: diary
    diary: {{ onExit: start }}
""",
    "dialogue": """pack:
  id: {name}
  name: {title}
  version: 0.1.0
  entry: start
  modes: [dialogue]
  requires:
    plugins: [dialogue]
scenes:
  start:
    title: 对话
    text: （写正文）
    mode: dialogue
    dialogue:
      npc: （NPC 名）
      notes: 3
      onEnd: start
      topics:
        - id: t1
          name: 话题一
          reply: （对方回答）
""",
    "trade": """pack:
  id: {name}
  name: {title}
  version: 0.1.0
  entry: start
  modes: [trade]
  requires:
    plugins: [trade]
scenes:
  start:
    title: 开市
    text: （写正文）
    mode: trade
    trade: {{ name: 集市, days: 3, onEnd: end }}
  end:
    title: 收市
    text: （写正文）
""",
    "puzzle": """pack:
  id: {name}
  name: {title}
  version: 0.1.0
  entry: hall
scenes:
  hall:
    title: 机关厅
    text: '三面石壁各有一处凹槽。石台刻着：「一左，二右，三正中」。这是你第 {{visits.hall}} 次站在这里。'
    choices:
      - text: 按下左边凹槽
        once: true
        goto: hall
      - text: 按下右边凹槽
        if: 'visits.hall >= 2'
        once: true
        goto: hall
      - text: 按下正中凹槽
        if: 'visits.hall >= 3'
        goto: end-open
      - text: 退出机关厅
        goto: end-leave
  end-open:
    title: 结局 · 石门开
    text: 机括连响三声，石门向两侧滑开。
    choices:
      - {{ text: 再来一次, goto: '@restart' }}
  end-leave:
    title: 结局 · 退出
    text: 你退了出去，石厅重归安静。
    choices:
      - {{ text: 再来一次, goto: '@restart' }}
""",
    "achievement-pack": """pack:
  id: {name}
  name: {title}
  version: 0.1.0
  entry: gate
  requires:
    plugins: [achievements]
scenes:
  gate:
    title: 试炼厅外
    text: 一扇青铜门，门缝里透出暖光。
    choices:
      - {{ text: 推门而入, goto: hall }}
      - {{ text: 转身离开, goto: end-quiet }}
  hall:
    title: 试炼厅
    text: 长明灯悬在梁上，灯芯未点。
    choices:
      - {{ text: 点燃长明灯, goto: end-lit }}
      - {{ text: 吹灭灯火, goto: end-dark }}
  end-lit:
    title: 结局 · 长明
    text: 灯亮了，满室生温。
    choices:
      - {{ text: 再来一次, goto: '@restart' }}
  end-dark:
    title: 结局 · 长夜
    text: 最后一缕光也熄了。
    choices:
      - {{ text: 再来一次, goto: '@restart' }}
  end-quiet:
    title: 结局 · 未入
    text: 你转身离开，铜门在背后合拢。
    choices:
      - {{ text: 再来一次, goto: '@restart' }}
""",
    "i18n-pack": """pack:
  id: {name}
  name: {title}
  version: 0.1.0
  entry: start
  requires:
    plugins: [i18n]
scenes:
  start:
    title: '@title@'
    text: '@intro@'
    choices:
      - {{ text: '@go@', goto: end }}
  end:
    title: '@end_title@'
    text: '@outro@'
    choices:
      - {{ text: '@again@', goto: '@restart' }}
""",
    "telemetry-pack": """pack:
  id: {name}
  name: {title}
  version: 0.1.0
  entry: start
  requires:
    plugins: [telemetry]
scenes:
  start:
    title: 埋点示例
    text: 每一步都会被记录（默认写 telemetry.jsonl；DSE_TELEMETRY=0 可关）。
    choices:
      - {{ text: 走左边, goto: left-end }}
      - {{ text: 走右边, goto: right-end }}
  left-end:
    title: 结局 · 左
    text: 左边是一条安静的路。
    choices:
      - {{ text: 再来一次, goto: '@restart' }}
  right-end:
    title: 结局 · 右
    text: 右边是一条热闹的路。
    choices:
      - {{ text: 再来一次, goto: '@restart' }}
""",
    "ai-scene": """pack:
  id: {name}
  name: {title}
  version: 0.1.0
  entry: fog
scenes:
  fog:
    title: 雾中
    text: |
      雾里有个声音在说话，你听不清。
      这个场景是静态兜底：装一个第三方 AI 插件，让它把生成文本写进
      state 的 ai.last 路径，再用 ai.last 插值即可接上（见 README 作者指南）。
      没有插件时，它就是一个普通的可玩场景。
    choices:
      - {{ text: 走进雾里, goto: end-fog }}
      - {{ text: 退回原路, goto: end-back }}
  end-fog:
    title: 结局 · 入雾
    text: 雾合拢了，声音停下来。
    choices:
      - {{ text: 再来一次, goto: '@restart' }}
  end-back:
    title: 结局 · 回头
    text: 你退回来路，雾在背后慢慢散了。
    choices:
      - {{ text: 再来一次, goto: '@restart' }}
""",
}

# 模板元数据：描述（--list 用）+ 生成时需确保装配的插件（含最小可跑配置）
_TEMPLATE_META: dict[str, dict] = {
    "hub": {"desc": "三岔枢纽：分支 + 结局", "plugins": []},
    "battle": {
        "desc": "战斗线（combat 接管 mode: battle）",
        "plugins": [{
            "id": "combat",
            "config": {
                "weapons": {"rusty_sword": {"name": "锈剑", "atk": 4}},
                "enemies": {"wolf": {
                    "name": "独眼狼", "hp": 12, "atk": 3, "def": 0, "crit": 0.1,
                    "drops": {"gold": 5},
                }},
            },
        }],
    },
    "branch": {"desc": "条件分支 + 双结局", "plugins": []},
    "loop": {"desc": "@loop 时间循环骨架", "plugins": []},
    "diary": {"desc": "日记回溯（diary 插件）", "plugins": [{"id": "diary"}]},
    "dialogue": {"desc": "对话（dialogue 插件）", "plugins": [{"id": "dialogue"}]},
    "trade": {"desc": "经营（trade 插件）", "plugins": [{"id": "trade"}]},
    "puzzle": {"desc": "条件链机关（visits 顺序 + once 选项）", "plugins": []},
    "achievement-pack": {
        "desc": "成就解锁（achievements 插件）",
        "plugins": [{
            "id": "achievements",
            "config": {"list": [
                {"id": "enter-hall", "name": "入门", "desc": "走进试炼厅", "when": 'scene == "hall"'},
                {"id": "light-keeper", "name": "掌灯", "desc": "点亮长明灯", "when": 'scene == "end-lit"'},
            ]},
        }],
    },
    "i18n-pack": {
        "desc": "@key@ 本地化（i18n 插件 + 示例翻译表）",
        "plugins": [{
            "id": "i18n",
            "config": {"locales": {"zh-CN": {
                "title": "本地化示例", "intro": "这段文字来自 i18n 翻译表。",
                "go": "继续", "end_title": "结局", "outro": "故事到这里结束。",
                "again": "再来一次",
            }}},
        }],
    },
    "telemetry-pack": {"desc": "埋点（telemetry 插件）", "plugins": [{"id": "telemetry"}]},
    "ai-scene": {"desc": "AI 回写静态兜底（无插件也可玩）", "plugins": []},
}

_ID_RE = re.compile(r"^[a-z][a-z0-9_-]*$")

# ------------------------------------------------------------ 插件脚手架（dse plugin new）

_PLUGIN_TEMPLATE = '''"""第三方插件 {name} —— 由 `dse plugin new` 生成（{date}）。

加载方式（二选一）：
1. dse.yml 写 `- id: plugins.{module}.{cls}`，工程根加入 PYTHONPATH；
2. 打包发行时在 pyproject 声明 entry point（组 `dse_core.plugins`）。

契约：注册即可逆副作用（监听器/定时器/外部连接）一律包进 self.effect 或 self.on。
"""

from dse_engine import Service


class {cls}(Service):
    name = "{name}"
    inject = ("state", "io")          # 按需调整依赖
    config_schema = {{                 # 拼写错误在 ctx.start() 前响亮报错
        "properties": {{
            "greeting": {{"type": "str", "default": "你好"}},
        }}
    }}

    def setup(self) -> None:
        self.on("scene/enter", self._on_scene_enter)

    def _on_scene_enter(self, scene_id, scene) -> None:
        # 例：按场景追加一行提示；写回 state 由内容作者约定路径
        # self.ctx.state.set("plugin.last", scene_id)
        pass
'''

_PLUGIN_TEST_TEMPLATE = '''"""插件 {name} 的最小测试（由 `dse plugin new` 生成）。

运行：PYTHONPATH="<工程根>:<引擎 src>" pytest tests/test_{module}.py -q
"""

from dse_engine import Context
from plugins.{module} import {cls}


def test_{module}_loads():
    ctx = Context(root=".")
    ctx.use({cls}, {{}})
    ctx.start()
    assert ctx.fiber("{name}").state == "ACTIVE"
    ctx.dispose()
'''


def _print_banner() -> None:
    title = f"字 典 场 景 引 擎  v{__version__}"
    width = sum(2 if ord(ch) > 0x2E7F else 1 for ch in title)
    border = "═" * 40
    print(f"╔{border}╗")
    print(f"║   {title}{' ' * max(0, 37 - width)}║")
    print(f"║   Dictionary Scene Engine (Python){' ' * max(0, 37 - 32)}║")
    print(f"╚{border}╝")


def _resolve_root(root: str | None) -> str:
    """未指定 --root 时：当前目录有 dse.yml 就用它，否则用包内自带示例工程。"""
    if root is not None:
        return root
    cwd = Path.cwd()
    if (cwd / "dse.yml").is_file():
        return str(cwd)
    return str(engine_root())


def _cmd_play(args) -> int:
    if args.input:
        os.environ["DSE_INPUT"] = args.input
    if args.banner:
        _print_banner()
    try:
        return play(root=args.root, entry=args.entry)
    finally:
        # 与 _cmd_test 同口径：不残留进程环境（同进程连跑多局会串脚本）
        os.environ.pop("DSE_INPUT", None)


def _cmd_scenes(args) -> int:
    data = load_dict(args.root)
    print(f"工程: {data['root']}（入口 {data['entry']}，内容包 {len(data['packFiles'])} 个）")
    for scene_id in data["ids"]:
        scene = data["dict"][scene_id]
        mode = scene.get("mode") or "normal"
        title = scene.get("title") or scene_id
        n_choices = len(scene.get("choices") or [])
        print(f"  {scene_id:<20} [{mode:<8}] {title}（{n_choices} 选项）")
    print(f"共 {len(data['ids'])} 个场景")
    return 0


def _cmd_info(args) -> int:
    report = inspect_project(args.root)
    print(f"工程: {report['root']}")
    print(f"入口: {report['entry']}")
    print(f"场景: {report['scenes']} | 结局: {report['endings']}（可达 {report['endingsReachable']}）")
    print(f"内容包: {', '.join(report['packFiles']) or '（无）'}")
    for m in report["packs"]:
        print(f"  - {m['id']} v{m['version']}《{m['name']}》 {m['scenes']} 场景 modes={m['modes']}")
    if report["dangling"]:
        print("悬空跳转:", file=sys.stderr)
        for d in report["dangling"]:
            print(f"  - {d['from']} -> {d['to']} ({d['kind']})", file=sys.stderr)
    if report["unreachable"]:
        print(f"警告: 不可达场景 {', '.join(report['unreachable'])}", file=sys.stderr)
    return 0


def _assembly_problems(project, manifest, *, include_modes: bool = True) -> tuple[list[str], list[str]]:
    """内容声明 ↔ dse.yml 装配的双向核对（S1）。

    正向：requires.plugins / requires.state / pack.modes 声明的依赖必须已装配、已预声明；
    反向：已装配的能力插件若没有任何内容包声明使用，给警告（不是错误）。
    """
    from .modes import MODE_REGISTRY

    entries = [
        item for item in (manifest if isinstance(manifest, list) else [])
        if isinstance(item, dict) and item.get("id")
    ]
    installed = {item["id"] for item in entries}
    state_initial = read_plugin_config(manifest, "state").get("initial") or {}
    errors: list[str] = []
    warnings: list[str] = []
    used: set[str] = set()

    for m in project.manifests:
        requires = m.get("requires") or {}
        for pid in requires.get("plugins") or []:
            used.add(pid)
            if pid not in installed:
                errors.append(f'内容包 {m["id"]} requires.plugins 声明了 {pid}，但 dse.yml 未装配')
        for field in requires.get("state") or []:
            if field not in state_initial:
                errors.append(
                    f'内容包 {m["id"]} requires.state 声明了 {field}，但 state.initial 未预声明'
                )
        if include_modes:
            for mode in m.get("modes") or []:
                plugin = MODE_REGISTRY.get(mode, {}).get("plugin")
                if plugin:
                    used.add(plugin)
                    if plugin not in installed:
                        errors.append(
                            f'内容包 {m["id"]} 使用模式 {mode}，需要插件 {plugin} 但 dse.yml 未装配'
                        )

    core = {"scenes", "state", "io", "engine"}
    for pid in sorted(installed):
        if pid not in core and pid not in used:
            warnings.append(f"插件 {pid} 已装配但没有任何内容包声明使用（requires.plugins / modes）")
    return errors, warnings


def _cmd_check(args) -> int:
    root = Path(args.root)
    problems: list[str] = []
    try:
        project = load_project(root)
    except Exception as exc:  # noqa: BLE001 — 加载失败本身就是 check 的结论
        print(f"[check] 工程加载失败: {exc}", file=sys.stderr)
        return 1

    # 1. Schema + 结构校验（逐内容包）
    for rel in project.pack_files:
        path = (root / rel).resolve()
        _, scenes = load_pack_file(path)
        problems += validate_pack(scenes, source=rel)
        problems += validate_scenes(scenes, rel)

    # 2. 悬空跳转
    problems += find_dangling(project.dict)

    # 3. 内容声明 ↔ dse.yml 装配（requires.plugins / requires.state / modes）
    manifest = load_yaml(root / "dse.yml")
    assembly_errors, assembly_warnings = _assembly_problems(project, manifest)
    problems += assembly_errors
    for warning in assembly_warnings:
        print(f"警告: {warning}", file=sys.stderr)

    # 4. 图分析（不可达仅警告，不判失败）
    report = graph.analyze(project.dict, project.entry)

    if problems:
        print(f"[check] 发现 {len(problems)} 个问题:", file=sys.stderr)
        for p in problems:
            print(p, file=sys.stderr)
        return 1
    print(f"[check] 通过：{report['scenes']} 场景 / {len(report['endings'])} 结局（可达 {len(report['endingsReachable'])}）")
    if report["unreachable"]:
        print(f"警告: 不可达场景 {', '.join(report['unreachable'])}", file=sys.stderr)
    return 0


def _cmd_packs(args) -> int:
    packs = load_packs(args.root)
    if not packs:
        print("（没有内容包）")
        return 0
    for m in packs:
        print(f"  {m['id']:<16} v{m['version']:<8} 《{m['name']}》 {m['scenes']} 场景  modes={m['modes']}")
        if m["requires"]["plugins"]:
            print(f"  {'':<16} 依赖插件: {', '.join(m['requires']['plugins'])}")
    print(f"共 {len(packs)} 个内容包")
    return 0


def _cmd_saves(args) -> int:
    """离线列出存档位（不启动引擎）。"""
    root = Path(args.root)
    manifest = load_yaml(root / "dse.yml")
    save_cfg = read_plugin_config(manifest, "save")
    save_dir = (root / (save_cfg.get("dir") or "./saves")).resolve()
    # 与 loader 白名单同口径：存档目录不允许越出工程目录（盘点 B1 第二处）
    from .loader import _allow_external

    if not save_dir.is_relative_to(root.resolve()) and not _allow_external():
        print(f"存档目录越出工程目录: {save_dir}", file=sys.stderr)
        return 1
    if not save_dir.is_dir():
        print(f"（存档目录不存在: {save_dir}）")
        return 0
    slots = []
    for f in sorted(save_dir.glob("*.json")):
        try:
            record = json.loads(f.read_text(encoding="utf-8"))
            slots.append((f.stem, record.get("scene"), record.get("savedAt", "")))
        except (OSError, json.JSONDecodeError):
            slots.append((f.stem, "（损坏）", ""))
    if not slots:
        print(f"（暂无存档: {save_dir}）")
        return 0
    for slot, scene, saved_at in slots:
        print(f"  {slot:<16} 场景: {scene}  保存于: {saved_at}")
    print(f"共 {len(slots)} 个存档（目录: {save_dir}）")
    return 0


def _cmd_doctor(args) -> int:
    """工程体检：结构 + 图分析 + 内容模式 vs 已装插件交叉核对。"""
    root = Path(args.root)
    problems: list[str] = []
    try:
        project = load_project(root)
        manifest = load_yaml(root / "dse.yml")
    except Exception as exc:  # noqa: BLE001
        print(f"[doctor] 工程加载失败: {exc}", file=sys.stderr)
        return 1

    # 结构 + 悬空
    for rel in project.pack_files:
        path = (root / rel).resolve()
        _, scenes = load_pack_file(path)
        problems += validate_pack(scenes, source=rel)
        problems += validate_scenes(scenes, rel)
    problems += find_dangling(project.dict)

    # requires.plugins / requires.state 双向核对（modes 由下方逐模式行覆盖）
    assembly_errors, assembly_warnings = _assembly_problems(project, manifest, include_modes=False)
    problems += assembly_errors
    for warning in assembly_warnings:
        print(f"警告: {warning}", file=sys.stderr)

    report = graph.analyze(project.dict, project.entry)

    # 内容用到的模式 vs dse.yml 已装插件
    from .modes import MODE_REGISTRY

    installed = {
        item.get("id") for item in (manifest if isinstance(manifest, list) else []) if isinstance(item, dict)
    }
    used_modes = {(s.get("mode") or "normal") for s in project.dict.values()}
    print(f"工程: {root}")
    print(f"场景 {report['scenes']} | 结局 {len(report['endings'])}（可达 {len(report['endingsReachable'])}）"
          f" | 悬空 {len(report['dangling'])} | 不可达 {len(report['unreachable'])}")
    print(f"内容用到的模式: {', '.join(sorted(used_modes))}")
    for mode in sorted(used_modes):
        if mode == "normal":
            continue
        plugin = MODE_REGISTRY.get(mode, {}).get("plugin") or mode
        status = "✓" if plugin in installed else "✗ 未安装"
        print(f"  {mode:<10} → 插件 {plugin:<12} {status}")
        if plugin not in installed:
            problems.append(f"模式 {mode} 需要插件 {plugin}，但 dse.yml 未安装")

    # 插件依赖拓扑巡检（静态解析 inject，不启动引擎；对齐 Cordis fiber 巡检）
    from .sdk import _resolve_plugin

    plugin_ids: list[str] = []
    for pid in ["scenes", "state", "io", "engine"] + [
        item["id"] for item in (manifest if isinstance(manifest, list) else [])
        if isinstance(item, dict) and item.get("id")
    ]:
        if pid not in plugin_ids:
            plugin_ids.append(pid)

    classes: dict[str, type] = {}
    for pid in plugin_ids:
        try:
            classes[pid] = _resolve_plugin(pid)
        except Exception as exc:  # noqa: BLE001
            problems.append(f"插件 {pid} 无法解析: {exc}")
    for pid, cls in classes.items():
        for dep in cls.inject:
            if dep not in classes:
                problems.append(f"插件 {pid} 依赖未加载的服务: {dep}")

    # 静态配置校验（P2）：把类型/枚举/缺键错误提前到 doctor，不必等 ctx.start()
    from .runtime import Context as _Context

    for item in (manifest if isinstance(manifest, list) else []):
        if not isinstance(item, dict) or not item.get("id"):
            continue
        pid = item["id"]
        cls = classes.get(pid)
        if cls is None:
            continue
        try:
            _Context._validate_config(cls, item.get("config") or {})
        except Exception as exc:  # noqa: BLE001 — 配置问题就是 doctor 的结论
            problems.append(f"插件 {pid} 配置校验失败: {exc}")

    ordered: list[str] = []
    remaining = dict(classes)
    while remaining:
        ready = [p for p, c in remaining.items() if all(d in ordered for d in c.inject)]
        if not ready:
            problems.append(f"插件依赖存在循环: {sorted(remaining)}")
            break
        for p in ready:
            ordered.append(p)
            del remaining[p]
    if ordered:
        print(f"插件启动顺序（拓扑序）: {' → '.join(ordered)}")

    # entry point 插件发现（P2）：发现不执行；加载失败记为问题，不静默
    from .sdk import list_entry_point_plugins

    eps = list_entry_point_plugins()
    if eps:
        print(f"entry point 插件（组 dse_core.plugins）: {len(eps)}")
        for ep in eps:
            if ep.get("error"):
                problems.append(f"entry point 插件 {ep['name']} 加载失败: {ep['error']}")
            else:
                print(f"  {ep['name']:<20} {ep['value']}")

    # P4：实时 fiber 态（--live 才真正装配；默认仍是零副作用静态巡检）
    if getattr(args, "live", False):
        from .sdk import create_engine

        try:
            live_ctx = create_engine(root)
            try:
                fibers = live_ctx.inspect()
            finally:
                live_ctx.dispose()
            print("实时 fiber 状态:")
            for item in fibers:
                print(f"  {item['name']:<12} {item['state']}")
        except Exception as exc:  # noqa: BLE001 — 装配失败就是 doctor 的结论
            problems.append(f"实时装配失败: {type(exc).__name__}: {exc}")

    if problems:
        print(f"[doctor] 发现 {len(problems)} 个问题:", file=sys.stderr)
        for p in problems:
            print(p, file=sys.stderr)
        return 1
    print("[doctor] 健康")
    return 0


def _cmd_inspect(args) -> int:
    """P4：输出实时 fiber 快照（`--json` 机读，供编排/巡检消费）。"""
    from .sdk import create_engine

    try:
        ctx = create_engine(args.root)
    except Exception as exc:  # noqa: BLE001
        print(f"[inspect] 装配失败: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    try:
        fibers = ctx.inspect()
    finally:
        ctx.dispose()
    if args.json:
        print(json.dumps({"root": str(Path(args.root)), "fibers": fibers}, ensure_ascii=False, indent=2))
    else:
        print(f"fiber 数: {len(fibers)}")
        for item in fibers:
            print(f"  {item['name']:<14} {item['state']:<10} inject={','.join(item.get('inject') or [])}")
    return 0


def _list_templates() -> None:
    print("可用模板（dse new <包名> --template <模板>）：")
    for tid in sorted(_TEMPLATES):
        meta = _TEMPLATE_META.get(tid, {})
        plugins = ", ".join(item["id"] for item in meta.get("plugins") or []) or "无"
        print(f"  {tid:<18} {meta.get('desc', '')}")
        print(f"  {'':<18} 需装配插件: {plugins}")


def _ensure_plugin_entries(manifest_path: Path, plugins: list[dict]) -> list[str]:
    """把模板需要的插件补进 dse.yml（只追加缺失项，保留原有注释与顺序）。"""
    if not manifest_path.is_file():
        return []
    data = load_yaml(manifest_path)
    existing = {
        item.get("id") for item in (data if isinstance(data, list) else []) if isinstance(item, dict)
    }
    import yaml as _yaml

    blocks, added = [], []
    for item in plugins:
        if item.get("id") in existing:
            continue
        blocks.append(
            _yaml.safe_dump([item], allow_unicode=True, sort_keys=False, default_flow_style=False)
        )
        added.append(item["id"])
    if blocks:
        text = manifest_path.read_text(encoding="utf-8")
        if not text.endswith("\n"):
            text += "\n"
        manifest_path.write_text(text + "\n" + "".join(blocks), encoding="utf-8")
    return added


def _cmd_new(args) -> int:
    """脚手架：生成 YAML 内容包骨架，自动装配所需插件并跑 check + doctor。"""
    if getattr(args, "list_templates", False):
        _list_templates()
        return 0
    name = (args.name or "").strip()
    if Path(args.root).resolve() == engine_root().resolve():
        print("[new] 请用 --root 指定工程目录（避免写进引擎安装包示例）", file=sys.stderr)
        return 1
    if not _ID_RE.match(name):
        print(f"[new] 包名非法: {name}（小写字母开头，仅 a-z 0-9 _ -）", file=sys.stderr)
        return 1
    template = _TEMPLATES.get(args.template)
    if template is None:
        print(f"[new] 未知模板: {args.template}（可用: {', '.join(sorted(_TEMPLATES))}）", file=sys.stderr)
        return 1
    root = Path(args.root)
    content_dir = root / "content"
    target = content_dir / f"{name}.yml"
    manifest_path = root / "dse.yml"
    rel_entry = f"./content/{name}.yml"
    meta = _TEMPLATE_META.get(args.template, {"plugins": []})
    if target.exists():
        print(f"[new] 文件已存在: {target}", file=sys.stderr)
        return 1
    if args.dry_run:
        print(f"[dry-run] 将写入: {target}")
        if manifest_path.is_file():
            print(f"[dry-run] 将挂进 {manifest_path}（scenes.packs）: - {rel_entry}")
            data = load_yaml(manifest_path)
            installed = {
                item.get("id") for item in (data if isinstance(data, list) else []) if isinstance(item, dict)
            }
            for item in meta.get("plugins") or []:
                mark = "已装配" if item["id"] in installed else "将自动装配"
                print(f"[dry-run] 插件 {item['id']}: {mark}")
        return 0
    content_dir.mkdir(parents=True, exist_ok=True)
    target.write_text(template.format(name=name, title=args.title or name), encoding="utf-8")
    print(f"已生成 {target}")

    # 挂进 dse.yml 的 scenes.packs（文本级插入，保留注释与格式）
    if manifest_path.is_file():
        lines = manifest_path.read_text(encoding="utf-8").splitlines()
        last_pack_idx = None
        empty_packs_idx = None
        in_scenes = False
        for i, line in enumerate(lines):
            if re.match(r"^-\s+id:\s+scenes\s*$", line):
                in_scenes = True
            elif re.match(r"^-\s+id:", line) and in_scenes:
                in_scenes = False
            if in_scenes and re.match(r"^\s+-\s+\./content/.*\.(yml|yaml)\s*$", line):
                last_pack_idx = i
            if in_scenes and re.match(r"^\s*packs:\s*\[\]\s*$", line):
                empty_packs_idx = i
        if last_pack_idx is not None:
            indent = re.match(r"^(\s+)-\s", lines[last_pack_idx]).group(1)
            lines.insert(last_pack_idx + 1, f"{indent}- {rel_entry}")
            manifest_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            print(f"已挂进 {manifest_path}（scenes.packs）")
        elif empty_packs_idx is not None:
            indent = re.match(r"^(\s*)packs:", lines[empty_packs_idx]).group(1)
            lines[empty_packs_idx] = f"{indent}packs:"
            lines.insert(empty_packs_idx + 1, f"{indent}  - {rel_entry}")
            manifest_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            print(f"已挂进 {manifest_path}（scenes.packs，原为空列表）")
        else:
            print(f"未找到 scenes.packs 锚点，请手动在 {manifest_path} 添加: - {rel_entry}")
        added = _ensure_plugin_entries(manifest_path, meta.get("plugins") or [])
        if added:
            print(f"已自动装配插件: {', '.join(added)}")
    else:
        print(f"工程无 dse.yml，跳过自动校验；请手动创建并添加 packs: - {rel_entry}")
        return 0

    # 生成后自动跑一次 check + doctor（S1 验收：模板必须开箱可用）
    from types import SimpleNamespace

    print("== 自动校验 ==")
    check_rc = _cmd_check(SimpleNamespace(root=str(root)))
    doctor_rc = _cmd_doctor(SimpleNamespace(root=str(root)))
    print(
        f"[new] 自动校验: check {'✓' if check_rc == 0 else '✗'} / "
        f"doctor {'✓' if doctor_rc == 0 else '✗'}"
    )
    return 0


def _cmd_plugin_new(args) -> int:
    """生成第三方插件骨架：模块 + 测试 + dse.yml / entry point 片段（P2 SDK）。"""
    from datetime import date

    name = args.name.strip()
    if not _ID_RE.match(name):
        print(f"[plugin] 插件名非法: {name}（小写字母开头，仅 a-z 0-9 _ -）", file=sys.stderr)
        return 1
    root = Path(args.root)
    module = name.replace("-", "_")
    cls = "".join(part.capitalize() for part in re.split(r"[-_]", name)) + "Service"
    plugins_dir = root / "plugins"
    tests_dir = root / "tests"
    plugins_dir.mkdir(parents=True, exist_ok=True)
    init_py = plugins_dir / "__init__.py"
    if not init_py.exists():
        init_py.write_text("", encoding="utf-8")
    target = plugins_dir / f"{module}.py"
    if target.exists():
        print(f"[plugin] 文件已存在: {target}", file=sys.stderr)
        return 1
    target.write_text(
        _PLUGIN_TEMPLATE.format(name=name, cls=cls, module=module, date=date.today().isoformat()),
        encoding="utf-8",
    )
    test_target = tests_dir / f"test_{module}.py"
    if not test_target.exists():
        tests_dir.mkdir(parents=True, exist_ok=True)
        test_target.write_text(
            _PLUGIN_TEST_TEMPLATE.format(name=name, cls=cls, module=module), encoding="utf-8"
        )
    print(f"已生成插件: {target}")
    print(f"已生成测试: {test_target}")
    print("\ndse.yml 片段（PYTHONPATH 需包含工程根）:")
    print(f"- id: plugins.{module}.{cls}")
    print('\n打包发行时的 entry point 声明（pyproject.toml）:')
    print('[project.entry-points."dse_core.plugins"]')
    print(f'{name} = "plugins.{module}:{cls}"')
    return 0


def _cmd_graph(args) -> int:
    """导出场景图：Graphviz DOT 或 Mermaid（Twine passage map 的 CLI 对应物）。"""
    data = load_dict(args.root)
    scenes, entry = data["dict"], data["entry"]
    out = graph.to_mermaid(scenes, entry) if args.format == "mermaid" else graph.to_dot(scenes, entry)
    if args.output:
        Path(args.output).write_text(out, encoding="utf-8")
        print(f"已导出 {args.format} 场景图: {args.output}（{len(scenes)} 场景）")
    else:
        print(out, end="")
    return 0


def _cmd_test(args) -> int:
    """脚本化回归：跑输入序列，断言最终场景与状态表达式（CI 友好）。"""
    import random as _random

    from .sdk import create_engine

    os.environ["DSE_INPUT"] = args.script
    try:
        ctx = create_engine(args.root, entry=args.entry)
        engine = ctx.services["engine"]
        state = ctx.services["state"]  # 先抓引用：engine 结束后 ctx.dispose() 会清空服务表
        if args.seed is not None:
            engine.rng = _random.Random(args.seed)
        engine.start()
    finally:
        os.environ.pop("DSE_INPUT", None)  # 不残留进程环境（pytest 同进程连跑）

    failures: list[str] = []
    if args.expect_scene is not None and engine.current != args.expect_scene:
        failures.append(f"最终场景应为 {args.expect_scene}，实际 {engine.current}")
    for expr in args.expect or []:
        if not state.check(expr):
            failures.append(f'状态断言失败: "{expr}"')
    if args.expect_exit is not None and engine.exit_code != args.expect_exit:
        failures.append(f"退出码应为 {args.expect_exit}，实际 {engine.exit_code}")

    if failures:
        for f in failures:
            print(f"[test] ✗ {f}", file=sys.stderr)
        return 1
    print(f"[test] ✓ 通过（剧本 {len(args.script.split(','))} 步，最终场景 {engine.current}，退出码 {engine.exit_code}）")
    return 0


def _cmd_export_html(args) -> int:
    """导出单文件 HTML 播放器（normal 模式工程；mode 场景响亮警告）。"""
    from .export_html import find_unsupported, render_html

    data = load_dict(args.root)
    scenes, entry = data["dict"], data["entry"]

    # 取 state 插件配置：初始值 + 0.7.0 的数值护栏 / 失败分支
    manifest = load_yaml(Path(data["root"]) / "dse.yml")
    initial: dict = {}
    bounds: dict = {}
    fatal: list = []
    for item in (manifest if isinstance(manifest, list) else []):
        if isinstance(item, dict) and item.get("id") == "state":
            cfg = item.get("config") or {}
            initial = cfg.get("initial") or {}
            bounds = cfg.get("bounds") or {}
            fatal = cfg.get("fatal") or []

    warnings = find_unsupported(scenes)
    for w in warnings:
        print(f"[export-html] ⚠ {w}", file=sys.stderr)

    out_path = Path(args.output or f"{Path(data['root']).name}.html")
    title = args.title or Path(data["root"]).name
    out_path.write_text(
        render_html(scenes, entry, initial, title=title, bounds=bounds, fatal=fatal,
                    ai=bool(getattr(args, "ai", False))),
        encoding="utf-8",
    )
    suffix = "，含可选 AI 面板（密钥运行时自填，不内嵌）" if getattr(args, "ai", False) else ""
    print(f"已导出单文件播放器: {out_path}（{len(scenes)} 场景，警告 {len(warnings)} 条{suffix}）")
    return 0


def _cmd_analyze(args) -> int:
    """消费 telemetry 埋点 JSONL，输出路径分布报告（选择埋点 → 迭代闭环）。"""
    import json
    from collections import Counter

    path = Path(args.root) / (args.file or "telemetry.jsonl")
    if not path.is_file():
        print(f"[analyze] 埋点文件不存在: {path}（先在 dse.yml 启用 telemetry 插件并游玩）", file=sys.stderr)
        return 1

    sessions = 0
    scene_visits: Counter = Counter()
    choice_counts: Counter = Counter()
    endings: Counter = Counter()
    bad_lines = 0
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                bad_lines += 1
                continue
            event = rec.get("event")
            if event == "session/start":
                sessions += 1
            elif event == "scene/enter":
                scene_visits[rec.get("scene") or "?"] += 1
            elif event == "choice/made":
                choice_counts[(rec.get("scene") or "?", rec.get("choice") or "?")] += 1
            elif event == "engine/end":
                endings[rec.get("scene") or "?"] += 1

    print(f"埋点文件: {path}")
    print(f"会话数: {sessions} | 场景访问 {sum(scene_visits.values())} 次 | 选择 {sum(choice_counts.values())} 次"
          f" | 结局到达 {sum(endings.values())} 次" + (f" | 坏行 {bad_lines}" if bad_lines else ""))
    if scene_visits:
        print("\n场景访问 Top:")
        for scene, n in scene_visits.most_common(args.top):
            print(f"  {scene:<24} {n}")
    if choice_counts:
        print("\n选项分布:")
        by_scene: dict[str, list] = {}
        for (scene, choice), n in choice_counts.items():
            by_scene.setdefault(scene, []).append((choice, n))
        for scene, items in by_scene.items():
            total = sum(n for _, n in items)
            print(f"  #{scene}")
            for choice, n in sorted(items, key=lambda x: -x[1]):
                print(f"    {n:>4} ({n * 100 // total:>3}%)  {choice}")
    if endings:
        print("\n结局到达率:")
        total_end = sum(endings.values())
        for scene, n in endings.most_common():
            print(f"  {scene:<24} {n}（{n * 100 // total_end}%）")
    if getattr(args, "summary", False):
        top_scene = scene_visits.most_common(1)[0] if scene_visits else ("—", 0)
        top_choice = max(choice_counts.items(), key=lambda kv: kv[1]) if choice_counts else (("—", "—"), 0)
        print("\n摘要:")
        print(f"  {sessions} 个会话 / {sum(scene_visits.values())} 次场景进入；"
              f"最常进入 {top_scene[0]}（{top_scene[1]} 次）")
        print(f"  最常选择 {top_choice[0][0]} 的「{top_choice[0][1]}」（{top_choice[1]} 次）")
        print(f"  结局分布: {', '.join(f'{k}={v}' for k, v in endings.most_common()) or '（无）'}")
    return 0


def _cmd_i18n_extract(args) -> int:
    """P10 行级本地化提取（Yarn Spinner localization-first 的 dse 对应物）。

    扫全部场景的 text / title / choices[].text / extraText[].text，生成
    i18n/<locale>.yml 待翻译表：key = <场景>.<字段>[.<序号>]，value 缺省原文。
    已存在的表增量合并 —— 已翻译的 key 保留译值，新 key 补原文，删除的 key
    移入表尾注释块（不静默丢翻译）。
    """
    import yaml

    root = Path(args.root)
    data = load_dict(args.root)
    scenes = data["dict"]

    extracted: dict[str, str] = {}
    for sid, scene in scenes.items():
        if not isinstance(scene, dict):
            continue
        for field in ("text", "title"):
            value = scene.get(field)
            if isinstance(value, str) and value.strip() and "@" not in value:
                extracted[f"{sid}.{field}"] = value
        for i, choice in enumerate(scene.get("choices") or []):
            if isinstance(choice, dict):
                value = choice.get("text")
                if isinstance(value, str) and value.strip() and "@" not in value:
                    extracted[f"{sid}.choices.{i}"] = value
        for j, seg in enumerate(scene.get("extraText") or []):
            if isinstance(seg, dict):
                value = seg.get("text")
                if isinstance(value, str) and value.strip() and "@" not in value:
                    extracted[f"{sid}.extraText.{j}"] = value

    out_dir = root / "i18n"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{args.locale}.yml"

    existing: dict = {}
    if out_path.is_file():
        loaded = load_yaml(out_path)
        if isinstance(loaded, dict):
            existing = loaded

    merged: dict[str, str] = {}
    kept = 0
    for key, source in extracted.items():
        if key in existing and existing[key] != source:
            merged[key] = existing[key]  # 已译值优先（不被原文覆盖）
            kept += 1
        else:
            merged[key] = source
    orphans = sorted(k for k in existing if k not in extracted)

    header = (
        f"# dse i18n-extract 生成 · locale: {args.locale}\n"
        f"# 共 {len(merged)} 条（保留已译 {kept} 条）；内容里以 @key@ 引用，"
        f"dse.yml 的 i18n.locales.{args.locale} 挂本表\n"
    )
    body = yaml.safe_dump(merged, allow_unicode=True, sort_keys=True, width=120)
    if orphans:
        body += "\n# ---- 已下线的 key（源内容已删除，确认后手动清理）----\n"
        body += "".join(f"# {k}: {existing[k]!r}\n" for k in orphans)
    out_path.write_text(header + body, encoding="utf-8")
    print(f"已提取 {len(merged)} 条文本 → {out_path}（保留已译 {kept} 条，下线 {len(orphans)} 条）")
    return 0


def _run_traverse(args):
    """装配引擎跑一次遍历，返回 (trace, ctx)。调用方负责 dispose。"""
    from .sdk import create_engine
    from .traverse import traverse

    # 0.7.0 起 create_engine(entry=...) 直接注入 engine config，不再写 DSE_ENTRY。
    # 这里仍做一次环境还原，是防御性的：外部显式设置的 DSE_ENTRY 不该被遍历带偏。
    prev_entry = os.environ.get("DSE_ENTRY")
    ctx = create_engine(args.root, entry=args.entry)
    try:
        # engine.entry 已经正确处理「--entry 覆盖 > dse.yml 的 engine.entry > start」
        entry = args.entry or ctx.services["engine"].entry
        trace = traverse(
            ctx,
            entry=entry,
            seed=getattr(args, "seed", None),
            max_steps=getattr(args, "max_steps", 500),
            max_revisit=getattr(args, "max_revisit", 3),
        )
    except Exception:
        ctx.dispose()
        raise
    finally:
        if prev_entry is None:
            os.environ.pop("DSE_ENTRY", None)
        else:
            os.environ["DSE_ENTRY"] = prev_entry
    return trace, ctx


def _cmd_traverse(args) -> int:
    """状态遍历：动态走遍全图，验证条件/效果/跳转真的能跑通。

    与 ``dse check`` 的分工：check 是静态校验（Schema / 悬空），不会执行条件；
    traverse 真的把引擎跑起来，因此能抓到「条件表达式炸了」「选项条件恒假导致
    死路」这类静态查不出的问题。
    """
    trace, ctx = _run_traverse(args)
    try:
        if args.json:
            print(json.dumps(trace.to_dict(), ensure_ascii=False, indent=2))
        else:
            print(f"访问场景: {len(trace.visited)} | 走过边: {len(trace.edges)} | 结局: {len(trace.endings)}")
            print(f"完整路径: {trace.paths}")
            if trace.endings:
                print(f"可达结局: {', '.join(sorted(trace.endings))}")
            if trace.truncated:
                print(f"截断分支: {'; '.join(trace.truncated)}", file=sys.stderr)
            if trace.errors:
                print(f"发现 {len(trace.errors)} 个问题:", file=sys.stderr)
                for e in trace.errors:
                    print(f"  - [{e['scene']}] {e['error']}", file=sys.stderr)
        return 1 if trace.errors else 0
    finally:
        ctx.dispose()


def _cmd_coverage(args) -> int:
    """结局覆盖门：每个结局都要有来源，双缺即失败（退出码 1）。

    来源：T = 本次动态遍历走到；E = --e2e 声明的既有端到端用例。
    这条门专门拦「新加了结局但没人验证过」—— 静态 lint 对此完全无感。
    """
    from .traverse import coverage

    trace, ctx = _run_traverse(args)
    try:
        report = coverage(ctx.services["scenes"], trace, e2e_endings=args.e2e)
        if args.json:
            print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
        else:
            print(f"结局总数: {len(report.endings)} | 有来源: {len(report.covered)} | 缺来源: {len(report.missing)}")
            for scene_id in report.endings:
                src = "+".join(report.sources.get(scene_id) or []) or "—"
                mark = "✓" if report.sources.get(scene_id) else "✗"
                print(f"  {mark} {scene_id}  [{src}]")
            if report.missing:
                print(
                    f"[coverage] ✗ 以下结局没有任何来源（traverse 走不到、也未声明 --e2e）: "
                    f"{', '.join(report.missing)}",
                    file=sys.stderr,
                )
        return 0 if report.ok else 1
    finally:
        ctx.dispose()


def _root_is_example(root) -> bool:
    return Path(root).resolve() == engine_root().resolve()


def _cmd_ai_generate(args) -> int:
    """A1：PackSpec → provider → 扫描/六门禁 → 合并（坏包不落盘）。"""
    from .ai.generate import run_generate

    if _root_is_example(args.root):
        print("[ai] 请用 --root 指定工程目录（避免写进引擎安装包示例）", file=sys.stderr)
        return 1
    try:
        return run_generate(args)
    except ValueError as exc:
        print(f"[ai] {exc}", file=sys.stderr)
        return 1


def _cmd_ai_test(args) -> int:
    """A3：从场景图生成每个结局的最短路径脚本骨架（交 dse test 执行）。"""
    from .ai.tooling import build_scripts

    try:
        scripts = build_scripts(args.root)
    except Exception as exc:  # noqa: BLE001 — 装配失败即结论
        print(f"[ai] 生成脚本失败: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    if not scripts:
        print("[ai] 没有可生成脚本的结局（先跑 dse check / traverse）")
        return 0
    commands: list[str] = []
    for ending, item in scripts.items():
        print(f"[{ending}] script={item['script'] or '—'}")
        if item["note"]:
            print(f"    {item['note']}")
        elif item["command"]:
            print(f"    {item['command']}")
            commands.append(item["command"])
    if args.out:
        path = Path(args.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# dse ai test 生成的回归脚本\n" + "\n".join(commands) + "\n", encoding="utf-8")
        print(f"已写入 {path}（{len(commands)} 条命令）")
    return 0


def _cmd_ai_i18n(args) -> int:
    """A3：增量翻译（保留已译值，AI 只补译值；stub 保证断网可跑）。"""
    from .ai.provider import ProviderError, get_provider
    from .ai.tooling import run_i18n

    if _root_is_example(args.root):
        print("[ai] 请用 --root 指定工程目录（避免写进引擎安装包示例）", file=sys.stderr)
        return 1
    spec = {
        "id": "i18n", "name": "i18n", "seed": 0, "state": {}, "endings": [],
        "requires": {"modes": ["normal"], "plugins": []},
    }
    try:
        provider = get_provider(spec, args.provider)
        return run_i18n(args.root, args.locale, provider, dry_run=args.dry_run)
    except ProviderError as exc:
        print(f"[ai] provider 失败: {exc}", file=sys.stderr)
        return 1


def _cmd_serve(args) -> int:
    """P7：HTTP API + SSE Web 宿主（标准库，零新增依赖）。"""
    from .host.api import serve

    serve(args.root, args.host, args.port)
    return 0


def _cmd_explain(args) -> int:
    """把门禁报错翻成人话 + 修复建议（只读，不依赖 provider）。"""
    from .ai.explain import collect

    items = collect(args.root)
    if not items:
        print("[explain] 没有发现问题：check / traverse / coverage 均通过。")
        return 0
    print(f"[explain] 发现 {len(items)} 个问题：")
    for i, item in enumerate(items, 1):
        print(f"{i}. [{item['where']}] {item['message']}")
        print(f"   人话：{item['meaning']}")
        print(f"   建议：{item['fix']}")
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="dse",
        description="字典场景引擎 CLI —— 场景即字典，能力即插件",
    )
    parser.add_argument("--version", action="version", version=f"dse-core {__version__}")
    parser.add_argument(
        "--allow-external-packs", action="store_true",
        help="放行内容包/存档目录越出工程目录（显式逃生口，缺省拒绝；亦可设 DSE_ALLOW_EXTERNAL_PACKS=1）",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_play = sub.add_parser("play", help="开始游戏")
    p_play.add_argument("--root", default=None, help="工程根目录（含 dse.yml）；缺省：当前目录有则用，否则用包内示例")
    p_play.add_argument("--entry", help="覆盖入口场景 ID")
    p_play.add_argument("--input", help='脚本输入序列，逗号分隔（如 "1,1,a,a"），用尽自动退出')
    p_play.add_argument("--banner", action="store_true", help="打印启动横幅")
    p_play.set_defaults(func=_cmd_play)

    for name, help_text, func in (
        ("scenes", "列出全部场景", _cmd_scenes),
        ("info", "工程体检（结局/悬空/不可达）", _cmd_info),
        ("check", "校验内容（Schema/悬空），有问题退出码 1", _cmd_check),
        ("packs", "列出内容包（manifest）", _cmd_packs),
        ("saves", "列出存档位（离线，不启动引擎）", _cmd_saves),
        ("doctor", "工程体检 + 内容模式 vs 已装插件交叉核对", _cmd_doctor),
    ):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--root", default=None, help="工程根目录；缺省当前目录有 dse.yml 则用，否则包内示例")
        if name == "doctor":
            p.add_argument("--live", action="store_true", help="真正装配一次并打印实时 fiber 状态")
        p.set_defaults(func=func)

    p_new = sub.add_parser("new", help="脚手架生成 YAML 内容包骨架（自动装配插件 + 校验）")
    p_new.add_argument("name", nargs="?", help="包名（小写字母开头，仅 a-z 0-9 _ -）")
    p_new.add_argument("--template", default="hub", choices=sorted(_TEMPLATES), help="结构模板（缺省 hub）")
    p_new.add_argument("--title", help="展示名（缺省同包名）")
    p_new.add_argument("--list", dest="list_templates", action="store_true", help="列出全部模板")
    p_new.add_argument("--dry-run", action="store_true", help="只显示将写入的内容，不落盘")
    p_new.add_argument("--root", default=None, help="工程根目录（必填；避免写进引擎安装包示例）")
    p_new.set_defaults(func=_cmd_new)

    p_plugin = sub.add_parser("plugin", help="插件 SDK：生成第三方插件骨架")
    plugin_sub = p_plugin.add_subparsers(dest="plugin_action", required=True)
    p_pn = plugin_sub.add_parser("new", help="生成插件模块 + 测试 + dse.yml / entry point 片段")
    p_pn.add_argument("name", help="插件名（小写字母开头，仅 a-z 0-9 _ -）")
    p_pn.add_argument("--root", required=True, help="工程根目录（必填，避免写进安装包示例）")
    p_pn.set_defaults(func=_cmd_plugin_new)

    p_graph = sub.add_parser("graph", help="导出场景图（DOT / Mermaid）")
    p_graph.add_argument("--format", choices=["dot", "mermaid"], default="mermaid", help="导出格式（缺省 mermaid）")
    p_graph.add_argument("-o", "--output", help="写入文件；缺省打印到 stdout")
    p_graph.add_argument("--root", default=None, help="工程根目录")
    p_graph.set_defaults(func=_cmd_graph)

    p_test = sub.add_parser("test", help="脚本化回归：跑输入序列并断言结果（CI 友好）")
    p_test.add_argument("--script", required=True, help='输入序列，逗号分隔（如 "1,1,a"）')
    p_test.add_argument("--expect-scene", help="断言最终场景 ID")
    p_test.add_argument("--expect", action="append", help="断言状态表达式（可多次，AST 白名单求值）")
    p_test.add_argument("--expect-exit", type=int, help="断言退出码")
    p_test.add_argument("--seed", type=int, help="覆盖加权随机种子（复现随机分支）")
    p_test.add_argument("--entry", help="覆盖入口场景 ID")
    p_test.add_argument("--root", default=None, help="工程根目录")
    p_test.set_defaults(func=_cmd_test)

    p_html = sub.add_parser("export-html", help="导出单文件 HTML 播放器（normal 模式工程）")
    p_html.add_argument("-o", "--output", help="输出文件（缺省 <工程名>.html）")
    p_html.add_argument("--title", help="页面标题（缺省取工程目录名）")
    p_html.add_argument("--ai", action="store_true",
                        help="追加可选 AI 续写面板（默认零依赖静态版；密钥运行时自填，不内嵌）")
    p_html.add_argument("--root", default=None, help="工程根目录")
    p_html.set_defaults(func=_cmd_export_html)

    p_analyze = sub.add_parser("analyze", help="消费 telemetry 埋点，输出路径分布报告")
    p_analyze.add_argument("--file", help="埋点文件名（缺省 telemetry.jsonl）")
    p_analyze.add_argument("--top", type=int, default=10, help="场景访问 Top N（缺省 10）")
    p_analyze.add_argument("--summary", action="store_true", help="追加一段 deterministic 摘要")
    p_analyze.add_argument("--root", default=None, help="工程根目录")
    p_analyze.set_defaults(func=_cmd_analyze)

    p_explain = sub.add_parser("explain", help="把 check/traverse/coverage 报错翻成人话 + 修复建议")
    p_explain.add_argument("--root", default=None, help="工程根目录")
    p_explain.set_defaults(func=_cmd_explain)

    p_serve = sub.add_parser("serve", help="HTTP API + SSE Web 宿主（P7 骨架）")
    p_serve.add_argument("--host", default="127.0.0.1", help="监听地址（缺省回环）")
    p_serve.add_argument("--port", type=int, default=8765, help="端口（缺省 8765）")
    p_serve.add_argument("--root", default=None, help="工程根目录")
    p_serve.set_defaults(func=_cmd_serve)

    p_inspect = sub.add_parser("inspect", help="输出实时 fiber 快照（--json 机读）")
    p_inspect.add_argument("--json", action="store_true", help="输出 JSON")
    p_inspect.add_argument("--root", default=None, help="工程根目录")
    p_inspect.set_defaults(func=_cmd_inspect)

    p_ai = sub.add_parser("ai", help="AI 工具链：generate / test / i18n")
    ai_sub = p_ai.add_subparsers(dest="ai_action", required=True)

    p_gen = ai_sub.add_parser("generate", help="PackSpec → 扫描/六门禁 → 合并（坏包不落盘）")
    p_gen.add_argument("spec", help="PackSpec YAML 路径")
    p_gen.add_argument("--root", default=None, help="工程根目录（必填）")
    p_gen.add_argument("--out", help="输出路径（相对工程根；缺省 content/<id>.yml）")
    p_gen.add_argument("--provider", choices=["auto", "stub", "openai", "local"], default=None,
                       help="provider（缺省读 DSE_AI_PROVIDER / auto）")
    p_gen.add_argument("--seed", type=int, help="覆盖 spec 里的 seed")
    p_gen.add_argument("--dry-run", action="store_true", help="只打印生成物，不落盘")
    p_gen.add_argument("--force", action="store_true", help="门禁失败时也只写 .drafts/<id>.draft.yml")
    p_gen.set_defaults(func=_cmd_ai_generate)

    p_aitest = ai_sub.add_parser("test", help="从场景图生成每个结局的 dse test 脚本骨架")
    p_aitest.add_argument("--root", default=None, help="工程根目录")
    p_aitest.add_argument("--out", help="把生成的命令写入文件")
    p_aitest.set_defaults(func=_cmd_ai_test)

    p_aii18n = ai_sub.add_parser("i18n", help="增量翻译（保留已译值，AI 只补译值）")
    p_aii18n.add_argument("--locale", default="en-US", help="目标语言（缺省 en-US）")
    p_aii18n.add_argument("--root", default=None, help="工程根目录")
    p_aii18n.add_argument("--provider", choices=["auto", "stub", "openai", "local"], default=None)
    p_aii18n.add_argument("--dry-run", action="store_true", help="只打印结果，不写 i18n/<locale>.yml")
    p_aii18n.set_defaults(func=_cmd_ai_i18n)

    p_i18n = sub.add_parser("i18n-extract", help="提取场景文本生成待翻译表（增量合并保留已译值）")
    p_i18n.add_argument("--locale", default="en-US", help="目标语言（缺省 en-US）")
    p_i18n.add_argument("--root", default=None, help="工程根目录")
    p_i18n.set_defaults(func=_cmd_i18n_extract)

    p_traverse = sub.add_parser(
        "traverse", help="状态遍历：从 entry 真实驱动引擎走遍全图（CI 友好）"
    )
    p_traverse.add_argument("--entry", help="覆盖入口场景 ID")
    p_traverse.add_argument("--json", action="store_true", help="输出结构化结果（管道消费）")
    p_traverse.add_argument("--seed", type=int, help="固定加权随机种子（结果可复现）")
    p_traverse.add_argument("--max-steps", type=int, default=500, help="单路径步数上限（缺省 500）")
    p_traverse.add_argument("--max-revisit", type=int, default=3,
                            help="同一场景在一条路径上的最大重进次数（缺省 3，供 @loop 内容）")
    p_traverse.add_argument("--root", default=None, help="工程根目录")
    p_traverse.set_defaults(func=_cmd_traverse)

    p_cover = sub.add_parser(
        "coverage", help="结局覆盖门：每个结局须有 traverse(T) 或 e2e(E) 来源，双缺退出码 1"
    )
    p_cover.add_argument("--entry", help="覆盖入口场景 ID")
    p_cover.add_argument("--e2e", action="append", metavar="SCENE",
                         help="声明某个结局已由 e2e 用例覆盖（可多次）")
    p_cover.add_argument("--json", action="store_true", help="输出结构化结果")
    p_cover.add_argument("--seed", type=int, help="固定加权随机种子")
    p_cover.add_argument("--root", default=None, help="工程根目录")
    p_cover.set_defaults(func=_cmd_coverage)

    args = parser.parse_args(argv)
    args.root = _resolve_root(args.root)
    if args.allow_external_packs:
        os.environ["DSE_ALLOW_EXTERNAL_PACKS"] = "1"
    try:
        return args.func(args)
    except (FileNotFoundError, ValueError, KeyError) as exc:
        print(f"[dse] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
