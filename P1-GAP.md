# P1 现状与方案差距分析（P1-GAP）

> 时点：2026-12-07（v2，按全哥三条纠正重写）｜性质：差距分析 + P1 范围界定，**不做跨仓改动**。
> **范围铁律**：本阶段只做 **cordis-py 仓本身**。`ai-dacao` / `peasy-ai` 只作为"全哥已有能力"的
> 参照（provider 形态、质量判定、插件纪律），**不在本阶段修改任何一行**。
> 事实口径：跨仓结论来自各仓 README / HANDOFF / 源码；本机数值一律标〔本机 @SIWPAN 时点〕。

## 0. 事实纠正（三条，已生效）

| # | 此前说法 | 纠正后 | 落地 |
|---|---|---|---|
| 1 | "PyPI 上 `cordis-py` 名字空着" | `cordis-py` 是**仓名**；PyPI 发行名是 `dse-core`（已发布 0.7.0，主页指向本仓）。内核独立包名由全哥定为 **DSEngine** | 发行名 `dse-engine`、导入名 `dse_engine`；2026-12-07 查 PyPI `dse-engine` / `dsengine` 均 404（可用） |
| 2 | "冻结语义契约、不追 rc；rc14 有意差异" | 上游**锁定 rc13**；**P1 就引入** rc13 的异步语义与 fiber 控制面 | 见 `CORDIS-RC13-MATRIX.md` |
| 3 | "回写 = 恢复 ai-dacao 的退役检查链" | **错**。回写指 **AI 回写内容**——把 AI 产出的内容写回内容包；**目前是只读**，没有写回通道 | P1-c 定义回写接口（draft → 门禁 → 合并），不动 ai-dacao |

> 上一版 P1-GAP 的"回写对象清单（ai-dacao 资产）"整节作废——那是"返场"，不是回写。

## 1. P1 方案要求 vs 当前现状

| 项 | P1 要求 | 当前现状（证据） | 差距 |
|---|---|---|---|
| 契约冻结 | `CONTRACT.md` 冻结签名与语义 | P0 草案已写；P1 需补异步/控制面/fiber 增量 | 差异步契约与 rc13 矩阵（本轮补齐） |
| 内核抽包 | 独立内核包，应用层留 `dse_core` | `runtime.py` 仍在应用包内 | 包边界已定义未实施；名字已定（DSEngine） |
| 兼容 shim | `dse_core.runtime` 保留 ≥1 大版本 | 不存在 | 随抽包同批 |
| 生命周期 | 单实例提前终止 + 子域递归 + 依赖顺序 | P0 已实现同步版（dispose/无 owner/递归子域） | **异步语义**（async_setup/adispose/异步 disposer）、fiber `await_/update/restart` 全缺 |
| 事件五模式 | 五模式齐备 | emit/parallel/serial/bail/pipeline 齐 | rc13 叫 `waterfall`；补别名即可 |
| 插件模型 | Service 契约可注册第三方 | `Service` 子类 + `inject` tuple + `config_schema` 子集 | rc13 Component 三形态/StandardSchemaV1 记为有意差异（不做兼容层） |
| 插件发现 | P2 做 entry point | 仅 `dse.yml` 显式声明 | P2，不在本轮 |
| 内核独立测试 | ≥30 条不依赖 dse 概念 | **0**（244 条全经 `dse_core` 装配） | 本轮补 |
| 最小示例 | 内核单独安装后启停 100 次 | 未做 | 本轮补压测 |
| **AI 回写内容** | 有写回通道（draft → 门禁 → 合并） | **只读**：`export-html`/`play`/`analyze` 都只读；生成侧只有 `dse new` 静态模板，无 AI 产物入口 | P1-c 定义并落地最小回写链路 |

## 2. 三套运行时形态对照（只作映射依据，不改对方的仓）

| 能力 | Cordis rc13（锁定目标） | dse_core.runtime（P0） | ai-dacao vendor（geohotstan py 4.0.0，仅参照） |
|---|---|---|---|
| 注册入口 | `ctx.use()`（`plugin()` deprecated） | `ctx.plugin()` | fiber 属性式 `provide/inject/effect` |
| 组件形态 | Function / Constructor / Object | `Service` 子类 | Component 类 + 属性式 |
| 依赖声明 | `Inject` 数组或对象 | `inject: tuple[str, ...]` | `fiber.inject` |
| 配置 | `Config` = StandardSchemaV1 | `config_schema` 子集（required/properties） | 自带配置体系 |
| 事件 | emit/parallel/serial/bail/**waterfall** | emit/parallel/serial/bail/**pipeline** | EventsService |
| effect | 同步 + 异步，`getEffects()` 元数据 | 同步 + 逆序回滚 | `FiberEffect` |
| fiber | `await()/update(config)/restart()`，`dispose(): Promise<void>` | 状态快照 + 递归 dispose | 自有实现 |
| isolate | `isolate(name, label?)` | `isolate(*names)` | `isolate(name)` |

**P1 采纳**：`use()` 别名、`waterfall` 别名、异步 effect/adispose/astart、`fiber.await_/update/restart`、单实例 `dispose_fiber`。
**P1 记为有意差异**：Component 三形态、StandardSchemaV1、`isolate(name,label)` 的标签语义、`std:` 命名空间（rc14，不追）。

## 3. "回写"的真实含义：运行时命令接口，不是离线造包

**现状（只读）**：AI 侧对本仓内容只有读取能力——`check/traverse/coverage/graph/export-html` 全是只读消费；
`dse new` 只是静态模板，没有 AI 产物落盘通道。

**真实形态（`dict-scene-engine@python`，commit `d1a538b` 已实证）**：
AI 回写是**运行时接口**——第三方插件监听 `engine/command`，收到 `ai <提示>` 后调
OpenAI 兼容端点生成，把结果写进 `state["ai.last"]`，后续场景用 `{ai.last}` 插值读取；
`reroll/重写` 用上一条提示重生成；端点挂了只提示、不崩。

```
玩家输入 ai <提示> ──▶ engine/command 拦截（逆注册序）
                    ──▶ 插件调 OpenAI 兼容端点（urllib，零依赖）
                    ──▶ state["ai.last"] = 生成文本
                    ──▶ 后续场景 {ai.last} 插值 / reroll 重写
```

**为什么必须是命令式**：`scene.schema.json` 随包发布且只读，`mode` 枚举只允许
`normal/battle/trade/diary/dialogue`，自定义字段被 `additionalProperties: false` 拒。
**改 schema 不可接受**，所以正确的缝是 `engine/command` + `state`，不是新增 mode、不是改引擎。

**P1-c 的交付因此收敛为"接口契约 + 契约测试"，而不是往核心里塞一个 AI 插件**：
- 钉住：`模块.类名` 第三方插件加载、`engine/command` 逆注册序拦截、`state.set/get`、
  `{path}` 插值、provider 失败降级——见 `tests/test_ai_interface.py`；
- provider 形态：OpenAI 兼容 HTTP（`/v1/chat/completions`）+ 离线 stub，零厂商 SDK；
- **不交付**：新增 mode、schema 扩展、内置 `ai` 插件形态。

**离线造包（PackSpec → .draft.yml → 六门禁）降级为 A1 后续能力**，不是 P1-c 主路径；
若将来要做，仍受"AI 不产 `goto`、只产静态边"约束。

## 4. provider 形态（参照 peasy-ai 的现有能力，不在本仓引入其代码）

- peasy-ai 已提供 `POST /v1/chat/completions`（SSE）/`/v1/models`/`/v1/embeddings`，
  且其 `agent ai` 用 stdlib `urllib` 消费——证明"OpenAI 兼容 + 零 SDK"路线在本机生态可行；
- 本仓 provider 只实现**客户端侧最小子集**：`chat(messages, stream=False)` + SSE 解析 + 超时/重试 + stub；
- 质量判定不外包给 LLM：生成物仍由 dse 三道门裁决；外部质量模型（可选）只作为宿主侧附加检查。

## 5. P1 重排（范围收敛为 cordis-py）

| 序 | 阶段 | 产出 | 验收 |
|---|---|---|---|
| P1-a | 契约冻结 + rc13 矩阵 | `CORDIS-RC13-MATRIX.md`、CONTRACT 增补异步/控制面 | 每条：已对齐/不适用/有意差异 + 理由 |
| P1-b | DSEngine 抽包 + 异步生命周期 | `src/dse_engine/`、`dse_core.runtime` shim、async_setup/astart、异步 effect/adispose、fiber `await_/update/restart`、单实例 dispose | 244 基线不降 + 内核单测 ≥30 + 100 次启停无残留 |
| P1-c | AI 回写接口（命令式） | 契约测试（第三方插件 / engine/command / state 回写 / 插值 / 降级）+ provider 形态说明 | `tests/test_ai_interface.py` 全绿；真实插件（dict-scene-engine@python `d1a538b`）在 P1 内核上可跑 |
| P1-d | 收尾 | 文档回填、CHANGELOG、版本决策 | 全量门禁 + 构建 |

> P2（SDK/entry point）、P4（对齐矩阵扩展）、P5（多会话）、P6（运行时 AI 插件）仍按 ROADMAP，
> 但 P1-c 会把"回写"所需的**接口与 stub**先落地，避免后面再改契约。

## 6. 已裁决与遗留

**已裁决（2026-12-07）**
1. 内核包名 = **DSEngine**（dist `dse-engine`，import `dse_engine`；PyPI 未注册）。
2. rc13 异步语义 **P1 就引入**（不等 P5）。
3. 回写 = **AI 回写内容**；现阶段只读，需要写回通道。
4. 范围 = **只做 cordis-py**；ai-dacao / peasy-ai 仅作能力参照。

**已决（P1-d，2026-12-07）**
- 回写接口不做 `dse ai generate` 离线造包；PackSpec 附录保留为 A1 后续，不占 P1 主线。
- 发行形态：当前保持**单发行物**（dse-core 内含 dse_engine），内核独立 wheel 由
  `scripts/build_kernel_wheel.py` 按需产出并验证；**正式发 `dse-engine` 留到 0.8.0 发版窗口**，
  届时 dse-core 改为声明依赖 `dse-engine`（双包 lockstep，见 STATUS §6）。
