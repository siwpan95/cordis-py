# dse-core 现状（STATUS）

> **口径约定**：本文件是当前开发状态的单一事实源。[PLAN.md](PLAN.md) 为历史立项/发布实录（归档不改），
> [ROADMAP.md](ROADMAP.md) 为 P0–P8 三主线路线，[CONTRACT.md](CONTRACT.md) 为内核契约草案，
> [P1-GAP.md](P1-GAP.md) 为 P1 现状/方案差距与回写对象清单。
> 文中「跨机通用」项来自仓库内容本身；「本机时点」项仅在标注 `@SIWPAN` 时成立，
> 换机 / 换运行时版本 / 重装机后须现场复测。命令示例中的 `<PYTHON>` 指任意满足 `requires-python` 的解释器。

## 1. 身份与版本

| 项 | 值 | 性质 |
|---|---|---|
| PyPI 发行名 / 导入名 / CLI | `dse-core` / `dse_core` / `dse`（**已发布 1.0.0**；`cordis-py` 是仓名不是包名） | 跨机通用 |
| 当前版本 | 1.0.0（PyPI latest = `pyproject.toml` = `sdk.__version__` 三处对齐） | 跨机通用（时点：2026-12-07） |
| v0.7.0 annotated tag | 指向 `49af9ce`（历史版本，保留） | 跨机通用（git 对象） |
| v1.0.0 annotated tag | 指向 `2cecb92`（1.0.0 首发提交） | 跨机通用（git 对象） |
| 独立内核包 | `dse-engine 0.1.0` 已首发 PyPI（同源代码；`dse-core` 仍内置 `dse_engine` 保证一步安装） | 跨机通用 |
| 分支 | `p1-core-engine`（与 origin 同步） | 跨机通用（git 状态） |
| 许可 / Python | MIT / `>=3.10` | 跨机通用 |
| 运行时依赖 | PyYAML + jsonschema（dev 另需 pytest / build / twine） | 跨机通用 |

## 2. 基线与质量门

| 项 | 值 |
|---|---|
| pytest | **444 passed**（226 基线 + 18 P0 + 37 内核 + 17 SDK + 2 AI + 15 S1 + 22 P3 + 18 P4 + 20 P5 + 32 P6 + 20 P7 + 17 P8） |
| 内核包（P1） | `src/dse_engine/`（DSEngine，零 dse 依赖）；`dse_core.runtime` 为兼容 shim |
| selfcheck | 6/6 `[ok]`（无头：AST 白名单 / 状态契约 / 图分析 / manifest / 脚本 e2e） |
| `dse check` | 7 场景 / 3 结局（可达 3），退出码 0 |
| `dse traverse` | 访问 7 场景 / 9 边 / 3 结局 / 39 条完整路径，1 条预期截断（start 自环） |
| `dse coverage` | 3 结局全 `[T]`，缺来源 0，退出码 0 |
| 插件 / CLI | 16 个内置插件（P6 `ai-narrator`）/ 19 个 CLI 子命令（P7 `serve`） |

复现命令（仓库根目录执行；`<PYTHON>` 他机按自身解释器替换）：

```bash
PYTHONPATH=src <PYTHON> -m pytest -q
<PYTHON> selfcheck.py
PYTHONPATH=src <PYTHON> -m dse_core.cli check
PYTHONPATH=src <PYTHON> -m dse_core.cli traverse
PYTHONPATH=src <PYTHON> -m dse_core.cli coverage
bash scripts/ci.sh          # 本地完整流水线（含 build + twine check + 版本三方核对）
```

> 本机时点 `@SIWPAN`：主力解释器为 `E:\Python314`（Python 3.13.14）。
> 该机全局 site-packages 装有 hydra/omegaconf，会在 Python 3.13 上被 pytest 插件自动加载并报
> `No module named typing.io`；与本仓无关，跑测试时设 `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1` 即可。
> CI 脚本已内置该变量，他机若无此问题亦无副作用。

## 3. P0 地基加固（本轮完成）

| 项 | 修复 | 验证 |
|---|---|---|
| 盘点 B1 | 内容包 / 存档目录路径白名单统一上移到 `loader.resolve_pack_path()`；`--allow-external-packs` 与 `DSE_ALLOW_EXTERNAL_PACKS=1` 为显式逃生口 | 越界必须失败 / 开关生效，4 条用例 |
| 盘点 B2 | `save` 对 `achievements` 改软依赖（仿 `migrator()` 范式） | 仅启用 `save` 的工程可装配、可存取，2 条用例 |
| 盘点 B3 | 表达式节点/深度/字面量/幂指数/幂结果五重上限；属性访问限定命名空间链 | `9**9**9` 快速拒绝；`'x'.upper` 拒绝；正常表达式不受影响，5 条用例 |
| 盘点 B5 | `Context.dispose()` 回收无 owner 监听器 + 递归卸载隔离子域 + 层级登记；`dse play` 清理 `DSE_INPUT` | 监听器归零 / 子域终态 / realm 深度 / 环境变量，4 条用例 |
| 盘点 A1–A7 | Node 版状态统一为「已归档」；PLAN 归档化 + 头部状态更新 + 重复段删除；CLI 清单 15 命令；上手示例换 starter 实测剧本；schema/config 旧名清理；license 改 SPDX + 补 3.14 classifier | 文档与实现逐条对齐 |
| CI | Gitee Go `.workflow/` + 本地等价 `scripts/ci.sh`：pytest → check → traverse → coverage → build → twine check → 版本三方核对 | 见 §4 状态 |

## 4. CI 状态

- `.workflow/MasterPipeline.yml` / `BranchPipeline.yml` 已入仓，按 Gitee Go 官方 `pythonbuild@1` 样例编写。
- **Gitee Go 已开启**（全哥 2026-12-07 告知）；首次流水线运行结果待核验，本地等价入口 `bash scripts/ci.sh` 无需平台即可跑。
- 版本三方核对脚本 `scripts/check_version.py`：比对 `pyproject.toml`、`sdk.__version__` 与最新 annotated tag，任一不一致退出码 1。
- 门禁本身离线可跑；首次安装依赖需 pip 能访问索引（OpenAI key / 任何密钥均不进入 CI）。

## 5. 已知边界（跨机通用）

- `traverse` 对 `mode != normal` 场景只验证静态出边结构，不结算 combat/trade/diary/dialogue 插件逻辑；`coverage` 对该类场景的口径是结构可达。
- HTML 导出沿用「信任内容包表达式」模型（浏览器端 JS `Function` 求值），导出第三方内容前需人工审阅。
- AI 尚未接入运行时；ROADMAP 的 A 线四层均为后续阶段。
- 0.x 内保持 `from dse_core import ...` 与既有 15 个 CLI 命令语义不回退（`plugin` 为新增）；破坏性变更只放 1.0 并附迁移脚本。

## 6. 下一步与已定口径

> **范围**（全哥 2026-12-07）：只做 **cordis-py 仓本身**；ai-dacao / peasy-ai 仅作能力参照。
> 差距、三套运行时形态对照、P1 重排见 [P1-GAP.md](P1-GAP.md)，rc13 逐条结论见 [CORDIS-RC13-MATRIX.md](CORDIS-RC13-MATRIX.md)。

**已裁决**
1. 内核包名 = **DSEngine**（发行名 `dse-engine`、导入名 `dse_engine`；2026-12-07 PyPI 404 可用）。
2. 上游锁定 **rc13**；**P1 就引入**异步语义（`async_setup/adispose`、异步 disposer、`fiber.await_/update/restart`）。
3. **回写 = AI 回写内容**（当前只读，无写回通道）；P1-c 落最小链路：`PackSpec → .draft.yml → 六门禁 → 合并`。
4. **provider 首版** = OpenAI 兼容 HTTP + 离线 stub，零厂商 SDK；不外包质量判定给 LLM。

**P1 进展**
- ✅ P1-a 契约冻结：CONTRACT 增补 `use/waterfall/once`、异步生命周期、Fiber 控制面；rc13 矩阵入仓。
- ✅ P1-b 内核抽包：`dse_engine` + shim + 37 条内核独立测试 + 100 次启停压测。
- ✅ P1-c AI 回写接口实证：契约钉在 `tests/test_ai_interface.py`（第三方插件 / `engine/command` /
  `state` 回写 / `{path}` 插值 / 降级）；用 `dict-scene-engine@python` 的真实 `plugins/ai_gen.py`
  （commit `d1a538b`）在 P1 内核上实测：`ai <提示>` 生成并回写、`reroll` 重写、端点不可用仅提示不崩。
- ✅ P1-d 收尾：README 第三方插件/AI 回写作者指南、`CHANGELOG.md`、
  内核独立 wheel 构建与验证（`scripts/build_kernel_wheel.py`，100 同步 + 20 异步启停零残留）。
- **版本决策（1.0.0 已执行）**：`dse-core 1.0.0` 仍内含 `dse_engine` 两个顶层包，
  保证 `pip install dse-core` 一步可用；`dse-engine 0.1.0` 作为独立包同步首发 PyPI
  （同源代码）。后续版本再评估让 `dse-core` 声明依赖 `dse-engine`、去掉内置副本。

**P2 进展（已完成）**
- ✅ P2-a 插件 SDK 骨架：`dse plugin new` 脚手架（插件 + 测试 + dse.yml/entry point 片段）；
  entry point 组 `dse_core.plugins` 发现（`doctor` 列出，加载失败记问题不静默）。
- ✅ P2-b 15 个内置插件全部补 `config_schema`（默认值与代码隐式默认一致，类型错误在 `ctx.start()` 前报错）；
  伪造 dist-info 的 entry point 发行物在子进程里被真实发现、doctor 列出、`play` 装配并执行 setup。
- ✅ P2-c `doctor` 静态配置校验：类型/枚举/缺键错误不必等 `ctx.start()`，doctor 直接点名退出码 1。
- `tests/test_plugin_sdk.py` 17 条（P2 验收要求 ≥15）。

**S1 进展（已完成）**
- ✅ 模板 7→12：puzzle / achievement-pack / i18n-pack / telemetry-pack / ai-scene；
  `dse new --list` / `--dry-run`，生成后自动装配所需插件（含最小配置）并跑 check + doctor。
- ✅ 声明位：`pack.modes` / `requires.plugins` / `requires.state` 类型校验；
  check/doctor 双向核对（缺装/缺状态字段 → 错误；已装未使用 → 警告）。
- ✅ 修复 P11 遗留：`traverse` 现在模拟 `visits` / `onEnter` / `onExit` 的状态结算
  （此前只调 `render()`，依赖 visits/onEnter 的分支会被误判死路）。
- 5 个新模板均通过 check / doctor / traverse / coverage；`tests/test_templates_s1.py` 15 条。

**P3 进展（已完成）**
- ✅ `PackSpec` 契约（`spec.py`）：id/name/targetScenes/tone/state/endings/requires/seed，
  校验含"结局 id 不能撞生成器中间场景 s<数字>"。
- ✅ Provider 三实现：离线 `stub`（同一 spec+seed 结构可复现）/ `openai` / `local`
  （后两者 OpenAI 兼容 HTTP，零 SDK、零新增依赖；key 只读 env）。
- ✅ `dse ai generate`：扫描 + 六道门禁（validate_pack / validate_scenes / find_dangling /
  check / traverse / coverage）全过才合并；失败不落盘，`--force` 只写 `.drafts/`；
  100 场景包实测过门并精确生成 100 个场景。
- ✅ `dse explain`（确定性人话+修复建议）、`dse ai test`（shortest_path → 可执行脚本）、
  `dse ai i18n`（增量翻译、保留已译值）、`dse analyze --summary`。
- `tests/test_ai_p3.py` 22 条；全链路断网无密钥可跑（stub）。

**P4 进展（已完成）**
- ✅ 对齐矩阵扩展：`CORDIS-RC13-MATRIX.md` 增「P1/P4 引入项 → 代码/测试映射」与
  「上游升级吸收流程（五步，未走完不得改公开 API）」。
- ✅ 可选 reactive 装配（`Context(reactive=True)`，默认关闭）：`uninstall_fiber` 先级联卸载
  依赖者（叶→根）、再卸目标；`reinstall_fiber` 按拓扑序恢复并保留配置。
- ✅ `dse inspect --json`：实时 fiber 快照机读；`dse doctor --live`：真正装配并显示实时 fiber 态。
- ✅ 错误定位：YAML 语法错误带 `file:line:column`；插件配置错误带 `dse.yml:<行号>`；
  开局入口校验（`--entry` / `engine.entry`）附相近候选。
- `tests/test_p4_alignment.py` 18 条；既有无改动的示例工程仍可启动。

**P5 进展（已完成）**
- ✅ 事件命名空间：`isolate(..., events=True)` 独立总线（默认共享，嵌套继承最近隔离祖先）；
  10 会话并发状态隔离（Counter 10×100 次 + 真实 StateService 5 会话）100% 通过。
- ✅ GC：无 owner 监听器按域回收；100 次会话启停零残留；子域 dispose 后 weakref 可回收。
- ✅ 可观测：`log_format="json"`（stderr、stdout 仍只放数据）、`enable_trace(events, sample)`
  环形缓冲 2000 条、`dse inspect --json` / `doctor --live`。
- ✅ 性能基线：`scripts/bench_runtime.py`（1000 场景，含装配/check/traverse/dispose），纳入 CI
  （`SKIP_BENCH=1` 可跳）。
  〔本机 @SIWPAN 2026-12-07〕装配 0.42s / check 0.83s / traverse 0.61s / dispose <0.01s；
  visited 1000、truncated 0、errors 0。换机/换版本须现场复跑，不得当通用结论。
- `tests/test_p5_runtime.py` 20 条；traverse 默认步数上限 500→5000（按 max_steps 临时抬递归上限）。

**P6 进展（已完成）**
- ✅ `ai-narrator` 内置插件接管 `mode: ai-dialogue`；schema 新增 `AiDialogue`
  （`fallback` 必填，`onEnd`/`maxTurns`/`stateKey` 可选）；模式表补 `block: aiDialogue` 映射。
- ✅ **AI 只产文本，不产 goto**：`onEnd` / `fallback` 两条静态边参与 check/traverse/coverage；
  traverse 对 AI 模式沿用「静态出边 + 不结算插件」口径。
- ✅ provider 注册走 `self.effect`（卸载即撤销 provider/缓存）；stub / OpenAI 兼容；
  预算 / 超时 / 失败 / 空响应 → `ai/fallback` 事件 + 静态兜底场景；
  缓存 + seed 可复现；PII（手机/邮箱/身份证）provider 层清洗；IO `stream()` 契约。
- ✅ 对话结果写 `ai.last`，最近 6 行写 `ai.summary`（随档）。
- `tests/test_ai_narrator.py` 32 条；用真实引擎实测正常对话与端点故障降级。

**P7 进展（已完成）**
- ✅ IO 契约扩展：`stream / render_choice / async_ask / session_bind`，`ConsoleIO` 默认实现、
  `BufferIO` 供宿主使用，旧接口不变。
- ✅ 三端骨架：HTTP API（`POST /run`）、SSE Web（`GET /events` + 最小页面）、
  Discord 适配器（格式/解析/运行，不接网关、不内置 token）；`dse serve` 一条命令起服务。
- ✅ 会话管理复用 P5 isolate：每会话独立 scenes/state/engine + 事件命名空间；
  宿主指南 `docs/HOSTING.md`（IO 替换 / 插件注册 / 存档目录）。
- ✅ 四端对照：同一内容包 + 同一脚本，Console / API / SSE / Discord `final_scene` 完全一致。
- `tests/test_host_p7.py` 20 条。

**P8 进展（已完成并发布 1.0.0）**
- ✅ `export-html --ai`：默认导出仍是零依赖静态单文件（字节级不加 AI 代码）；
  `--ai` 才追加可选面板，密钥运行时自填、**不内嵌 HTML**、AI 输出**不参与流转**；
  无 key / 端点不可用时降级为静态阅读。
- ✅ 文档：`docs/AI-GUIDE.md`（三层 AI 与信任边界）、`docs/RELEASING.md`（发版仪式 + 待授权清单）；
  README 命令清单 19 / 架构含 `host/`；pkm 资产补齐；classifier 升 Beta（3.14 已有）。
- ✅ **1.0.0 已发布（2026-12-07）**：
  - PyPI `dse-core 1.0.0`（wheel + sdist）、`dse-engine 0.1.0`（wheel）均已上线；
  - annotated tag `v1.0.0` 指向 `2cecb92`；Gitee Release：
    https://gitee.com/siwpan/CORDIS-PY/releases/tag/v1.0.0
  - 干净 venv 从 PyPI 安装通过：`dse --version` = 1.0.0、示例 check/play 通过；
    内核包独立安装 100 次启停零残留。
- 测试 427→444（9 条导出 + 8 条收官一致性）。

**流程状态**：P0 / P1 / S1 / P2 / P3 / P4 / P5 / P6 / P7 / P8 全部完成；
1.0.0 已发版（PyPI 双包 + Gitee Release + tag）。

> **回写口径（纠正）**：不是离线造包，也不是恢复 ai-dacao 集成；是**运行时命令接口**——
> 第三方插件调 provider → 写 `state` → 内容用 `{path}` 插值。schema 随包只读，
> 所以绕开 schema 走 `engine/command` 是正确的缝（见 CONTRACT §9）。
