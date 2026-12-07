# Cordis rc13 对齐矩阵

> 锁定目标：`cordis@4.0.0-rc.13`（npm 包 `package.json` 核对，2026-12-07）。
> 依据：rc13 包内 `lib/*.d.ts`（`context` / `fiber` / `registry` / `service` / `events`）。
> 结论三选一：**已对齐** / **不适用**（本仓无对应物，照搬无收益） / **有意差异**（有对应物但语义不同，附理由）。
> 标注 **P1 引入** 的条目在本阶段实现；其余留给 P2/P4/P5 或永久差异。
> 每条附「若上游变更如何吸收」——rc13 是锁定版本，变更只在主动升级时评估。

## 1. 包与入口

| # | rc13 事实 | 本仓现状 | 结论 | P1 动作 / 上游变更吸收 |
|---|---|---|---|---|
| 1 | 包名 `cordis`，版本 `4.0.0-rc.13`，ESM 导出（`lib/index.d.ts`） | 内核将抽为 `dse-engine`（import `dse_engine`），纯 Python | **有意差异** | 语言与包生态不同；语义对齐而非 API 对齐。上游升级须重跑本矩阵 |
| 2 | `Context` 构造无参（`new Context()`） | `Context(root, quiet=)` | **有意差异** | root 是内容工程根，内核需要它定位资源；保留 |
| 3 | `ctx.extend(meta?)` 生成子上下文 | 无对应物 | **不适用** | Python 端用显式参数/配置替代；若需要再加 |
| 4 | `ctx.isolate(name, label?)` 单名 + 标签 | `ctx.isolate(*names)` 多名 | **有意差异** | 多名更贴合"一次隔离一组服务"；标签语义不引入 |
| 5 | `ctx.intercept(name, config)` 服务拦截 | 无对应物 | **不适用** | 本仓服务是显式注册表，不做隐式拦截；P4 再评估 |

## 2. 组件与注册

| # | rc13 事实 | 本仓现状 | 结论 | P1 动作 |
|---|---|---|---|---|
| 6 | `ctx.use(component, ...args)`；`ctx.plugin()` 标 deprecated（`registry.d.ts`） | 只有 `ctx.plugin()` | **P1 引入** | 增加 `use()` 作为首选入口，`plugin()` 保留为兼容别名并标 deprecated |
| 7 | `Component` 三种形态：Function / Constructor / Object（`apply(ctx, config)`） | 仅 `Service` 子类（Constructor 子集） | **有意差异** | 不做三形态兼容层；SDK 文档明确"只支持 Service 子类"；P2 若需要再加函数式适配器 |
| 8 | `Inject` 可为数组 `['a','b']` 或对象 `{a: config}` | `inject: tuple[str, ...]` | **有意差异** | 保留 tuple；对象形式（带依赖配置）记为 P4 候选 |
| 9 | `Component.Config` 用 StandardSchemaV1 校验 | `config_schema` 零依赖子集（required/properties/type/enum/default） | **有意差异** | 不引第三方 schema 库；子集已满足 15 插件；P2 补全时保持同构 |
| 10 | `provide` 声明服务名（可多值） | 服务名 = `Service.name`，Context 按类属性注册 | **有意差异** | 保留；`provide` 是 TS 装饰器生态产物 |
| 11 | `Service` 抽象类构造 `(ctx, name)`，含 symbols 元数据协议 | `Service.__init__(ctx, config)`，`name` 类属性 | **有意差异** | 构造签名不同但生命周期语义一致；文档给出映射 |

## 3. 事件

| # | rc13 事实 | 本仓现状 | 结论 | P1 动作 |
|---|---|---|---|---|
| 12 | 五模式：`emit` / `parallel` / `serial` / `bail` / **`waterfall`**（`events.d.ts`） | `emit` / `parallel` / `serial` / `bail` / **`pipeline`** | **P1 引入** | 增加 `waterfall` 作为 `pipeline` 的别名（同语义：返回值链） |
| 13 | `parallel` 返回 `Promise<void>`；`serial` 支持 Promise 返回值 | 同步返回 `list` | **有意差异** | 同步主循环是确定性质量门的前提；异步派发只在 `astart/adispose` 内部用；不把事件总线改成 async |
| 14 | `ctx.on(name, listener, {prepend, global})`、`ctx.once(...)` | `on(event, handler, owner=None)`；无 once/prepend/global | **有意差异**（部分 P1 可补） | P1 补 `once()`（廉价且常用）；`prepend/global` 不引入 |
| 15 | `internal/plugin|replace|status|service|update|commit|config|get` 内部事件 | 无对应物（仅业务事件） | **不适用** | 内部事件属实现细节；本仓用显式状态机 + `inspect()` 替代 |
| 16 | `Context.events/logger/reflect/registry` 四个内建服务挂载 | 仅 `warn/info/error` 日志方法与 `_listeners` 总线 | **有意差异** | 不把内部设施做成可注入服务；对外只承诺 `inspect()` 与日志 |

## 4. 生命周期（P1 主战场）

| # | rc13 事实 | 本仓现状（P0） | 结论 | P1 动作 |
|---|---|---|---|---|
| 17 | `FiberState`：PENDING/LOADING/ACTIVE/FAILED/DISPOSED/UNLOADING | 同六态 | **已对齐** | 保持；补状态迁移测试 |
| 18 | `fiber.effect(execute, label?)` 支持同步 / Promise / Iterable disposer，并可 `getEffects()` | `self.effect(fn)` 仅同步 disposer；无 label / 元数据 | **P1 引入** | 支持 `fn` 返回 awaitable（异步 disposer）；`effect(..., label=)` 记录元数据；`get_effects()` 返回 label 树 |
| 19 | `fiber.dispose(): Promise<void>`（可等待） | `ctx.dispose()` 同步、幂等 | **P1 引入** | 新增 `async def adispose()`；同步 `dispose()` 保留，内部最佳努力排空异步 disposer（无运行中事件循环时 `asyncio.run`，有则告警） |
| 20 | `fiber.await(): Promise<this>` 等 fiber 收敛 | 无（只有 `inspect()` 快照） | **P1 引入** | `ctx.fiber(name)` 返回 `Fiber` 视图：`await await_()`（`await` 是关键字） |
| 21 | `fiber.update(config)` 配置热更新（internal/config + commit + update 分离） | 无；`dse.yml` 改动需重启整局 | **P1 引入（最小语义）** | `await fiber.update(config)`：校验 → 单实例卸载 → 以新配置重建 → 生效；不级联依赖者（记为 P4/P5 扩展） |
| 22 | `fiber.restart()` | 无 | **P1 引入** | `await fiber.restart()` = 同配置卸载 + 重建 |
| 23 | 单 fiber 提前终止；父卸载递归子 fiber | P0 已有：`dispose()` 递归子域 + 全部插件逆序；**单实例终止缺失** | **P1 引入** | `ctx.dispose_fiber(name)` / `await fiber.dispose()`：只终止该实例 + 其 disposer/监听器；依赖它的服务保持 ACTIVE 但记录告警（级联卸载留 P5） |
| 24 | `Service` 初始化错误 → FAILED + `ValidationError`（StandardSchemaV1 issues） | `ValueError` 文本 + fiber.error | **有意差异** | 保留文本错误；不引入 schema 错误对象 |

## 5. 配置树与热更

| # | rc13 事实 | 本仓现状 | 结论 | P1 动作 |
|---|---|---|---|---|
| 25 | `Loader`/`Entry`/`EntryTree` 配置树、Include 插值、`internal/update` 提交 | `loader.load_project` 读 `dse.yml` + `hot-reload` 轮询内容包 | **有意差异** | 配置树是 Node 生态入口；本仓以 `dse.yml` 声明 + 显式 loader 替代；P4 再评估声明式热更 |
| 26 | `Hmr` 观察文件并在变更时 reconcile | `hot-reload` 插件 mtime 轮询 → `scenes.reload()` | **有意差异** | 轮询是零依赖选择；P5 可换 watchdog（可选依赖） |

## 6. 版本与命名空间

| # | rc13 事实 | 本仓现状 | 结论 | P1 动作 |
|---|---|---|---|---|
| 27 | rc13 将 plugin 改名 component，包名去掉 `plugin-` 前缀 | 本仓沿用"插件"术语（plugin/Service） | **有意差异** | 术语不改：15 插件、文档与 CLI 全用 plugin；仅在 SDK 文档注明对应关系 |
| 28 | rc14 起官方服务进 `std:` 命名空间、`.`→`:` 分隔符 | 无 `std:` 对应物；`inject` 用点路径状态名 | **不适用**（超锁定范围） | 明确不追 rc14；若未来升级，另立决策并评估对 15 插件/内容包的破坏面 |

## 7. 结论摘要

- **P1 引入（8 项）**：#6 `use()`、#12 `waterfall`、#14 `once()`、#18 异步 effect + 元数据、#19 `adispose`、#20 `fiber.await_`、#21 `fiber.update`、#22 `fiber.restart`、#23 单实例 dispose。
- **已对齐（1 项）**：#17 fiber 六态。
- **有意差异（10 项）**：#1/#2/#4/#7/#8/#9/#10/#11/#13/#16/#24/#25/#26/#27（语义对齐、API 不逐字）。
- **不适用（4 项）**：#3 `extend`、#5 `intercept`、#15 内部事件、#28 `std:`。
- 所有"有意差异"在 CONTRACT.md §7 留一行理由；上游升级时按本文重跑，不按 rc 追更。

## 8. P1/P4 引入项的代码与回归映射

| 能力 | 代码位置 | 回归用例 |
|---|---|---|
| `ctx.use()`（`plugin()` 兼容别名） | `src/dse_engine/runtime.py` `Context.use` | `test_engine_kernel::test_use_alias_registers` |
| `waterfall()`（`pipeline` 别名） | 同上 `Context.waterfall` | `test_engine_kernel::test_waterfall_alias_equals_pipeline` |
| `once()` 监听器 | 同上 `Context.once` | `test_engine_kernel::test_once_listener_fires_once` |
| 异步 effect / 可等待 disposer | 同上 `Service.effect` / `_run_disposers_async` | `test_async_disposer_awaited_in_adispose` |
| `adispose()` 与同步 dispose 最佳努力 | 同上 `Context.adispose` / `_dispose_instance_sync` | `test_sync_dispose_best_effort_drains_async_disposer` |
| `astart()` / `async_setup()` | 同上 `Context.astart` | `test_astart_runs_async_setup` |
| `fiber.await_()` | 同上 `Fiber.await_` | `test_fiber_await_returns_active` |
| `fiber.update()` / `restart()` | 同上 `Context._areload` | `test_fiber_update_applies_new_config` / `test_fiber_restart_keeps_active` |
| 单实例 `dispose_fiber`（不级联） | 同上 `Context.dispose_fiber` | `test_fiber_dispose_single_instance` |
| 可选 reactive 装配 | 同上 `Context.uninstall_fiber` / `reinstall_fiber` | `test_p4_alignment::test_reactive_*` |
| `inspect --json` / 实时 fiber 态 | `src/dse_core/cli.py` `_cmd_inspect` / `doctor --live` | `test_p4_alignment::test_inspect_json_*` |
| YAML / 配置错误定位 | `loader.load_yaml` / `sdk.create_engine` / `assert_entry` | `test_p4_alignment::test_error_location_*` |

## 9. 上游升级吸收流程（锁定版本之外的唯一入口）

1. 取新版 tarball（`npm pack cordis@<version>`），只读 `lib/*.d.ts`，不改本仓代码；
2. 逐条跑本矩阵：新增项补行，变更项更新「结论 + 理由 + 吸收方式」，删除项标「上游已移除」；
3. 对每条「P1 引入」项，在 `tests/test_engine_kernel.py` / `test_p4_alignment.py` 补或改回归；
4. 全量门禁（pytest + 三道内容门 + build + twine + 内核 wheel + 版本核对）全绿；
5. 更新 `CONTRACT.md` §7 与 `STATUS.md`，写明新锁定版本；未走完这五步不得改 `requires-python` 或内核公开 API。
