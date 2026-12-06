"""条件表达式 AST 白名单求值器。

Node 版用 ``new Function`` 求值条件表达式（非沙箱：内容包即可执行代码）。
Python 版内容包是**数据**，表达式统一走本模块 —— 只允许
比较 / 布尔 / 算术 / 字面量 / 下标 / 属性读取，禁调用、禁下划线名称与属性。

表达式语法为 Python 子集::

    'hp >= 10 and gold > 0'        'items.sword >= 1'  或  'items["sword"] >= 1'
    'not flags.door_locked'

命名空间约定：状态顶层键作为局部名，嵌套 dict 递归转 SimpleNamespace，
因此 ``items.sword`` 这类点路径写法与 Node 版内容保持一致。
求值失败（语法错误/不安全/运行期异常）抛异常，由调用方兜底为 False。

资源上限（P0 加固，盘点 B3）：节点数 / 嵌套深度 / 整数字面量位长 /
幂运算指数与结果位长封顶（``9**9**9`` 类写法被拒而不是卡死主循环）；
属性访问仅限状态命名空间对象（``'x'.upper`` 这类字面量取属性被拒，
防止方法对象被 bool() 判真导致条件恒真）。
"""

from __future__ import annotations

import ast


class UnsafeExpression(ValueError):
    """表达式包含白名单外的语法，或超出资源上限。"""


# ------------------------------------------------------------ 资源上限（P0 加固）
# 设计动机（盘点 B3）：表达式求值发生在引擎主循环里，内容包是不可信输入。
# 没有上限时，`9**9**9` 这类写法会在求值瞬间吃满 CPU/内存（自伤式卡死），
# `'x'.upper` 这类写法会把方法对象当条件值（bool() 恒真，条件形同虚设）。

_MAX_NODES = 300            # 单条表达式 AST 节点数上限
_MAX_DEPTH = 18             # AST 嵌套深度上限
_MAX_LITERAL_BITS = 63      # 整数字面量位长上限（abs < 2**63，bool 除外）
_MAX_EXPONENT = 256         # 整数幂的指数字面量上限
_MAX_POW_RESULT_BITS = 4096  # 整数幂运算结果的位长上限

_ALLOWED_NODES = (
    ast.Expression,
    ast.BoolOp, ast.And, ast.Or,
    ast.UnaryOp, ast.Not, ast.USub, ast.UAdd,
    ast.BinOp, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow,
    ast.Compare, ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE,
    ast.In, ast.NotIn, ast.Is, ast.IsNot,
    ast.Name, ast.Load,
    ast.Constant,
    ast.Attribute,
    ast.Subscript, ast.Slice,
    ast.List, ast.Tuple, ast.Dict, ast.Set,
    ast.IfExp,
)


class _Namespace:
    """只读视图：同时支持点路径（items.sword）与下标（items['sword']）访问。"""

    __slots__ = ("_data",)

    def __init__(self, data: dict):
        self._data = data

    def __getattr__(self, name: str):
        try:
            return _wrap(self._data[name])
        except KeyError:
            raise AttributeError(name) from None

    def __getitem__(self, key):
        return _wrap(self._data[key])

    def __contains__(self, key) -> bool:
        return key in self._data


def _wrap(value):
    if isinstance(value, dict):
        return _Namespace(value)
    if isinstance(value, list):
        return [_wrap(v) for v in value]
    return value


def build_namespace(data):
    """嵌套 dict -> _Namespace（供 items.sword / items['sword'] 两种写法）。"""
    return _wrap(data)


def _safe_pow(base, exponent):
    """``**`` 的受控实现：指数与结果位长封顶，挡 `9**9**9` 类自伤。

    通过 AST 改写注入（白名单先拦用户的 Call，再由本模块把 Pow 节点改写为
    对本函数的调用），用户表达式里出现 ``_safe_pow`` 一词会被下划线规则拒绝。
    """
    if isinstance(base, int) and isinstance(exponent, int):
        if abs(exponent) > _MAX_EXPONENT:
            raise UnsafeExpression(f"整数幂指数过大（上限 {_MAX_EXPONENT}）: {exponent}")
        result = base ** exponent
        if result.bit_length() > _MAX_POW_RESULT_BITS:
            raise UnsafeExpression("整数运算结果过大（位长超上限），已拒绝求值")
        return result
    try:
        result = base ** exponent  # 浮点幂：溢出/复数一并拒绝
    except OverflowError as exc:
        raise UnsafeExpression(f"浮点幂运算溢出: {base} ** {exponent}") from exc
    if isinstance(result, complex):
        raise UnsafeExpression("幂运算结果为复数，已拒绝求值")
    return result


def _node_depth(node) -> int:
    """递归计算 AST 嵌套深度。"""
    children = list(ast.iter_child_nodes(node))
    if not children:
        return 0
    return 1 + max(_node_depth(c) for c in children)


def _attribute_base_ok(node) -> bool:
    """属性访问的宿主必须是「命名空间链」：Name / Attribute / Subscript
    层层剥到根必须是 Name。拒绝常量与容器字面量上的属性访问
    （``'x'.upper`` 返回方法对象，被 bool() 判真会让条件恒真）。"""
    while isinstance(node, (ast.Attribute, ast.Subscript)):
        node = node.value
    return isinstance(node, ast.Name)


def _check(tree: ast.Expression) -> None:
    nodes = list(ast.walk(tree))
    if len(nodes) > _MAX_NODES:
        raise UnsafeExpression(f"表达式节点数超上限（{len(nodes)} > {_MAX_NODES}）")
    depth = _node_depth(tree)
    if depth > _MAX_DEPTH:
        raise UnsafeExpression(f"表达式嵌套深度超上限（{depth} > {_MAX_DEPTH}）")
    for node in nodes:
        if not isinstance(node, _ALLOWED_NODES):
            raise UnsafeExpression(f"不允许的语法: {type(node).__name__}")
        if isinstance(node, ast.Name) and node.id.startswith("_"):
            raise UnsafeExpression(f"不允许的名称: {node.id}")
        if isinstance(node, ast.Attribute):
            if node.attr.startswith("_"):
                raise UnsafeExpression(f"不允许的属性: {node.attr}")
            if not _attribute_base_ok(node):
                raise UnsafeExpression("属性访问仅限状态命名空间对象（不允许对字面量取属性）")
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, int)
            and not isinstance(node.value, bool)
            and node.value.bit_length() > _MAX_LITERAL_BITS
        ):
            raise UnsafeExpression(f"整数字面量过大（位长 > {_MAX_LITERAL_BITS}）")


def _rewrite_pow(tree: ast.Expression) -> None:
    """把全部 Pow 节点改写为对 ``_safe_pow`` 的调用（在白名单校验之后执行，
    因此改写产生的 Call 节点不会破坏白名单口径）。"""
    class _Guard(ast.NodeTransformer):
        def visit_BinOp(self, node: ast.BinOp):
            self.generic_visit(node)
            if isinstance(node.op, ast.Pow):
                return ast.copy_location(
                    ast.Call(
                        func=ast.Name(id="_safe_pow", ctx=ast.Load()),
                        args=[node.left, node.right],
                        keywords=[],
                    ),
                    node,
                )
            return node

    _Guard().visit(tree)
    ast.fix_missing_locations(tree)


def evaluate(expr, scope: dict):
    """求值表达式。scope 的键成为局部名（值经 build_namespace 转换）。

    任何失败都抛异常：UnsafeExpression / SyntaxError / NameError / ...
    """
    tree = ast.parse(str(expr), mode="eval")
    _check(tree)
    _rewrite_pow(tree)
    namespace = {}
    for key, value in scope.items():
        if isinstance(key, str) and not key.startswith("_"):
            namespace[key] = build_namespace(value)
    return eval(  # noqa: S307 — 输入已过 AST 白名单，builtins 已清空，幂运算已封顶
        compile(tree, "<dse-condition>", "eval"),
        {"__builtins__": {}, "_safe_pow": _safe_pow},
        namespace,
    )
