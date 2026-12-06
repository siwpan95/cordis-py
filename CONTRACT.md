# cordis-py 内核契约（P1 冻结草案）

> 目的：把现在住在 `dse_core/runtime.py` 里的「插件运行时」从**引擎内部件**升格为**平台契约**。
> AI 插件（ROADMAP A 线）与端侧宿主（S 线）都将是这份契约的消费者。
> 本文件是**契约草案**，P1 抽包时逐条冻结；`〔已实现〕` = 当前代码即如此，
> `〔待冻结〕` = 语义已定但 P1 抽包时需显式写进公开 API 文档。

## 0. 内核 / 应用层边界

| 层 | 归属 | 内容 |
|---|---|---|
| 内核（可独立发布为 `cordis-py` 包） | `runtime.py` | `Service` / `Context` / fiber 状态机 / effect / isolate / config_schema / 事件总线五模式 |
| 内容应用（留在 `dse_core`） | 其余全部 | 场景字典 / 模式注册 / 引擎主循环 / 15 插件 / loader / schema / graph / traverse / coverage / CLI |

判定准则：**不依赖任何 dse 概念即可独立运行**的部分属于内核。内核包单独安装后，
不加载任何内容包也能起停一个只含两个插件的应用（P1 验收门）。

## 1. 公开签名（P1 冻结范围）

### Service（插件基类）〔已实现〕

```python
class Service:
    name: str = ""                      # 服务名，必填，唯一
    inject: tuple[str, ...] = ()        # 静态依赖的服务名（拓扑排序依据）
    config_schema: dict = {}            # {"required": [...], "properties": {k: {...}}}

    def __init__(self, ctx: Context, config: dict | None) -> None: ...
    def setup(self) -> None: ...        # 依赖就绪后调用一次
    def dispose(self) -> None: ...      # 逆序清理；disposer 栈由 Context 统一回滚

    def effect(self, fn) -> object: ... # 立即执行 fn；其返回的 callable 入 disposer 栈（逆序回滚）
    def on(self, event: str, handler) -> callable: ...  # ctx.on(..., owner=self)，随 dispose 自动摘除
```

### Context（服务容器 + 事件总线）〔已实现〕

```python
class Context:
    def __init__(self, root: str | Path, quiet: bool = True) -> None: ...
    def plugin(self, cls: type[Service], config: dict | None = None) -> Context: ...  # 声明阶段
    def start(self) -> Context: ...     # 拓扑排序 → 依次 setup；循环/未知依赖响亮报错
    def dispose(self) -> None: ...      # 插件逆序 dispose → 子域递归卸载 → 无 owner 监听器回收 → 根域总线归零
    def inspect(self) -> list[dict]: ...  # fiber 快照；根域递归聚合子域，条目带 realm 深度

    def isolate(self, *service_names: str) -> Context: ...  # 隔离子域；共享事件总线，隔离名单内服务不向上穿透
    def on(self, event: str, handler, owner: Service | None = None) -> callable: ...
    def emit(self, event: str, *args) -> None: ...      # 观察，无返回值
    def parallel(self, event: str, *args) -> list: ...  # 容错扇出，单个失败 warn 后继续
    def serial(self, event: str, *args) -> list: ...    # 串行链，遇错中断上抛
    def bail(self, event: str, *args): ...             # 逆注册序，首个非 None/False 返回即停
    def pipeline(self, event: str, value, *args): ...   # 顺序变换（waterfall），返回值链
    def dispatch_command(self, line: str, choices: list): ...  # 逆注册序拦截，None = 放行

    # 便捷服务访问：ctx.state / ctx.io / ctx.engine → _resolve_service(name)，未知抛 AttributeError
```

内部实现细节（`_resolve_service` / `_has_service` / `_bus` / `_children` / `_own_listeners` /
`_validate_config`）**不属于公开契约**，但 P1 抽包时其语义须由公开行为钉住。

## 2. 事件五模式（语义）〔已实现〕

| 模式 | 顺序 | 失败语义 | 返回 | 典型用途 |
|---|---|---|---|---|
| `emit` | 注册序 | 监听器异常上抛 | 无 | `scene/enter` 等观察点 |
| `parallel` | 注册序 | 单个失败 warn 后继续 | `list` | 容错广播 |
| `serial` | 注册序 | 遇错立即上抛 | `list` | 中间件链 |
| `bail` | **逆注册序** | 异常上抛 | 首个非 `None`/`False` | `scene/mode` 能力插件接管 |
| `pipeline` | 注册序 | 异常上抛 | 变换后的 value | `text/render` 文本装饰 |

`dispatch_command` 与 `bail` 同为逆注册序，但 `None` 表示放行（不接管）。

## 3. fiber 状态机〔已实现〕

```
PENDING → LOADING → ACTIVE
              └→ FAILED（setup 异常，error 记入 inspect 快照）
ACTIVE → UNLOADING → DISPOSED（dispose 时，逆序）
```

- 同名插件在同一 Context 内唯一；重复 `plugin()` 后者覆盖声明（P1 待显式冻结）。
- `inspect()` 是**诊断快照**，不是控制面；不得据此修改 fiber 状态。

## 4. effect / dispose 契约〔已实现〕

- 任何插件自行创建、运行时不自行回收的资源（监听器、定时器、外部连接、provider 适配器），
  一律包进 `self.effect(fn)`：fn 返回的 callable 被登记为 disposer。
- dispose 时 disposer **逆序**回滚；单个失败 warn 后继续，不阻断其余清理。
- 经 `self.on()` 注册的监听器随插件 dispose 自动摘除；经 `ctx.on()` 无 owner 注册的监听器
  随**所属 Context** dispose 按域回收（子域 dispose 不动共享总线）。
- 隔离子域随父域 dispose **递归卸载**（逆注册序），退场后从父域登记表移除。
- dispose 幂等，可安全重复调用。

## 5. isolate 契约〔已实现〕

- `ctx.isolate(*names)` 创建子 Context：共享事件总线，列出名字的服务在子域独立注册；
  未列出的沿父链解析，隔离名单内的服务**不向上穿透**（未注册抛 `AttributeError`）。
- `_children` 按层级登记（子域登记在直接父域上），`inspect()` 递归聚合并为子域条目标 `realm`
  深度：直接子域 1、孙域 2……
- 服务隔离、事件全局共享——多会话并存时若要事件也隔离，需显式另建根 Context（P7 端侧骨架的边界）。

## 6. config_schema 契约〔已实现〕〔待冻结〕

JSON Schema 最小实用子集，零依赖：

- `required: [key, ...]`：缺键报错；
- `properties: {key: {"type": "str|int|float|bool|list|dict", "enum": [...], "default": ...}}`：
  缺省默认值、型错报错、枚举越界报错。
- P2 目标：15 个内置插件全部补齐 config_schema，让 `dse doctor` 能在 `ctx.start()` 前静态发现拼写错误。

## 7. 上游锁定 rc13 与有意差异〔待冻结〕

> **上游口径已锁定**：Cordis **4.0.0-rc.13**（全哥 2026-12-07 拍板）。
> 对齐矩阵按 rc13 逐条给「已对齐 / 不适用 / 有意差异 + 理由」结论；
> 完整差距与三套 Python 运行时形态映射见 [P1-GAP.md](P1-GAP.md) §2。

- rc13 的注册入口是 `ctx.use()`（`ctx.plugin()` 标 deprecated）、组件有
  Function / Constructor / Object 三形态、`Config` 用 StandardSchemaV1、
  事件第五模式叫 `waterfall`、effect 支持异步且 `dispose()` 返回 `Promise<void>`。
  本仓保留 `plugin()` 方法式 + `Service` 子类子集 + `pipeline` 命名 + 同步语义，
  逐条记为「有意差异」并附映射说明，**不追** API 逐字一致。
- rc14 把官方服务迁入 `std:` 命名空间、关联名分隔符由 `.` 改为 `:`；
  **不在锁定范围**，本仓不采纳（有需要时另立版本决策，不在 P1 内）。
- 上游 `tools.register()` / `llm.registerAdapter()` 纳入 effect 自动清理的契约，
  对应到本仓即 P6 AI provider 注册必须走 `self.effect`（P6 落地时回扣本条）。

## 8. 兼容承诺

- 0.x 内 `from dse_core.runtime import Context, Service` 与 `from dse_core import ...` 不回退；
  抽包后 `dse_core.runtime` 保留兼容 shim **至少一个大版本**。
- 15 个 CLI 子命令语义不回退；破坏性变更只放 1.0 且附迁移脚本。
- `dse.yml` 现有工程不改一行仍能启动（P4 验收门）。

## 附录 A：PackSpec 最小字段集（P3 A1 起点，先定数据契约）

离线 AI 生成内容包（`dse ai generate`）的中间表示，只描述**要什么**，不描述怎么走：

```yaml
spec:
  id: my-pack                 # 包名（与 dse.yml 的 packs 项一致）
  name: 我的故事                # 展示名
  targetScenes: 20            # 目标场景数（软约束，门禁按实际结构校验）
  tone: warm-dark             # 语气标签（自由文本，供 prompt 消费）
  state:                      # 状态字段与初始值
    hp: { initial: 20, bounds: [0, 100] }
  endings:                    # 结局约束：id + 可达意图；实际可达由 traverse/coverage 判定
    - { id: end-hero, intent: 击败狼后留在林间 }
  requires:                   # 模式 / 插件声明，与 dse.yml 交叉核对
    modes: [normal, battle]
    plugins: [combat]
seed: 42                      # 同一 spec + seed 生成结构可复现
```

**信任边界**：生成物先写 `.draft.yml`，强制过 `validate_pack → validate_scenes → find_dangling →
dse check → dse traverse → dse coverage` 全门才允许合并；`--force` 也只写 draft。
产物做 AST 白名单扫描，不得含 `import` / 函数调用 / 下划线属性 / 越界路径。
AI 只产文本与静态 YAML 边，**不产运行时 `goto` 决策**。
