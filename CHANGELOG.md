# CHANGELOG

格式参考 Keep a Changelog；版本号随提交入库，发版前与 `git tag` / PyPI 三方核对。

## [Unreleased]

## [1.0.0] — 2026-12-07（P0–P8 首发）

### Added
- **DSEngine 内核包**：`src/dse_engine/`（`Service` / `Context` / `Fiber`，零 dse 依赖）；
  `dse_core.runtime` 改为兼容 shim（旧 import 不破，保留 ≥1 大版本）。
- **rc13 语义**：`use()` / `waterfall()` / `once()`；`async_setup()` + `astart()`；
  `effect()` 支持异步 disposer；`adispose()` 可等待；同步 `dispose()` 最佳努力排空异步清理；
  `fiber.await_()/update()/restart()/dispose()` 与 `ctx.dispose_fiber()`（单实例，不级联依赖者）。
- **AI 回写接口**：第三方插件 + `engine/command` + `state` 回写 + `{path}` 插值契约
  （CONTRACT §9）；`tests/test_ai_interface.py` 钉住。
- **插件 SDK（P2）**：`dse plugin new` 脚手架；entry point 组 `dse_core.plugins`
  发现（`doctor` 列出，加载失败不静默）；15 个内置插件全部补 `config_schema`
  （类型/枚举错误在 `ctx.start()` 前报错）；`dse doctor` 静态校验配置；
  `tests/test_plugin_sdk.py` 17 条。
- **内容骨架（S1）**：`dse new` 模板 7→12（puzzle / achievement-pack / i18n-pack /
  telemetry-pack / ai-scene），`--list` / `--dry-run`，生成时自动装配所需插件并跑
  check + doctor；`pack.modes` / `requires.plugins` / `requires.state` 声明与 dse.yml
  双向核对（缺装/缺状态字段报错，已装未使用警告）。
- **导出端 AI（P8）**：`dse export-html --ai` 可选续写面板；默认静态资产不变；
  密钥运行时自填、不内嵌；AI 输出不参与流转；无 key 自动降级。
- 文档：`docs/AI-GUIDE.md` / `docs/RELEASING.md`；classifier 升 Beta。
- **宿主骨架（P7）**：IO 契约扩为 `stream / render_choice / async_ask / session_bind`；
  `SessionRunner`（每会话 isolate 子域）+ HTTP API `POST /run` + SSE `/events` +
  Discord 适配器；`dse serve`；四端同剧本 `final_scene` 一致对照测试；`docs/HOSTING.md`。
- **运行时 AI 插件（P6）**：`ai-narrator` 接管 `mode: ai-dialogue`；`AiDialogue` schema
  （fallback 必填）；AI 只产文本、流转走静态边；预算/超时/失败自动降级 + `ai/fallback`；
  缓存 + seed 可复现；PII 清洗；IO `stream()` 契约；`ai.last` / `ai.summary` 回写。
- **工程级运行时（P5）**：`isolate(events=True)` 事件命名空间隔离；10 会话并发状态隔离；
  JSON 结构化日志；按事件名采样的 `enable_trace`；1000 场景性能基线
  （`scripts/bench_runtime.py`，纳入 CI）；traverse 默认步数上限 500→5000。
- **对齐与巡检（P4）**：可选 reactive 装配（依赖消失级联卸载 / 恢复重载，默认关）；
  `dse inspect --json`、`dse doctor --live`；YAML/配置错误定位到 `file:line`；
  开局入口校验附相近候选；矩阵补代码/测试映射与升级吸收流程。
- **AI 工具链（P3）**：`PackSpec` + `dse ai generate`（扫描 + 六门禁 + 失败不落盘）；
  provider 三实现（stub / OpenAI 兼容 / 本地）；`dse explain`；`dse ai test`；
  `dse ai i18n`（增量翻译）；`dse analyze --summary`。
- 文档：`STATUS.md` / `ROADMAP.md` / `CONTRACT.md` / `P1-GAP.md` / `CORDIS-RC13-MATRIX.md`。
- CI：`scripts/ci.sh`、`scripts/check_version.py`、`.workflow/`（Gitee Go）、
  `scripts/build_kernel_wheel.py`（内核独立 wheel 构建 + 100 次启停验证）。

### Changed
- 内容包 / 存档目录路径白名单统一到 `loader.resolve_pack_path()`
  （`--allow-external-packs` / `DSE_ALLOW_EXTERNAL_PACKS=1` 为显式逃生口）。
- `save` 对 `achievements` 改为软依赖（仅启用 save 的工程可启动）。
- 同名插件在 `start()` 前显式报错，不再静默覆盖。

### Fixed
- 表达式 `9**9**9` 类幂运算自伤（节点/深度/字面量/指数/结果五重上限）；
- `'x'.upper` 等字面量取属性导致条件恒真；
- `loader.load_project` / `dse saves` 路径越界；
- `dse play` 残留 `DSE_INPUT`；`Context.dispose()` 不回收无 owner 监听器、不递归子域；
- 嵌套 `isolate` 的 realm 深度按层级累计（原扁平登记算错）。
- `traverse` 未模拟 `visits` / `onEnter` / `onExit` 状态结算，导致依赖它们的分支被误判
  「无可用去向」或不可达（P11 遗留；已按 `engine._enter_current_scene` 对齐）。

### Docs
- README 与 PLAN 对齐（Node 版归档状态、15 命令清单、starter 真实剧本、旧名清理）；
  PLAN 归档为历史立项书；license 改 SPDX、补 Python 3.14 classifier。

## [0.7.0] — 2026-11-15
### Added
- P12 实战反哺五项：`state.bounds` 数值护栏、`state.fatal` 失败分支、
  战斗随机源统一走 `engine.rng`、`create_engine(entry=)` 入口隔离、export-html 阅读版只读出口。
- 226 测试基线。

## [0.6.0] — 2026-10-20
- P11：`traverse` 动态遍历 + `coverage` 结局覆盖门（207 测试）。

## [0.5.0] — 2026-10-19
- P8–P10：tunnels / once / visits / emit；变体 / rollback / telemetry；isolate / 批量热更 / i18n-extract。

## [0.4.0] — 2026-10-19
- P5–P7：effect / fiber / 事件五模式；叙事增强；graph / test / export-html。

## [0.3.0] — 2026-10-18
- P3+P4：trade / diary / dialogue + sound + hot-reload + `scenes.reload()`。

## [0.2.0] — 2026-10-18
- P2：save / save-migrate / achievements / i18n + 完整 CLI + 模式守卫。

## [0.1.0] — 2026-10-18
- P1：最小引擎（runtime + 内核四插件 + 六件套 + CLI 四命令 + 58 测试）。
