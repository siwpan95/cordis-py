# cordis-py 三主线分阶段实施计划

> 入仓说明（2026-12-07）：按计划书原文收录，作为 P0–P8 路线单一真相；
> 制定时基线为 226 测试全绿，P0 加固后当前基线 244（见 [STATUS.md](STATUS.md)）。
> 文中 §8 的四项「待拍板」已由全哥更新口径（上游锁定 rc13、provider 走 OpenAI 兼容 + stub、
> 现阶段优先回写与接口/插件对齐），现状差距与重排见 [P1-GAP.md](P1-GAP.md) 与 STATUS.md §6。

> 制定日期：2026-12-07 ｜ 基线：`dse-core 0.7.0` / 226 测试全绿 / 15 插件 / 15 CLI 子命令
> 范围：**K 内核升级（三阶段全做）+ A 对接 AI（四层全做）+ S 骨架拓展（三层全做）**
> 交付形态：分阶段实施计划（任务拆解 / 工期 / 验收门 / 风险回滚），不含代码改动
> 工期口径：1 人全职、每周 5 个有效工作日；所有数字为估算区间，不是承诺

---

## 0. 一条主线：三个问题其实是同一个问题

把这三条线分开做会互相打架；合起来看，它们是同一件事的三面：

> **把 `runtime.py` 从「引擎内部件」升格为「平台契约」；AI 与骨架都是这份契约的消费者。**

- 内核升级提供「可热插拔、可隔离、可递归卸载」的底座 → AI 才能以**插件**身份接入，而不是硬塞进主循环；
- 骨架拓展是把这份契约分别暴露给三类人：内容作者（DSL/模板）、插件作者（SDK）、宿主作者（IO 适配器）；
- AI 四层按「离运行时越远越先做」排序，是因为引擎最大的资产是**确定性质量门**（`traverse` / `coverage`），越靠近主循环越要小心不把它冲掉。

**核心设计原则（后面每个阶段都回扣它）**：AI 可以生成文本、解释诊断、辅助写作，但**默认不拥有流转决策权**；场景图与结局覆盖仍由 YAML 静态边 + `engine.rng` 决定。这样 `dse coverage` 在 AI 全量接入后依然成立。

---

## 1. 对「内核升级」排序的一处专业调整

你给的顺序是「抽独立框架 → 对齐上游 → 工程级升级，按阶段全做」，三者都保留，但把「工程级」拆成两半并前移一半：

| 原顺序 | 本计划 | 理由 |
|---|---|---|
| K1 抽独立插件框架 | P1 | 不变，第一刀 |
| K2 对齐上游 | P4 | 不变，但要先冻结自己的契约再对照 |
| K3 工程级运行时 | **P1 带走一半 + P5 收尾** | `dispose` / fiber / isolate 递归清理属于契约本身，抽离时必须一起定义；并发、多会话、可观测性才放后面 |

理由：如果先抽出一个带着「`dispose()` 不递归子域、无 owner 监听器不清理」缺陷的通用框架，后续每个消费者（尤其 AI 插件的长连接、流式会话）都会继承这个缺陷，返工成本翻倍。

**上游现状需要先说清楚**：Cordis 目前仍在 `4.0.0-rc` 线活跃迭代，npm `latest` 为 `4.0.0-rc.13`，GitHub 已到 `rc.14`，官方明确标注 *API is not yet stable and may change without notice* [citation:11][citation:8]；`rc.14` 还把官方服务迁入 `std:` 命名空间并改了分隔符，属于 breaking change [citation:8]。因此 P4 的口径是**冻结语义契约 + 产出对齐矩阵**，而不是逐 rc 追版本。

---

## 2. 依赖与版本节奏

**关键路径**：P0 → P1 → P4 → P5 → P6 → P7 → P8
**可并行**：S1 与 P1 并行；P2/P3 与 P4 部分重叠；S2 紧跟 P1 契约冻结

| 里程碑 | 版本 | 包含阶段 | 性质 |
|---|---|---|---|
| M1 平台化 | 0.8.0 | P0 + P1 + S1 + P2 | 纯重构，行为零变更 |
| M2 智能化(离线) | 0.9.0 | P3 + P4 | AI 不进主循环 |
| M3 智能化(运行时) | 0.10.0 | P5 + P6 | 风险最高的一版 |
| M4 多端与收官 | 0.11.0 → 1.0.0 | P7 + P8 | 端侧 + 导出端 AI + Beta |

沿用仓内既有原则：**每阶段独立可发布，不憋大招**（PLAN §2 / §8）。每阶段一个 annotated tag + CHANGELOG 条目 + 版本号随提交入库（PLAN §7.4 的漂移事故不再重演）。

---

## 3. 阶段明细

### P0 · 地基清账与 CI（0.5–1 周 / 4–5 人日）

**为什么先做**：上一轮盘点里的 A/B 类欠账不清掉，后面每个阶段都会在新代码上叠债。

**任务拆解**
1. 文档对齐：Node 版状态、PLAN 头部状态（207→226 / P11→P12）、CLI 命令清单（8/10 → 15）、30 秒上手示例换成 starter 真实剧本、残留旧名 `scenes.js` / `cordis.yml`、schema 旧写法。
2. 安全与正确性：`loader.load_project` 路径白名单上移（实测越界缺口）、`_cmd_saves` 同口径、`save` 对 `achievements` 改软依赖或文档明示、表达式节点/深度/整数字长上限（挡 `9**9**9`）、`DSE_INPUT` 清理、`Context.dispose()` 清理无 owner 监听器 + 递归 dispose 子域。
3. CI 流水线：pytest + `dse check` + `dse traverse` + `dse coverage` + `python -m build` + `twine check` + 版本号双向核对。

**交付物**：修正后的 README/PLAN、CI 配置、新增 ≥6 个回归用例、首版 `STATUS.md`。
**验收门（客观）**
- 226 基线不降且新增用例全绿；CI 在无密钥、无外网环境下全绿。
- 构造 `packs: ../outside.yml` 的用例**必须失败**；仅启用 `save` 的工程**必须能启动**。
- `git tag` 存在且与 `pyproject.toml` / `sdk.__version__` 三者一致。

**风险 / 回滚**：文档改动零风险；路径白名单可能挡住「故意用外部共享包」的用法 → 留 `--allow-external-packs` 显式开关。

---

### P1 · K1 内核解耦 + 生命周期健壮化（2 周 / 10 人日）

**目标**：`runtime.py` 升格为可独立复用的插件内核；`dse_core` 变成它的一层内容应用。

**任务拆解**
1. 冻结契约（3d）：`Service` / `Context`、事件五模式、fiber 状态机、`effect`、`isolate`、`config_schema` 的公开签名与语义写成 `CONTRACT.md`；明确「哪些是内核语义、哪些是 dse 语义」。
2. 搬迁（4d）：抽出内核包，`dse_core` 只保留场景/状态/引擎等应用层；保留 `dse_core.runtime` 兼容 shim，**旧 import 一律不破**。
3. 生命周期健壮化（2d）：`fiber.dispose()` 支持单实例提前终止 + 子域递归卸载；disposer 逆序 + 异步清理可等待；服务卸载遵循依赖顺序（provider 等 dependent 清理完再退场）。
4. 测试（3d）：内核独立单测 ≥30（不依赖任何 dse 概念）；最小示例：新包单独安装后能起一个只有两个插件的应用。

**为什么这几条是重点**：Cordis 的插件树里 `ctx.plugin(child)` 会诞生子 Fiber，父卸载时子递归卸载，`fiber.dispose()` 保证该实例所有注册移除且异步清理完成才兑现；通过 ctx 做的任何注册（事件、工具、LLM 适配器、effect）都在卸载时自动撤销 [citation:2][citation:9]。本仓 `Context.plugin()` 目前只是往列表登记、`isolate()` 子域不参与 dispose，这是抽离时最该补齐的一块。上游 `rc.12` 也专门修了「按依赖顺序 dispose 服务」[#196] [citation:12]。

**交付物**：内核包 + shim + `CONTRACT.md` + 内核测试套件。
**验收门**：226 全绿；`from dse_core.runtime import Context, Service` 可用；`ctx.inspect()` 能反映递归子域；内核包单独 `pip install` 后最小应用可启停 100 次无残留监听器。
**风险 / 回滚**：双包发版一致性、PyPI 名冲突（仓内已核实 `cordis-py` 可用）；shim 保留至少一个大版本，随时可回单仓。

---

### S1 · 内容包 / DSL 骨架（1 周 / 5 人日，与 P1 并行）

**任务拆解**
1. `dse new` 模板 7 → 12：补 `puzzle`（条件链）、`achievement-pack`、`i18n-pack`、`telemetry-pack`、`ai-scene`（预留 `mode: ai-dialogue` 的静态兜底骨架）。
2. Schema 增加自定义 mode 的声明位（`pack.modes` + `requires.plugins` 双向核对），`dse check` 校验「内容声明的模式 / 状态字段」与 `dse.yml` 实际装配一致。
3. `dse new --list` / `--dry-run`；模板生成后自动跑一次 `check + doctor`。

**验收门**：每个新模板生成后 `check / doctor / traverse` 三连全过；`requires.plugins` 缺装时 `doctor` 点名报错；新增 ≥12 用例。
**依赖**：无（纯 YAML / Schema 层，可先做）。

---

### P2 · S2 插件 SDK 骨架（1.5 周 / 7–8 人日，P1 契约冻结后）

**任务拆解**
1. `dse plugin new <name>`：生成 `Service` 子类 + `config_schema` + `setup/dispose` + `self.on` 事件订阅 + 测试模板 + 最小 `dse.yml` 片段。
2. 插件发现约定：entry point（如 `dse_core.plugins`）+ 「模块.类名」显式声明两种方式，`doctor` 静态发现并校验配置。
3. 15 个内置插件全部补 `config_schema`（目前只有 `telemetry` 有），让拼写错误在 `ctx.start()` 前就响亮报错。
4. 把「注册即可逆副作用」写进 SDK 模板：provider 注册、定时器、外部连接一律包 `self.effect`。

**交付物**：SDK 脚手架、插件作者指南、15 份 config_schema、entry point 约定。
**验收门**：脚手架生成的第三方插件经 entry point 被 `doctor` 发现并成功装配；卸载后零残留监听器（用 `ctx.inspect()` 断言）；新增 ≥15 用例。
**依赖**：P1 冻结的 `Service` 契约。

---

### P3 · A1 离线生成 + A3 AI 工具链（2 周 / 10 人日，与 P4 部分并行）

**A1 离线生成 YAML**
- 定义 `PackSpec` 中间表示（场景清单 / 状态依赖 / 结局约束 / 语气），与 prompt 契约文件一起入库。
- 新增 `dse ai generate`：产物**不直接落内容目录**，先写 `.draft.yml`，强制过 `validate_pack → validate_scenes → find_dangling → dse check → dse traverse → dse coverage`；全过才允许合并（`--force` 也只写 draft）。
- 生成物做 AST 白名单扫描，确保不含可执行代码、不含越界路径；同一 `spec + seed` 生成结构可复现。

**A3 AI 辅助工具链**
- `dse explain`：把 `check` / `doctor` / `traverse` 的报错翻成人话 + 给修复建议（不改文件，只输出）。
- `dse ai test`：从场景图生成脚本回归骨架（`shortest_path` 已有，直接复用），交 `dse test` 执行。
- `dse ai i18n`：复用 `i18n-extract` 的增量合并（保留已译值、下线 key 进注释块），AI 只补译值。
- `dse analyze --summary`：埋点报告的 AI 摘要。

**Provider 适配层（四层共用，只做一次）**：OpenAI 兼容 HTTP / 本地模型 / **离线 stub** 三实现；API key 只读环境变量，不进仓、不进存档、不进 telemetry；stub 保证 CI 无网无密钥时全链路可跑。

**交付物**：`PackSpec` 契约、4 个新子命令、provider 适配层、离线 stub。
**验收门**
- CI 断网、无密钥时全绿（stub 覆盖所有 AI 命令）。
- 生成 100 场景的包能过双门；故意生成悬空跳转 / 恒假条件的包**必须被门禁拦下且不落盘**。
- 生成物中不得出现 `import` / 函数调用 / 下划线属性（扫描报告可查）。

**风险 / 回滚**：AI 生成内容的语义正确性无法自动判定 → 门禁只保证结构与可运行，内容质量仍要人工 review；A1 全程离线，出问题直接摘命令，不影响运行时。

---

### P4 · K2 对齐上游（1.5–2 周 / 8–10 人日）

**口径**：不追 rc 版本号，产出《Cordis 对齐矩阵》，逐条给「已对齐 / 不适用 / 有意差异 + 理由」结论。上游 API 尚不稳定 [citation:11]，因此每条差异都要写清「若上游变更，我们如何吸收」。

**候选核对项**（P4 内按当期 release note 增补）
1. 插件树与子 Fiber、`fiber.dispose()` 递归卸载 + 异步清理兑现 [citation:2][citation:10] —— P1 已补大半，这里做一致性核对。
2. **epoch 依赖指纹 / 依赖消失自动卸载、恢复自动重载** [citation:7][citation:9]：本仓 `start()` 是一次性拓扑排序，无依赖变更感知。这是对齐里最有价值也最重的一条，建议做成**可选特性**（`reactive=True`），默认保持一次性装配以免破坏确定性。
3. `fiber.update(config)` / 配置热更新与 `internal/config`、`internal/commit`、`internal/update` 分离 [citation:10][citation:12]：对应到本仓就是「`dse.yml` 改配置 → 插件重挂而不重启整局」，与现有 `hot-reload`（只热更内容包）互补。
4. Service disposal 按依赖顺序、disposed fiber 收敛到终态 [citation:12]：P1 已实现，这里补回归。
5. 配置错误定位到 `file:line:column`、entry options 校验 [citation:12]：可让 `dse check` / `doctor` 的报错直接跳到 YAML 行列。
6. `std:` 命名空间 [citation:8]：上游把官方服务收进 `std:fs` / `std:server` 等并改用 `:` 分隔符。**建议记为「有意差异」**——本仓 `inject` 用点路径状态名、`ctx.std.fs` 无对应物，照搬会破坏 15 个插件与全部内容包，收益为负。
7. 隔离边界处停止服务查找 [citation:12]：本仓 `_resolve_service` 已实现，补用例钉住。

**另外一条对 AI 很关键的对齐**：上游把 `ctx.tools.register()` 与 `ctx.llm.registerAdapter()` 也纳入自动清理的 effect 契约 [citation:2][citation:5]。本仓 P6 的 AI provider 注册应照此办理——卸载 `ai-narrator` 时适配器与流式连接自动撤销，不留「已卸载插件仍被调用」的隐患。

**交付物**：《对齐矩阵》、可选 reactive 装配、配置热更新（若采纳）、`inspect --json`、错误定位。
**验收门**：矩阵每条有三选一结论且附代码位置；`ctx.inspect()` 输出可机读；`doctor` 能显示实时 fiber 态；226 + 新增 ≥20 全绿；**所有既有 `dse.yml` 不改一行仍能启动**。
**风险 / 回滚**：reactive 装配会引入「运行中服务消失」的新状态空间 → 默认关闭、单独 flag、单独测试组。

---

### P5 · K3 工程级运行时（2 周 / 10 人日）

**任务拆解**
1. 多会话并发：每会话一个 `isolate` 子域 + 独立事件命名空间选项（默认共享总线，显式开启隔离），10 并发会话状态互不串。
2. dispose 递归与事件总线 GC：无 owner 监听器按域回收，子域退场后不留引用。
3. 可观测性：结构化日志、事件追踪开关（可按事件名采样）、启动/遍历耗时基线。
4. 性能基线：1000 场景工程的 `check` / `traverse` / 装配耗时落表，设回归阈值。
5. 依赖顺序 dispose 的压测（P4 结论落地）。

**验收门**：10 会话并发压测状态隔离 100% 通过；1000 场景 `traverse` 不触发误截断；内存无泄漏（100 次启停后监听器计数归零）；新增 ≥20 用例。
**依赖**：P4 的对齐结论。

---

### P6 · A2 运行时 AI 插件（2 周 / 10 人日，风险最高）

**任务拆解**
1. 新插件 `ai-narrator`（`inject = state, scenes, io`），接管新 `mode: ai-dialogue`；`bail("scene/mode")` 接管界面，provider 注册走 `self.effect`。
2. 流式输出走 IO 适配器的 `stream` 能力（S3 前置契约，P6 先定义接口、P7 补实现）。
3. 成本与确定性：`dse.yml` 声明 `provider / model / maxTokens / budget / timeout`，key 只读 env；temperature/top_p 与 `engine.rng` 绑定，响应缓存 + seed 让同一剧本可复现；超时/失败/超额**自动降级到 YAML 静态兜底场景**并广播 `ai/fallback`。
4. 会话摘要入 `state`（可随档），PII 与内容安全过滤在 provider 层统一做。
5. `dse coverage` 适配：AI 模式下流转仍由静态边决定，兜底边登记为 `E` 来源；traverse 对 AI 模式沿用「静态出边 + 不结算插件」的既有口径并在文档写明。

**验收门**
- provider 不可用时（mock 抛错 / 超时）自动降级，`traverse` 仍能覆盖全部结局，`coverage` 退出码 0。
- 同一 `seed + script` 连跑 3 次，流转序列完全一致（文本可不同）。
- 卸载 `ai-narrator` 后 `ctx.inspect()` 无残留适配器/监听器/连接。
- 新增 ≥30 用例（含 mock provider）；单局 token 消耗有上限断言。

**风险控制**：坚持 §0 原则——**AI 只产文本，不产 `goto`**。若将来要放开「AI 从声明候选中选分支」，必须同时把候选写进 YAML 静态边并让选择走 `engine.rng`，否则 `coverage` 会失去意义。
**依赖**：P5 会话隔离 + P2 SDK 契约 + P4 的 effect 对齐结论。

---

### P7 · S3 宿主与端侧骨架（2 周 / 10 人日）

**任务拆解**
1. 冻结 IO 适配器契约：现 `print / blank / ask / wake` 扩为 `stream / render_choice / async_ask / session_bind`，旧 `ConsoleIO` 保持默认实现不变。
2. 三个骨架：**Web（SSE/WebSocket）**、**Discord**、**HTTP API**；会话管理复用 P5 的 isolate 子域；每个骨架带最小可跑示例 + 一份「同一内容包三端同剧本」的对照测试。
3. 宿主指南：如何替换 IO、如何注册第三方插件、如何对齐存档目录（`DSE_SAVE_DIR` 既有机制）。

**验收门**：同一内容包在 Console / Web / API 三端跑同一 `--input` 脚本，`dse test --expect-scene` 结果一致；三端均支持流式（为 P6 补完）；新增 ≥20 用例。
**依赖**：P5。

---

### P8 · A4 导出端 AI + 1.0 收官（2 周 / 10 人日）

**A4 导出端 AI**
- 默认 `export-html` **保持零依赖静态版**（现有 12,838 字节单文件、双击即玩的资产不能破）；新增 `--ai` 开关才生成带 provider 配置的播放器。
- 浏览器侧只做文本生成，流转仍由内嵌场景 JSON 的静态边决定；**密钥绝不内嵌 HTML**（用户自填或走本地代理），无 key 时优雅降级为静态版。
- 把信任边界写进 README（现有「信任内容包表达式」声明之外，再补一条「AI 输出不参与流转」）。

**收官**
- 文档三件套回填：架构（含内核/AI/骨架分层）、插件 SDK 指南、AI 接入指南；15 个 CLI 命令文档与实现逐条对齐。
- `CHANGELOG.md`、Beta classifier、Python 3.14 classifier、`pkm.entry.yml` 纳入 `PLAN.md` / `STATUS.md` / `CONTRACT.md`、tag 策略固化。
- 1.0.0 发版：沿用 PLAN §7 的仪式，但全部走 CI。

**验收门**：默认导出文件仍是零依赖单文件；`--ai` 导出在无 key 时降级为静态版且不报错；文档命令清单与 `cli.py` 完全一致；全量 CI 绿 + 干净 venv 安装试玩通过。

---

## 4. 工期与里程碑总表

| 阶段 | 工期 | 可并行 | 版本 |
|---|---|---|---|
| P0 地基 + CI | 0.5–1 周 | — | 0.8.0 |
| P1 K1 内核解耦 | 2 周 | S1(1周) | 0.8.0 |
| P2 S2 插件 SDK | 1.5 周 | P3 尾部 | 0.8.0 |
| P3 A1+A3 离线 AI / 工具链 | 2 周 | P4 | 0.9.0 |
| P4 K2 对齐上游 | 1.5–2 周 | P3 | 0.9.0 |
| P5 K3 工程级运行时 | 2 周 | — | 0.10.0 |
| P6 A2 运行时 AI | 2 周 | — | 0.10.0 |
| P7 S3 端侧骨架 | 2 周 | — | 0.11.0 |
| P8 A4 + 收官 | 2 周 | — | 1.0.0 |

- **严格串行**：约 16–17 周；**按上表并行**：约 **12–14 周**（1 人全职）。
- 关键路径是 P0→P1→P4→P5→P6→P7→P8，任何压缩都要先压 P3 与 P2 的重叠度，不要压 P4（对齐判断不能赶）。
- 若只投入周末/业余，按有效人日换算，不要按自然周。

---

## 5. 横切约束（每阶段 PR 必守）

1. **兼容**：0.x 内 `from dse_core import ...` 与 15 个 CLI 命令语义不回退；破坏性变更只放 1.0 且附迁移脚本。
2. **质量门**：`pytest ≥ 当前基线` + `dse check` + `dse traverse` + `dse coverage` + `build` + `twine check`，缺一不合。
3. **安全**：内容包永不执行代码；AI 产物与内容包同信任级别（低）；密钥只在 env；导出端不内嵌密钥；新增路径一律走白名单。
4. **确定性**：凡影响流转的随机必须走 `engine.rng`；AI 默认不参与流转决策，例外需显式开关 + `coverage` 的 `E` 来源声明。
5. **版本**：版本号随提交入库；每阶段一 tag；CHANGELOG 随 PR；发版前双向核对 PyPI JSON（README 已写约定，P0 自动化）。
6. **回滚**：每阶段独立分支 + 兼容 shim；发版后疑似漂移按 PLAN §7.4 的「比对分发包、先消 CRLF/LF」方法处理。

---

## 6. 风险登记

| 风险 | 触发 | 缓解 |
|---|---|---|
| 上游 rc API 频繁 breaking | P4 | 冻结语义契约 + 对齐矩阵 + 默认不追版本；`std:` 命名空间记为有意差异 |
| AI 不确定性冲掉确定性质量门 | P6 / P8 | AI 只产文本不产 goto；候选分支写进静态边；seed + 响应缓存；降级路径必测 |
| 双包发版一致性 | P1 起 | CI 里加「两包版本/依赖一致性」检查；shim 保留一大版本 |
| 生命周期重构引入残留监听器 | P1 / P5 | `ctx.inspect()` 计数断言 + 100 次启停压测；所有注册强制 effect 化 |
| 端侧流式与同步主循环冲突 | P7 | 先冻结 `async_ask/stream` 契约，ConsoleIO 保持同步默认实现不变 |
| 单人全量铺开导致半成品 | 全程 | 每阶段独立可发版；任一阶段不达标则不进入下一阶段（M1 必须先稳） |

---

## 7. 第一周就能动的 5 件事

1. 建 `STATUS.md`，把 README / PLAN 的漂移一次性对齐（P0 第 1 项，半天）。
2. 给 `loader.load_project` 加路径白名单 + 2 个越界回归用例（P0，半天；上一轮已实测出缺口）。
3. 搭 CI：先只跑 `pytest + check + traverse + coverage`，不接发版（P0，1 天）。
4. 起草 `CONTRACT.md` 的目录与公开签名清单（P1 起点，1 天，先写不改码）。
5. 定 `PackSpec` 的最小字段集（P3 起点，1 天，先定数据契约再谈 prompt）。

---

## 8. 待你拍板（4 项，不阻塞 P0 启动）

1. **内核抽离形态**：独立 PyPI 包 `cordis-py`（双包，边界最干净）vs 单仓双顶层包 `cordis/` + `dse_core/`（发版简单）——影响 M1 之后所有发版仪式。
2. **对齐上游口径**：冻结语义契约 + 对齐矩阵（**推荐**，上游明确 API 不稳定）vs 逐 rc 跟随。
3. **AI 确定性口径**：AI 完全不参与流转（**推荐**，保守）vs 允许从 YAML 声明的候选中选分支（灵活，但要给 `coverage` 补 `E` 来源）。
4. **provider 首版范围**：OpenAI 兼容 + 离线 stub（**推荐**，CI 可断网）vs 首版就接具体厂商 SDK。

> 这 4 项在 P0 结束前给结论即可；P0 的所有动作都不依赖它们。

---

### 附：本计划与上一轮盘点的对应关系

- P0 消化盘点的 A1–A7 与 B1/B2/B3/B5；
- P1/P5 消化 B5/C 类运行时缺口；
- P4 消化「traverse 对 mode 场景只验证结构」的边界（B6）——本计划选择**明文写清边界**而非强行让遍历去结算插件；
- P8 消化 A6 与 C2/C4 的文档与工程化收尾。
