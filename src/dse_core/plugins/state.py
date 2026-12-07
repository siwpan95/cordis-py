"""玩家状态服务：属性 / 背包 / 标志位 + 效果执行 + 条件求值。

移植自 dse-core(Node) plugins/state.js。

效果语义（一个普通 dict）::

    {hp: -5}               数值   → 加减（仅当原值也是数值）
    {'name': '勇者'}        字符串 → 赋值
    {'flags.metKing': True} 点路径 → 深层赋值
    {'items.sword': +1}    点路径 + 数值 → 深层计数

条件语义：字符串表达式，AST 白名单求值（safety.py），异常兜底为 False。
注意 Python 的 bool 是 int 的子类，布尔值按「赋值」处理（与 Node 的
typeof 判别一致），不当成数值加减。
"""

from __future__ import annotations

import copy
import re

from ..runtime import Service
from ..safety import evaluate

_UNSAFE_KEYS = {"__proto__", "constructor", "prototype"}
_INTERP_RE = re.compile(r"\{([\w.]+)\}")


def _has_unsafe_key(path) -> bool:
    return any(key in _UNSAFE_KEYS for key in str(path).split("."))


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class StateService(Service):
    """玩家状态服务（ctx.state）。"""

    name = "state"
    inject = ()
    config_schema = {
        "properties": {
            "initial": {"type": "dict"},    # 初始状态（内容用到的顶层字段须在此预声明）
            "bounds": {"type": "dict"},     # 数值护栏 {path: {min/max}}
            "fatal": {"type": "list"},      # 失败分支 [{when, goto}]
            "loopKeep": {"type": "list"},   # @loop 跨轮保留的状态路径
        }
    }

    def __init__(self, ctx, config):
        super().__init__(ctx, config)
        self.data = copy.deepcopy(self.config.get("initial") or {})
        # 0.7.0：声明式数值护栏（state.bounds）与失败分支（state.fatal）。
        # bounds 值可为 {min, max}；max 允许写另一字段的点路径（如 maxHp）。
        # 简写 bounds: {trust: 100} 等价于 {trust: {max: 100}}。
        raw_bounds = self.config.get("bounds") or {}
        self.bounds = {
            str(k): (v if isinstance(v, dict) else {"max": v})
            for k, v in (raw_bounds.items() if isinstance(raw_bounds, dict) else [])
        }
        fatal = self.config.get("fatal") or []
        self.fatal = [r for r in fatal if isinstance(r, dict)] if isinstance(fatal, list) else []

    # ------------------------------------------------------------ 读写

    def get(self, path):
        """读取点路径，如 'items.sword'；缺失或危险路径返回 None。"""
        if _has_unsafe_key(path):
            return None
        obj = self.data
        for key in str(path).split("."):
            if not isinstance(obj, dict) or key not in obj:
                return None
            obj = obj[key]
        return obj

    def set(self, path, value) -> bool:
        """写入点路径（自动创建中间对象）；危险路径被拒绝并返回 False。"""
        if _has_unsafe_key(path):
            self.ctx.warn("state", f"拒绝写入危险路径（原型污染防护）: {path}")
            return False
        keys = str(path).split(".")
        obj = self.data
        for key in keys[:-1]:
            child = obj.get(key)
            if not isinstance(child, dict):
                child = {}
                obj[key] = child
            obj = child
        obj[keys[-1]] = value
        return True

    # ------------------------------------------------------------ 数值护栏（0.7.0）

    def _clamp_value(self, path: str, value):
        """把单个数值钳进 [min, max]；非数值 / 无声明原样返回。

        max 支持引用另一字段的点路径（``max: maxHp``）—— 让「当前 HP 不得超过
        最大 HP」这类上限随装备/升级自动跟随，而不是写死常量。
        """
        spec = self.bounds.get(path)
        if not isinstance(spec, dict) or not _is_number(value):
            return value
        low, high = spec.get("min"), spec.get("max")
        if isinstance(high, str):
            ref = self.get(high)
            high = ref if _is_number(ref) else None
        if _is_number(low):
            value = max(value, low)
        if _is_number(high):
            value = min(value, high)
        return value

    def clamp_all(self) -> list[dict]:
        """对所有声明了 bounds 的路径钳制一次，返回变更记录并广播事件。

        由 apply() / restore() / reset() 自动调用：内容作者只需在 dse.yml 声明
        ``state.bounds``，不必在每个 onEnter / do 里手写 min/max。
        事件 ``state/clamped(path, from, to)`` 供宿主做「资源见底」提示。
        """
        changes: list[dict] = []
        for path in self.bounds:
            current = self.get(path)
            if not _is_number(current):
                continue
            clamped = self._clamp_value(path, current)
            if clamped != current:
                self.set(path, clamped)
                self.ctx.emit("state/clamped", path, current, clamped)
                changes.append({"path": path, "from": current, "to": clamped})
        return changes

    def fatal_target(self) -> str | None:
        """按声明顺序返回第一个满足的失败分支目标；无配置或未命中返回 None。

        ``state.fatal`` 形如 ``[{when: 'hp <= 0', goto: end-dead}, ...]``。
        条件走 safety.py 的 AST 白名单（与场景 if 同源），异常兜底 False。
        引擎在 onEnter 结算后检查，命中即正规流转；目标场景自身不重复触发。
        """
        for rule in self.fatal:
            when, target = rule.get("when"), rule.get("goto")
            if when and target and self.check(when):
                return str(target)
        return None

    # ------------------------------------------------------------ 效果与条件

    def apply(self, effects) -> list[dict]:
        """执行一个效果对象，返回变更记录 [{path, from, to}]。

        P8：特殊键 ``emit`` —— 值（字符串或字符串数组）作为事件名广播，
        不写入状态。这是「事件即外部函数」桥：内容包在安全模型内
        （不调用任何代码）通知宿主插件做事，宿主插件经 ctx.on 接管。
        """
        changes: list[dict] = []
        if not effects:
            return changes
        for path, value in effects.items():
            if path == "emit":
                events = value if isinstance(value, list) else [value]
                for evt in events:
                    self.ctx.emit(str(evt))
                    changes.append({"path": "emit", "from": None, "to": str(evt)})
                continue
            current = self.get(path)
            if _is_number(value) and _is_number(current):
                to = current + value
            elif _is_number(value) and current is None:
                to = value
            else:
                to = value
            if not self.set(path, to):
                continue  # 被原型污染防护拒绝
            changes.append({"path": path, "from": current, "to": to})
        # 0.7.0：统一钳制。把被钳的路径在原变更记录里的 to 改成钳制后值，
        # 避免日志 / choice-made 事件里出现「先记 -38 再记 0」的假中间态。
        clamped = self.clamp_all()
        if clamped:
            touched = {c["path"] for c in changes}
            by_path = {c["path"]: c["to"] for c in clamped}
            for change in changes:
                if change["path"] in by_path:
                    change["to"] = by_path[change["path"]]
            changes.extend(c for c in clamped if c["path"] not in touched)
        return changes

    def check(self, expr, extra: dict | None = None) -> bool:
        """求值条件表达式；无条件时恒真；异常按 False 处理并告警。"""
        if expr is None or expr == "":
            return True
        scope = dict(self.data)
        if extra:
            scope.update(extra)
        try:
            return bool(evaluate(expr, scope))
        except Exception as exc:  # noqa: BLE001 — 与 Node 版一致：异常兜底 False
            self.ctx.warn("state", f'条件求值失败 "{expr}": {exc}')
            return False

    def interpolate(self, text) -> str:
        """用状态值插值文本：'你好，{name}！'（缺失保留原样）。"""

        def replace(match: re.Match) -> str:
            value = self.get(match.group(1))
            return match.group(0) if value is None else str(value)

        return _INTERP_RE.sub(replace, str(text))

    # ------------------------------------------------------------ 重置与存档

    def reset(self, keep: list[str] | None = None) -> None:
        """重置状态为 initial 快照。

        keep：点路径前缀数组。重置后旧状态中命中前缀的子树被回填（递归合并），
        用于时间循环的「知识跨轮保留」（@loop: 语义）；缺省 = 全量重置。
        """
        keep = keep or []
        old = self.data
        self.data = copy.deepcopy(self.config.get("initial") or {})
        if not keep:
            self.clamp_all()
            return
        kept: list[tuple[str, object]] = []

        def collect(obj: dict, base: str = "") -> None:
            for key, value in obj.items():
                path = f"{base}.{key}" if base else key
                if any(path == p or path.startswith(p + ".") for p in keep):
                    kept.append((path, value))
                elif isinstance(value, dict):
                    collect(value, path)

        collect(old)
        for path, value in kept:
            self.set(path, copy.deepcopy(value))
        self.clamp_all()

    def snapshot(self) -> dict:
        """深层快照（存档用）。"""
        return copy.deepcopy(self.data)

    def restore(self, data: dict) -> None:
        """从快照恢复（读档用）。旧档越界值也会被护栏拉回声明区间。"""
        self.data = copy.deepcopy(data)
        self.clamp_all()
