# P1 现状与方案差距分析（P1-GAP）

> 时点：2026-12-07 ｜ 性质：**只理清差距，不含代码改动**。
> 对象：ROADMAP P1（内核解耦 + 生命周期健壮化）与其两个现实用例——
> `ai-dacao`（退役的 dse 检查链）与 `peasy-ai`（provider / 质量契约）。
> 事实口径：跨仓结论来自各仓 README / HANDOFF / 源码；涉及本机盘符与具体数值的
> 一律标注〔本机 @SIWPAN 时点〕，换机/换版本后须现场复跑。

## 0. 先纠正三条被查错的事实

| # | 此前说法 | 实测/全哥纠正 | 对 P1 的影响 |
|---|---|---|---|
| 1 | "PyPI 上 `cordis-py` 名字空着" | **错**。`cordis-py` 是**仓名**；PyPI 发行名是 `dse-core`，已发布 0.7.0，项目主页就指向 `gitee.com/siwpan/cordis-py`（2026-12-07 查 `pypi.org/pypi/dse-core/json`）。此前 STATUS §6 的"名字可用"结论作废 | 内核独立包**不能想当然叫 `dse-core`**；包名需专门拍板，且与已发布包的身份区分清楚 |
| 2 | "冻结语义契约、不追 rc，rc14 记有意差异" | 全哥拍板：**上游锁定 rc13**。`cordis@4.0.0-rc.13` 的 `package.json` 已核对；rc14 的 `std:` 命名空间不在锁定范围 | CONTRACT.md §7 改为 rc13 锁定口径；对齐矩阵按 rc13 逐条出结论 |
| 3 | "CI 待开通 Gitee Go" | 全哥已开启 | STATUS §4 状态更新；首次推送后核验远端流水线运行结果 |

## 1. P1 方案要求 vs 当前现状（总表）

| 项 | ROADMAP P1 要求 | 当前现状（证据） | 差距 | 建议动作 |
|---|---|---|---|---|
| 契约冻结 | `CONTRACT.md` 冻结公开签名与语义 | P0 已起草（Service/Context/事件五模式/fiber/effect/isolate/config_schema） | 未与 rc13 对齐；未纳入 ai-dacao vendored Cordis 的形态映射 | P1-a：补 rc13 对齐矩阵 + 三形态映射后再冻结 |
| 内核抽包 | 抽出独立内核包，应用层留 `dse_core` | 无独立包；`runtime.py` 仍在应用包内；CONTRACT §0 已划边界 | 包边界已定义但未实施；包名决策被事实 1 推翻 | P1-c：包名拍板后抽包 |
| 兼容 shim | `dse_core.runtime` 保留 ≥1 大版本 | 不存在（尚无独立包） | 完全缺口 | 随抽包同批交付 shim + 回归 |
| 生命周期健壮化 | `fiber.dispose()` 单实例提前终止 + 子域递归；服务依赖顺序卸载 | P0 已实现同步 dispose / 无 owner 监听器回收 / 子域递归卸载 / 依赖顺序 setup | 仍是**同步**；无 rc13 的 `await()` / `update(config)` / `restart()` / 异步 disposer | P1 先冻结同步语义；异步单列为有意差异或 P5 专项，别混进来 |
| 事件五模式 | 五模式齐备 | `emit/parallel/serial/bail/pipeline` 全齐（P0 未动） | rc13 叫 `waterfall`（不是 `pipeline`）；rc13 `parallel` 返回 `Promise<void>`，本仓返回 list；rc13 有 `once`/`prepend`/`global` | 加 `waterfall` 别名；命名与返回类型差异写进对齐矩阵 |
| 插件模型 | Service 契约，第三方可注册 | `Service` 子类 + `inject` tuple + `config_schema` dict；第三方走"模块.类名" | rc13 是 `Component.Function/Constructor/Object` 三形态 + `Inject` 数组/对象 + `Config` StandardSchemaV1；ai-dacao vendor 又是 `fiber.provide/inject/effect` 属性式 | 只做**语义映射表**，不做三套兼容层（见 §2） |
| 插件发现 | P2 才做 entry point | 本仓仅 `dse.yml` 显式声明 | peasy-ai 已有 `easy_ai.plugins` entry point + 发现不执行/加载要信任（allowlist / `--trust`） | P1 先冻结"可信加载纪律"文本；entry point 实现留 P2，但对齐 peasy 口径 |
| 内核独立测试 | ≥30 且不依赖任何 dse 概念 | **0**：244 条测试全部经 `dse_core` 装配；P0 新增 18 条也带 dse 上下文 | 完全缺口 | 抽包后补 ≥30 内核单测 |
| 最小示例 | 内核包单独安装后启停 100 次无残留 | 未做 | 完全缺口 | 抽包后加 100 次启停压测 + `ctx.inspect()` 计数断言 |
| 对齐矩阵 | P4 交付《Cordis 对齐矩阵》 | 无 | 上游已锁 rc13，矩阵是 P1 冻结契约的前置 | 提前到 P1-a 产出 |

## 2. 三套运行时形态对照（rc13 / dse-core / ai-dacao vendor）

ai-dacao 的 `vendor/cordis/` 来自 `geohotstan/cordis-py`（Python 移植，版本 4.0.0，锁 commit `a3d0c17`，
见其 `VENDOR.md`）——**不是** cordiverse 官方 rc13，也不是本仓 runtime。它是 P1"接口对齐"必须面对的第三套形态。

| 能力 | Cordis rc13（官方 TS） | dse_core.runtime（本仓 P0） | ai-dacao vendor（geohotstan Python 4.0.0） | 对齐策略 |
|---|---|---|---|---|
| 注册入口 | `ctx.use()`（`plugin()` 标 deprecated） | `ctx.plugin()` | fiber 属性式 `fiber.provide` / `fiber.inject` | 本仓加 `use()` 别名、`plugin()` 保留；属性式记为「有意差异 + 映射说明」 |
| 组件形态 | Function / Constructor / Object 三种 | 仅 `Service` 子类 | Component 类 + 属性式注入 | 本仓子集明确化，不追三形态 |
| 声明依赖 | `Inject` = 数组或对象 | `inject: tuple[str, ...]` | `fiber.inject` 属性 | 保留 tuple；文档给出到数组形式的映射 |
| 配置校验 | `Config` = StandardSchemaV1 | `config_schema` = required/properties 子集 | vendor 自带配置体系 | 保留零依赖子集，标注有意差异 |
| 事件模式 | emit / parallel / serial / bail / **waterfall** | emit / parallel / serial / bail / **pipeline** | vendor EventsService | `waterfall` 作为 `pipeline` 别名；parallel 返回类型差异写明 |
| effect | 同步 + 异步 effect，`getEffects()` 元数据 | 同步 effect + disposer 逆序，无异步 | `FiberEffect` 属性式 | 同步语义冻结；异步留 P5 |
| fiber 状态 | PENDING/LOADING/ACTIVE/FAILED/DISPOSED/UNLOADING，含 `await()`/`update()`/`restart()` | PENDING→LOADING→ACTIVE/FAILED→UNLOADING→DISPOSED，`inspect()` 快照 | 自有 FiberState | 状态机语义对齐已够；控制面方法（`update/restart`）列为有意差异 |
| dispose | `Promise<void>`（可等待异步清理） | 同步、幂等、递归子域 | 属性式 fiber dispose | 异步可等待是核心差距，单独决策 |
| isolate | `isolate(name, label?)`，单名 + 标签 | `isolate(*names)`，多名 frozenset | `isolate(name)` | 多数场景可用；标签语义记为差异 |
| 服务查找 | `internal/get` 拦截、隔离边界截断 | `_resolve_service` 隔离名单不穿透 | vendor 自有 | 本仓 P0 已有回归，语义对齐 |

**结论**：三套形态不可能靠"改几个方法名"抹平。P1 的正确产物是**语义映射 + 有意差异清单**，
不是三套兼容层。rc13 是唯一锁定目标，vendor 只做映射说明（它是 ai-dacao 的既有依赖，不在本仓发版边界内）。

## 3. "回写"对象清单（ai-dacao 侧现状）

上游审计《peasy-ai / dse-core 引入可行性评估》（2026-11-21）的 P1 五项动作**当时全部落地**，
2026-12-05 由 commit `6347d80` 整体退役（提交说明只写"移除退役依赖、注销检查链、修硬编码路径"，
**未记录退役原因**——回写前需确认原因是否仍成立，别把已知问题复活）。

| 资产 | 现状 | 回写动作 |
|---|---|---|
| `packages/write/dse-content/` | ✅ 保留：6 个内容包 + `dse.yml` + `内容包规范.md` | 资产可直接复用，无需重造；先跑 `dse check/traverse/coverage` 复验 |
| `packages/write/tools/checkers/dse_check.py` | ✅ 保留：子进程调 `dse` CLI → checker_protocol JSON；退出码 0/1/2；按 `sys.executable` 定位同源 CLI | 复用；需按 P0 后的 CLI（`--allow-external-packs` 全局开关）复验 |
| `packages/write/tools/checker_protocol.py` | ✅ 保留：findings/severity/counts/artifacts/meta 协议 | 复用；`dse check` 退出码 1→ERROR、traverse 截断→WARN、coverage 缺来源→ERROR 的映射保持 |
| `tools/plugins/retired/18-checker-dse.mjs` | 退役归档，注释写明恢复方式 | `git mv` 回 `plugins/`，在 `tools/cordis.yml` 重新登记 `checker-dse` |
| `tools/cordis.yml` | `checker-dse` 已注销 | 恢复登记；注意与顶层 `stack/cordis.yml` 是两份不同配置树，别改错 |
| `packages/write/requirements.txt` | `dse-core==0.7.0` 已删，注释标"已退役依赖" | 按审计 §6.4 方案 A：独立 venv 装包，不破"核心内核零三方依赖"纪律 |
| `.github/workflows/ci.yml` | 注释"dse-core 已于 2026-12-05 退役，CI 不再安装" | 恢复 deep gate；缺失依赖必须报 ERROR，禁止静默 SKIP（廓者未名夜教训） |
| `tools/procedural/md2dse.py` | 转换器已移正 | 回写后验重复键检查 / ASCII slug / `state.initial` 推导三项（审计 D-2~D-5） |

## 4. provider 首版范围（从两份自研仓的现状推导，不再拍脑袋）

| 结论 | 依据 |
|---|---|
| **OpenAI 兼容 HTTP + 离线 stub，零厂商 SDK** | peasy-ai 已提供 `POST /v1/chat/completions`（SSE 流式）/`GET /v1/models`/`POST /v1/embeddings`；四仓体系的 `agent ai`/`agent tool` 已用 stdlib `urllib` 经该端点消费，不把 12 层内核拖进调用方进程。dse-core 照此办理即可，无需重复造 provider 生态 |
| provider 注册走 `self.effect` | CONTRACT §7 已记上游 `tools/llm` effect 契约；卸载 `ai-narrator` 时适配器/连接自动撤销 |
| 质量判定不交给 LLM 自评 | ai-dacao 的判别式质量模型走 `peasy.quality.v1`（manifest/classify/route 等六方法，金标门晋级）；AI 生成物仍必须过 dse 三道门 |
| AI 只产文本与静态 YAML 边，不产 `goto` | 保持 ROADMAP §0 确定性原则；生成物先落 `.draft.yml`，门禁全过才合并 |
| key 只读环境变量，不进仓/存档/telemetry | 沿用既有安全口径；stub 保证 CI 断网无密钥全绿 |

## 5. P1 重排建议（按全哥"现阶段需要回写与接口/插件对齐"调整）

| 序 | 阶段 | 产出 | 依赖 |
|---|---|---|---|
| P1-a | 契约冻结 + rc13 对齐矩阵 + 三形态映射 | 冻结版 CONTRACT.md、对齐矩阵（每项：已对齐/不适用/有意差异 + 理由） | 无；可立即做 |
| P1-b | 回写 ai-dacao 检查链 | 退役插件恢复、cordis.yml 登记、venv 隔离、CI deep gate 恢复、三道门复验 | 需确认退役原因是否仍成立 |
| P1-c | 内核抽包 + shim + 30 内核单测 + 100 次启停 | 独立内核包（**包名待拍板**）、`dse_core.runtime` shim、压测报告 | P1-a；包名拍板 |
| P1-d | provider 层（OpenAI 兼容 + stub） | provider 适配层 + `dse ai generate` draft 门禁 | P1-a/b；与 ROADMAP P3/P6 联动 |

**注意**：ROADMAP 原顺序是"抽包优先"，但现阶段真实痛点是回写与对齐；先抽包只会把接口分歧带进新包里。
P1-c 的独立包不影响 P1-a/b 的推进，可以并行准备但**不要在包名未定时发版**。

## 6. 待拍板（P1-a 不阻塞，P1-c 前必须给结论）

1. **内核包名**：`dse-core` 已占用且就是本仓的发行名；内核包另起什么名字？直接叫 `cordis-py`（仓库同名，PyPI 查询未见注册）还是别的（如 `dse-runtime`）？——此前"名字可用"的论证口径作废，需重新确认。
2. **rc13 异步语义的引入范围**：P1 只做语义映射 + 有意差异（推荐，保同步主循环），还是把 `effect` 异步化 / `fiber.update()` 等一并做进 P1（会牵动 15 插件与主循环）？
3. **回写边界与退役原因**：2026-12-05 退役的原始理由未在提交中记录；是全部恢复（含 CI deep gate），还是只恢复内容包检查、暂不上 CI？
