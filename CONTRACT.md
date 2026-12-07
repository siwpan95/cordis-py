# cordis-py 内核契约（P1 冻结 · v1）

> 目的：把「插件运行时」从**引擎内部件**升格为**平台契约**（`dse_engine`）。
> AI 回写插件（CONTRACT §9）与端侧宿主（S 线）都是这份契约的消费者。
> **状态：P1 冻结**——`〔已实现〕` = 代码与契约一致并由测试钉住；
> `〔待补〕` = 语义已定、实现留待后续阶段（如 P2 config_schema 全覆盖）。
> 上游锁定 Cordis `4.0.0-rc.13`；变更须同时更新 [CORDIS-RC13-MATRIX.md](CORDIS-RC13-MATRIX.md)。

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
    def setup(self) -> None: ...        # 依赖就绪后调用一次（同步）
    def async_setup(self) -> "Awaitable[None]": ...  # 可选；astart() 时在 setup 后 await
    def dispose(self) -> None: ...      # 同步清理；disposer 栈由 Context 统一回滚
    def adispose(self) -> "Awaitable[None]": ...     # 可选；adispose() 时 await（异步清理）

    def effect(self, fn, label: str = "anonymous") -> object:
        """立即执行 fn；fn 返回：
        - callable → 同步 disposer，入栈逆序回滚；
        - awaitable → 异步 disposer，adispose() 时 await（同步 dispose 最佳努力排空）。
        返回值照旧透传给调用方；label 用于 get_effects() 诊断。
        """
    def get_effects(self) -> list[dict]: ...  # [{"label", "children"}] 诊断视图
    def on(self, event: str, handler) -> callable: ...  # ctx.on(..., owner=self)，随 dispose 自动摘除
```

### Context（服务容器 + 事件总线）〔已实现〕

```python
class Context:
    def __init__(self, root: str | Path, quiet: bool = True) -> None: ...
    def use(self, cls: type[Service], config: dict | None = None) -> Context: ...   # rc13 首选入口（P1 引入）
    def plugin(self, cls: type[Service], config: dict | None = None) -> Context: ...  # 兼容别名（deprecated）
    def start(self) -> Context: ...     # 拓扑排序 → 依次 setup；循环/未知依赖响亮报错
    async def astart(self) -> Context: ...   # start() 后按序 await 各插件 async_setup（P1 引入）
    def dispose(self) -> None: ...      # 同步 dispose；异步 disposer 最佳努力排空（无事件循环时 asyncio.run）
    async def adispose(self) -> None: ...    # 可等待完整清理：异步 disposer / adispose 全部 await（P1 引入）
    def inspect(self) -> list[dict]: ...  # fiber 快照；根域递归聚合子域，条目带 realm 深度
    def fiber(self, name: str) -> "Fiber": ...        # fiber 控制面视图（P1 引入）
    def dispose_fiber(self, name: str) -> None: ...   # 单实例提前终止（P1 引入）

    def isolate(self, *service_names: str, events: bool = False) -> Context: ...
        # 隔离子域；默认共享事件总线，events=True 时独立命名空间（嵌套继承最近隔离祖先）；
        # 隔离名单内服务不向上穿透
    def on(self, event: str, handler, owner: Service | None = None) -> callable: ...
    def once(self, event: str, handler, owner: Service | None = None) -> callable: ...  # P1 引入
    def emit(self, event: str, *args) -> None: ...      # 观察，无返回值
    def parallel(self, event: str, *args) -> list: ...  # 容错扇出，单个失败 warn 后继续
    def serial(self, event: str, *args) -> list: ...    # 串行链，遇错中断上抛
    def bail(self, event: str, *args): ...             # 逆注册序，首个非 None/False 返回即停
    def pipeline(self, event: str, value, *args): ...   # 顺序变换（返回值链）
    def waterfall(self, event: str, value, *args): ...  # pipeline 的 rc13 别名（P1 引入）
    def dispatch_command(self, line: str, choices: list): ...  # 逆注册序拦截，None = 放行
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
| `waterfall` | 注册序 | 异常上抛 | 变换后的 value | `pipeline` 的 rc13 别名（P1 引入） |

`dispatch_command` 与 `bail` 同为逆注册序，但 `None` 表示放行（不接管）。
`parallel` / `serial` 保持**同步**返回（与 rc13 的 Promise 语义不同，见 CORDIS-RC13-MATRIX #13）。

## 3. fiber 状态机〔已实现〕

```
PENDING → LOADING → ACTIVE
              └→ FAILED（setup 异常，error 记入 inspect 快照）
ACTIVE → UNLOADING → DISPOSED（dispose 时，逆序）
```

- 同名插件在同一 Context 内唯一；重复声明时后者覆盖（P1 起在 `start()` 前显式校验并报错，不再静默覆盖）。
- `inspect()` 是**诊断快照**，不是控制面；控制走 `ctx.fiber(name)`。

### Fiber 控制面（P1 引入，对齐 rc13）

```python
fiber = ctx.fiber("state")      # 视图，不复制状态；未注册抛 AttributeError
fiber.state                     # PENDING / LOADING / ACTIVE / FAILED / UNLOADING / DISPOSED
fiber.config                    # 当前生效配置（副本）
await fiber.await_()            # 等到 ACTIVE / FAILED / DISPOSED（rc13 的 await()；await 是关键字故加下划线）
await fiber.update(config)      # 校验 → 卸载旧实例 → 以新配置重建 → ACTIVE（不级联依赖者）
await fiber.restart()           # 同配置卸载 + 重建
await fiber.dispose()           # 只终止该实例 + 其 disposer/监听器；依赖者保持 ACTIVE 并告警
ctx.dispose_fiber("state")      # 同步版；异步 disposer 最佳努力排空
```

约束：`update` / `restart` / 单实例 `dispose` **不级联**依赖它的服务或子域（依赖者继续持旧引用，
由 `inspect()` 暴露）。

### reactive 装配（P4，可选，默认关闭）

```python
ctx = Context(root, reactive=True)
ctx.uninstall_fiber("state")     # 先级联卸载依赖者（叶 → 根），最后卸目标
ctx.reinstall_fiber("state")     # 按拓扑序恢复；被级联卸载的组件保留原配置
await ctx.areinstall_fiber(...)  # 事件循环内用异步版
```

- 默认 `reactive=False` 时 `uninstall_fiber` 与 `dispose_fiber` 完全一致，保持一次性装配的确定性；
- 不监听文件系统：`dse.yml` 变更的**整树 diff/热重挂**留 P5；单插件热更仍走 `fiber.update()`；
- `reinstall` 失败即上抛（不吞异常），已恢复的组件保持 ACTIVE，由 `inspect()` 可见。

### 入口与配置错误定位（P4）

- YAML 语法错误：`file:line:column`；
- 插件配置错误：`dse.yml:<行号>: 插件 <id> 配置错误: ...`；
- 开局入口校验（`--entry` / `engine.entry`）：入口不存在时列出相近场景；装配层 `create_engine` 不校验，
  避免把"测试占位 entry"当成错误（校验只在 `play` / CLI 实际游玩路径触发）。

## 4. effect / dispose 契约〔已实现〕

- 任何插件自行创建、运行时不自行回收的资源（监听器、定时器、外部连接、provider 适配器），
  一律包进 `self.effect(fn)`：fn 返回的 callable（或 **awaitable**，P1 起）被登记为 disposer。
- **异步 effect**：fn 返回 awaitable 时登记为异步 disposer；`adispose()` 会按逆序 **await** 它们。
  同步 `dispose()` 对异步 disposer 做最佳努力：无运行中事件循环时用 `asyncio.run` 排空；
  已在事件循环内则 warn 并跳过（由调用方改用 `await ctx.adispose()`）——不静默假装清理完成。
- dispose 时 disposer **逆序**回滚；单个失败（含异步）warn 后继续，不阻断其余清理。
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

## 6. config_schema 契约〔已实现 · 冻结〕

JSON Schema 最小实用子集，零依赖：

- `required: [key, ...]`：缺键报错；
- `properties: {key: {"type": "str|int|float|bool|list|dict", "enum": [...], "default": ...}}`：
  缺省默认值、型错报错、枚举越界报错。
- **P2 已达成**：15 个内置插件全部声明 config_schema（空 schema 也显式声明），
  类型/枚举错误在 `ctx.start()` 前响亮报错；`tests/test_plugin_sdk.py` 钉住。

## 7. 上游锁定 rc13 与有意差异〔已冻结〕

> **上游口径已锁定**：Cordis **4.0.0-rc.13**（全哥 2026-12-07 拍板）。
> 对齐矩阵按 rc13 逐条给「已对齐 / 不适用 / 有意差异 + 理由」结论；
> 完整差距与三套 Python 运行时形态映射见 [P1-GAP.md](P1-GAP.md) §2。

- rc13 的注册入口是 `ctx.use()`（`ctx.plugin()` 标 deprecated）、组件有
  Function / Constructor / Object 三形态、`Config` 用 StandardSchemaV1、
  事件第五模式叫 `waterfall`、effect 支持异步且 `dispose()` 返回 `Promise<void>`。
  **P1 采纳**：`use()` 别名、`waterfall` 别名、`once()`、异步 effect、`adispose()`、
  `fiber.await_/update/restart`、单实例 dispose。
  **保留差异**：`Service` 子类子集、`config_schema` 子集、同步事件总线（`parallel/serial` 返回 list）。
  逐条见 [CORDIS-RC13-MATRIX.md](CORDIS-RC13-MATRIX.md)，**不追** API 逐字一致。
- rc14 把官方服务迁入 `std:` 命名空间、关联名分隔符由 `.` 改为 `:`；
  **不在锁定范围**，本仓不采纳（有需要时另立版本决策，不在 P1 内）。
- 上游 `tools.register()` / `llm.registerAdapter()` 纳入 effect 自动清理的契约，
  对应到本仓即 P6 AI provider 注册必须走 `self.effect`（P6 落地时回扣本条）。

## 8. 兼容承诺

- 0.x 内 `from dse_core.runtime import Context, Service` 与 `from dse_core import ...` 不回退；
  抽包后 `dse_core.runtime` 保留兼容 shim **至少一个大版本**。
- 既有 15 个 CLI 子命令语义不回退（`plugin` 为 P2 新增）；破坏性变更只放 1.0 且附迁移脚本。
- `dse.yml` 现有工程不改一行仍能启动（P4 验收门）。

## 9. AI 回写接口（第三方插件路径，P1 实证）〔已实现〕

AI 回写的正确缝是 **`engine/command` + `state`**，不是新增 `mode`、不是改 `scene.schema.json`
（schema 随包只读，`mode` 枚举与 `additionalProperties: false` 会拒绝自定义字段）。

契约（`tests/test_ai_interface.py` 钉住）：

1. **插件加载**：`dse.yml` 写 `- id: 模块.类名`，模块随宿主工程分发（`PYTHONPATH` 可见），
   不在引擎安装包内；第三方插件继承 `Service` 并声明 `inject`。
2. **命令拦截**：`self.on("engine/command", handler)`；返回 `{"type": "noop"}` 表示已处理，
   返回 `None` 放行给后续监听器与引擎默认命令。
3. **回写**：通过 `ctx.state.set(path, value)` 写入内容作者约定的路径（如 `ai.last`）；
   引擎不解释语义。后续场景用 `{path}` 插值读取。
4. **provider**：插件自行调 OpenAI 兼容 `/v1/chat/completions`（零依赖 `urllib` 即可）；
   失败必须降级为友好提示，不崩溃、不阻塞主循环。
5. **不做**：内置 AI 插件形态、新增 mode、schema 扩展。参考实现见
   `dict-scene-engine@python` 的 `plugins/ai_gen.py`（commit `d1a538b`）。

### 运行时内置 AI 叙事（P6，`ai-narrator`）

与 §9 的第三方命令式接口并存，二者不冲突：§9 是「内容作者自己造插件」，
本节是「引擎自带一个参考实现」，同样遵守"AI 只产文本"。

- 场景契约：`mode: ai-dialogue` + `aiDialogue: {fallback(必填), onEnd, maxTurns, prompt, stateKey}`；
- **流转只看静态边**：`onEnd` / `fallback` 参与 `check` / `traverse` / `coverage`；
  AI 不可用时走 fallback，覆盖率不失效；
- provider 注册走 `self.effect`：卸载插件即撤销 provider / 缓存；
- 预算（`budget`）/ 超时 / 失败 / 空响应 → 广播 `ai/fallback` 并跳静态兜底；
- 响应缓存 + `seed`：同剧本同 seed 流转可复现（文本可因 provider 不同而不同）；
- PII（手机/邮箱/身份证）在 provider 层统一清洗；key 只读 `DSE_AI_API_KEY`；
- 流式输出走 IO 的 `stream()`（P6 定义接口，P7 补真流式）；旧 IO 无 `stream` 时按行打印。

## 附录 A：PackSpec 契约（P3 已实现）

离线 AI 生成内容包（`dse ai generate`）的中间表示，只描述**要什么**，不描述怎么走。
实现：`src/dse_core/ai/spec.py`（校验）/ `stub.py`（离线确定性）/ `generate.py`（门禁与合并）。

```yaml
spec:
  id: my-pack                 # 必填；小写字母开头，仅 a-z 0-9 _ -；结局 id 不能是 s<数字>
  name: 我的故事                # 展示名（缺省同 id）
  targetScenes: 20            # 1..200；生成器按结局数推导中间场景数
  tone: warm-dark             # 语气标签（自由文本，进 prompt / stub 文本）
  state:                      # 状态字段与初始值（{k: v} 或 {k: {initial: v}} 两种写法）
    hp: { initial: 20 }
  endings:                    # 必填非空；id + intent，实际可达由 traverse/coverage 判定
    - { id: end-hero, intent: 击败狼后留在林间 }
  requires:                   # 与 dse.yml 交叉核对（缺装/缺状态字段会被门禁拦下）
    modes: [normal]           # 只能是已注册模式；stub 仅生成 normal
    plugins: [combat]
  seed: 42                    # 同一 spec + seed 结构可复现
```

**信任边界（门禁顺序）**：

```
scan → validate_pack → validate_scenes → find_dangling → dse check → dse traverse → dse coverage
```

- 失败**不落盘**；`--force` 也只写 `.drafts/<id>.draft.yml`，绝不写 content/；
- `scan` 禁止 `import` / `eval(` / `exec(` / `open(` / 双下划线 / `subprocess` / `os.system` / `../`；
- 合并时写 `content/<id>.yml`、挂 `scenes.packs`、补 `state.initial`；
- AI 只产静态 YAML 边与文本，**不产运行时 `goto` 决策**；内容质量仍需人工 review。

**Provider**：`stub`（离线默认）/ `openai` / `local`（后两者都是 OpenAI 兼容 `/v1/chat/completions`），
配置只读环境变量：`DSE_AI_PROVIDER` / `DSE_AI_BASE_URL` / `DSE_AI_MODEL` / `DSE_AI_API_KEY` / `DSE_AI_TIMEOUT`。
key 不进仓、不进存档、不进 telemetry；错误信息不回显 key。
