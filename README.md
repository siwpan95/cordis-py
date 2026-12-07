# dse-core · 字典场景引擎（Python 版）

## 仓库角色定位（投资组合分级 ①）

> 本仓在 siwpan 投资组合（D:/projects/repos，共 133 仓）中定级为 **① 核心推进**，领域 **游戏引擎/框架**，定位 **引擎平台层**。
> **角色**：dse-core 的 Python 版场景引擎内核，随 dse-core 维护。
> **维护策略**：① 核心推进——持续投入、不允许冻结；随所属收敛点 / 流水线长期演进。
> 投资组合统一分级索引（多机可查）：[组合分级决策索引 · allin 事实源](https://gitee.com/siwpan/allin/blob/master/docs/事实源/组合分级决策索引.md)。

> Dictionary Scene Engine —— 场景即字典，能力即插件。
> 本仓库是引擎的 **Python 原生实现**（cordis-py）。Node/Cordis 版原为 Gitee 姊妹仓库
> `siwpan/dse-core`，**2026-12-01 已并入 `novel-generator` 作只读历史归档
> （`dse-js-legacy/`，见 [novel-generator](https://gitee.com/siwpan/novel-generator)）后删除远端与本地**。
> 立项计划书见 [PLAN.md](PLAN.md)。

[![PyPI](https://img.shields.io/pypi/v/dse-core)](https://pypi.org/project/dse-core/)
[![Python](https://img.shields.io/pypi/pyversions/dse-core)](https://pypi.org/project/dse-core/)
[![License](https://img.shields.io/pypi/l/dse-core)](https://pypi.org/project/dse-core/)

**PyPI**：<https://pypi.org/project/dse-core/> ｜ **发行名 `dse-core` / 导入名 `dse_core`**
（连字符 vs 下划线；CLI 命令是 `dse`。⚠ 别和 Gitee 上的 Node 版仓库 `siwpan/dse-core` 弄混 ——
**PyPI 上的 `dse-core` 就是本仓**，见 `pyproject.toml` 的 `name`。）

> **版本已对齐（2026-12-07）**：`pyproject.toml` = `dse_core.__version__` = **1.0.0**（P0–P8 首发）。
> PyPI: https://pypi.org/project/dse-core/1.0.0/ ·
> Gitee Release: https://gitee.com/siwpan/CORDIS-PY/releases/tag/v1.0.0
> 历史漂移与补发版过程见 [PLAN.md §7.4](PLAN.md)；发版前用 `importlib.metadata.version("dse-core")` 与 PyPI JSON API 双向核对。
> 当前开发状态 / 质量门 / 已知边界见 [STATUS.md](STATUS.md)；后续三主线路线见 [ROADMAP.md](ROADMAP.md)。

## 0.7.0 · P12：实战反哺的五项通用能力

> 来源：`skyrim-lifeline`（109 场景 / 8 结局）作为实战样本时暴露的五个坑。
> 全部为**可选配置**，未声明时行为与 0.6.0 完全一致。

| 能力 | 声明位置 | 解决什么 |
|---|---|---|
| 数值护栏 `bounds` | `state.config.bounds` | 通关路径出现 `hp=-38 / soul=-22 / trust=129`；按 `[min,max]` 自动钳制，`max` 可引用另一字段路径 |
| 失败分支 `fatal` | `state.config.fatal` | 资源耗尽却仍能走到真结局；`when` 命中即正规改道到死亡场景，目标场景自身不重触发 |
| 战斗随机源统一 | 无配置，自动 | `combat` 原用全局 `random.random()`，固定 `engine.seed` 仍不可复现；改走 `engine.rng` |
| 入口隔离 | 无配置，自动 | `create_engine(entry=)` 原写 `DSE_ENTRY` 且不清理，fuzz 起步会污染后续 e2e 回放 |
| 阅读版出口 | 无配置，自动 | `export-html` 遇到 12 个 `battle/trade/dialogue/diary` 场景直接「到此为止」；改为按 `onWin/onLose/onFlee/onEnd/onExit` 生成只读出口 |

```yaml
# dse.yml 节选 —— 数值全部收敛在装配点，不必在每个 onEnter / do 里手写 min/max
- id: state
  config:
    initial: { hp: 20, maxHp: 20, warmth: 78, trust: 40, soul: 10 }
    bounds:
      hp:     { min: 0, max: maxHp }   # 上限跟随 maxHp
      warmth: { min: 0, max: 100 }
      trust:  { min: 0, max: 100 }
      soul:   { min: 0, max: 10 }
    fatal:
      - { when: 'warmth <= 0', goto: end-frozen }
      - { when: 'hp <= 0',     goto: end-dead }
      - { when: 'soul <= 0',   goto: end-refused }
```

`apply()` / `restore()` / `reset()` 之后都会自动钳制，变更记录里的 `to` 是钳制后的值；
钳制时广播 `state/clamped(path, from, to)`，失败改道广播 `state/fatal(from_scene, to_scene)`。
单文件 HTML 播放器内嵌同一套 `bounds` / `fatal` 口径与「阅读版」出口，
但**阅读版不结算插件逻辑**，完整可玩入口仍是 `dse play`。

> `fatal.goto` 目标建议在场景图里已有静态入边（例如结局闸门的一条选项），
> 否则 `dse check` 会把它判成不可达 —— 失败边是运行时边，静态图看不到。

## 30 秒上手

```bash
pip install dse-core      # 从 PyPI 安装（开发安装见文末）
dse play                  # 玩自带示例内容包（战斗线最小可玩版）
dse play --input "2"      # 脚本模式：回屋线走到结局 inn-wait 后自动退出（CI 友好）
dse scenes                # 列出场景
dse packs                 # 列出内容包（manifest / 依赖声明）
dse check                 # 静态校验内容（Schema / 悬空跳转），有问题退出码 1
dse traverse              # 动态遍历：真的跑引擎走遍全图，执行每条 goto 边/效果/条件
dse coverage              # 结局覆盖门：每个结局须有 traverse(T) 或 e2e(E) 来源，双缺退出码 1
dse doctor                # 体检 + 内容模式 vs 已装插件交叉核对
dse saves                 # 离线列出存档位
dse new --list                   # 12 个内容模板（puzzle/achievement/i18n/telemetry/ai-scene…）
dse new my-pack --template puzzle   # 生成包 + 自动装配所需插件 + 跑 check/doctor
dse graph --format mermaid       # 导出场景图（Mermaid / DOT，Twine 图谱的 CLI 对应物）
dse test --script "1,1,a,a,a,a,2" --expect-scene end-hero   # 战斗线脚本回归（7 步，实测到真结局）
dse export-html -o game.html     # 导出单文件 HTML 播放器（双击即玩；默认零依赖静态版）
dse export-html -o game.html --ai  # 追加可选 AI 续写面板（密钥运行时自填，不内嵌、不参与流转）
dse ai generate spec.yml --root .   # PackSpec → 扫描/六门禁 → 合并（坏包不落盘）
dse explain                      # 门禁报错翻成人话 + 修复建议
dse ai test --root .             # 从场景图生成 dse test 脚本骨架
dse ai i18n --locale en-US --root .  # 增量翻译（stub 断网可跑）
dse inspect --json               # 实时 fiber 快照（机读，供编排/巡检）
dse doctor --live                # 真正装配一次并显示实时 fiber 状态
dse serve --port 8765            # HTTP API + SSE Web 宿主（浏览器打开 http://127.0.0.1:8765/）
```

以上命令全部针对**包内自带 starter 示例**实跑核对过；换用自己的工程时把示例剧本替换为内容包里的真实选项序列。

自带示例工程随包发布（`src/dse_core/example/`）：在含 `dse.yml` 的目录里
运行 `dse play` 玩你自己的工程，否则玩包内示例。

### 两道内容门：check 管结构，traverse 管跑得通

`dse check` 是**静态**的（毫秒级）：看 Schema、看悬空跳转、看图的连通性，**不执行**任何条件或效果。
`dse traverse` 是**动态**的（秒级）：真的把引擎跑起来，在每个场景用当时的真实状态求值条件、
执行效果、跟随实际跳转。两者抓的问题不重叠：

| 问题 | `dse check` | `dse traverse` |
|------|:--:|:--:|
| 悬空跳转、Schema 不符 | ✅ | — |
| 条件表达式写炸（求值抛异常） | ❌ | ✅ |
| 选项条件恒假，场景实际是死路 | ❌（结构上边是通的） | ✅ |
| 新加了结局但没有任何路径能到 | ❌ | ✅（配合 `dse coverage`） |

```bash
dse traverse --json                       # 结构化输出，便于 CI 解析
dse coverage --e2e end-secret             # 声明某个结局已由 e2e 用例覆盖（可重复）
```

`traverse` 会从 `entry` 做 DFS，用 `state.snapshot()/restore()` 隔离分支，结束后还原现场 ——
**只读操作，不留副作用**。时间循环内容（`@loop`）靠 `--max-revisit`（缺省 3）与
`--max-steps`（缺省 500）收敛，撞限的分支会如实报「截断」而不是静默跳过。

## 内容包 = 数据，不是代码

与 Node 版最大的差异：内容包是 **YAML 数据文件**，不是可执行模块。
条件表达式经 **AST 白名单求值**（仅比较/布尔/算术/下标，禁调用、禁下划线属性）——
不需要 import 任何用户代码，也没有 `new Function`。

```yaml
# content/starter.yml（节选）
pack:
  id: starter
  name: 启程
  entry: start
scenes:
  start:
    title: 村口 · 启程
    text: '天没亮透……三条路摆在你面前。'
    choices:
      - { text: '往北进山', do: { 'flags.starter.mountain': true }, goto: forest }
  forest:
    text: '……一只独眼狼从阴影里站起来。'
    choices:
      - { text: '拔剑', goto: wolf-fight }
  wolf-fight:
    mode: battle                      # 非 normal 模式由能力插件接管
    battle: { enemy: wolf, onWin: forest-win, onLose: forest-lose, onFlee: start }
```

P6 叙事增强（对标 Ink/Twine）：

```yaml
scenes:
  crossroad:
    text: '两条路摆在你面前。'
    onEnter: { visits: +1 }             # 进入时执行（已有）
    onExit: { gold: +10 }               # P6：离开场景时结算，先于新场景 onEnter
    extraText:                          # P6：条件文本段，求值为真才拼接
      - if: 'flags.met_wolf'
        text: '你认得林间那道爪痕。'
    choices:
      - text: 掷命运硬币                 # P6：加权随机跳转
        goto:
          - { to: lucky, weight: 1 }
          - { to: unlucky, weight: 3 }
```

加权随机的确定性来源：`dse.yml` 里 `engine.config.seed` 固定后结果可复现
（测试 / CI 友好）；缺省真随机。rng 状态不入存档，读档后重新洗牌。

P8 叙事结构（对标 Ink tunnels / 一次性选项 / 访问计数）：

```yaml
scenes:
  plaza:
    text: '这是你第 {visits.plaza} 次站在这里。'   # visits 内建计数，先于 onEnter
    choices:
      - text: 逛商店
        goto: { call: shop }       # tunnels：压栈跳转，可复用内容块
      - text: 看一眼告示牌
        once: true                 # 选过即消失；once: <key> 自定义稳定键（推荐）
        do: { gold: +1, emit: notice/read }   # emit：事件桥接宿主插件，不写状态
        goto: plaza
  shop:
    text: '老板：随便看。'
    choices:
      - { text: 离开商店, goto: '@return' }    # 弹栈返回调用点；空栈响亮报错
```

`once` 记录于 `state.onceSeen`，随存档持久化；`@restart` / `@loop:` 会清空
调用栈与 once 记录（全量重置语义）。

P9 体验与数据（文本变体 / 回滚 / 埋点分析）：

```yaml
scenes:
  hall:
    text: '兜底文本'
    variants: ['大厅空荡荡的。', '大厅里点起了灯。', '大厅传来回声。']
    variantMode: cycle        # 按 visits 轮转；shuffle = 随机（seed 可复现）
```

- **rollback**：游戏内输入 `rollback [n]`（别名 `rb`/`back`）回退 n 个选择点。
  历史快照栈上限 `engine.config.maxHistory`（缺省 50）；语义是时间回溯
  （重进场景会再跑 visits/onEnter，净效果与「未曾离开」一致）；历史属会话，
  读档后清空。导出的 HTML 播放器自带「↩ 回滚一步」按钮。
- **telemetry 埋点**：dse.yml 加 `- id: telemetry` 后，游玩过程的事件
  （会话/进场景/选项/结局）JSONL 落盘 `telemetry.jsonl`（限工程目录内，
  `DSE_TELEMETRY=0` 一键关闭）；`dse analyze` 输出场景访问 Top、选项分布
  百分比、结局到达率 —— 独立作者的「选择埋点 → 迭代闭环」。

P10 运行时深水区（对齐 Cordis rc.10 机制）：

```python
child = ctx.isolate("state", "scenes")   # 隔离域：列出服务独立注册
child.plugin(StateService, {...})        # 同名不同实例，互不干扰
child.start()                            # 未隔离服务沿父链解析；事件总线全局共享
```

- **ctx.isolate**：服务隔离域（测试隔离 / 多会话并存）；隔离名单内的服务
  不向上穿透（未注册时响亮 AttributeError），`ctx.inspect()` 聚合子域 fiber
  并标注 realm 深度
- **批量热更**：`scenes.reload_many(rels)` —— 防抖窗口内多文件变更只
  rebuild 一次；组合校验失败整体回滚，不留「一半新一半旧」中间态
- **dse i18n-extract**：扫场景文本生成 `i18n/<locale>.yml` 待翻译表
  （key = `<场景>.<字段>[.<序号>]`）；增量合并保留已译值，下线 key 进注释块
  不静默丢翻译；已用 `@key@` 接管的内容自动跳过

## 架构

```
dse_engine/        # DSEngine 内核（P1 抽独立包；零 dse 依赖，rc13 语义）
├── runtime.py     # Service / Context / Fiber / 事件五模式 / effect / isolate

dse_core/          # 内容应用层（场景即字典）
├── modes.py       # 模式注册表（scene.mode 唯一真源）
├── graph.py       # 场景图静态分析（可达性/悬空/结局/最短路径，纯函数）
├── traverse.py    # 场景图动态遍历（真跑引擎：DFS + 状态隔离 + 结局覆盖门）
├── manifest.py    # 内容包元数据（规范化/校验）
├── loader.py      # 工程加载（dse.yml + YAML 内容包合并）
├── schema.py      # JSON Schema 校验（schema/scene.schema.json）
├── safety.py      # 条件表达式 AST 白名单求值
├── runtime.py     # 兼容 shim：重导出 dse_engine（旧 import 不破，保留 ≥1 大版本）
├── sdk.py         # 编程式门面（create_engine / play / inspect_project）
├── ai/            # AI 工具链（PackSpec / provider / 六门禁 / explain / 测试 / 翻译）
├── host/          # 宿主骨架（SessionRunner / HTTP API+SSE / Discord 适配器）
├── cli.py         # 命令行 dse（19 子命令）：play / scenes / info / check / packs /
                   # saves / doctor / new / plugin / graph / test / export-html /
                   # analyze / explain / inspect / serve / ai / i18n-extract /
                   # traverse / coverage
└── plugins/       # 内核层 scenes/state/console_io/engine
                   # 能力层 combat/trade/diary/dialogue（各接管一种 scene.mode）
                   # 系统层 save/save-migrate/achievements/i18n
                   # 表现层 sound（程序化合成，静音/清理）· 开发层 hot-reload（轮询热更）
```

插件用声明式依赖组装，引擎零改动即可扩展：

```python
from dse_core.runtime import Service

class MyPlugin(Service):
    name = "my-plugin"
    inject = ("state", "io")          # 等价于 Cordis 的 static inject
    config_schema = {                  # P5：配置校验（required/properties，缺键响亮报错）
        "properties": {"level": {"type": "int", "default": 1}}
    }
    def setup(self):
        self.on("scene/enter", lambda scene_id, scene: ...)  # P5：随 dispose 自动摘除
        self.effect(lambda: open_resource())   # P5：返回的 disposer 随 dispose 自动回滚
```

**运行时增强**（P5，对齐 Cordis 4.0）：

- `ctx.effect()` / `self.on()` —— 可逆副作用原语：插件卸载时 disposer 自动逆序
  回滚、监听器自动摘除（热重载不再累积残留）
- fiber 生命周期状态机（PENDING → LOADING → ACTIVE / FAILED → DISPOSED），
  `ctx.inspect()` 快照巡检；`dse doctor` 静态输出插件拓扑启动顺序
- 事件分发五模式齐备：`emit`（观察）/ `parallel`（容错扇出）/ `serial`
  （遇错中断）/ `bail`（委托）/ `pipeline`（即 waterfall，返回值链）

**系统层插件**（P2，`dse.yml` 里按 id 启用）：

| 插件 | 能力 |
|---|---|
| `save` | save/load/slots 命令；slot 白名单 + 原子落盘 + 读档结构校验 + 场景改名兜底 |
| `save-migrate` | 存档版本链迁移（`config.migrations` 挂模块，旧档不失效） |
| `achievements` | 事件驱动成就解锁（scene/enter + choice/made），随档持久化 |
| `i18n` | `@key@` 查表替换（未命中原样保留）、`lang` 命令切换语言 |

## 第三方插件与 AI 回写（作者指南）

插件不需要进引擎安装包：宿主工程里放一个 `.py`，在 `dse.yml` 用 **`模块.类名`** 声明，
把工程根加进 `PYTHONPATH` 即可（`dse doctor` 会静态核对依赖拓扑）。

```yaml
# dse.yml 节选
- id: plugins.ai_gen.AiGenService
  config: { endpoint: http://127.0.0.1:8010/v1, model: hf-local-4b, max_tokens: 200 }
```

**为什么 AI 生成走命令而不是新增 `mode`**：`scene.schema.json` 随包发布且只读，
`mode` 枚举固定为 `normal/battle/trade/diary/dialogue`，自定义字段会被
`additionalProperties: false` 拒。正确的缝是 `engine/command` + `state`，不改 schema、不改引擎。

```python
from dse_core.runtime import Service   # 兼容 shim；新插件也可 from dse_engine import Service


class AiGen(Service):
    name = "ai"
    inject = ("state", "io")

    def setup(self):
        self.on("engine/command", self._on_command)   # 随 dispose 自动摘除

    def _on_command(self, line, choices):
        text = (line or "").strip()
        if not text.startswith("ai "):
            return None                                # 放行给后续监听器/默认命令
        reply = call_openai_compatible(text[3:].strip())  # 插件自理 provider（urllib 即可）
        if not reply:
            self.ctx.io.print("（AI 端点无响应）")       # 失败降级，不崩主循环
            return {"type": "noop"}
        self.ctx.state.set("ai.last", reply)           # 回写：路径由内容作者约定
        self.ctx.io.print(reply)
        return {"type": "noop"}
```

内容侧用 `{ai.last}` 插值读取，`reroll`/`重写` 用上一条提示重生成。
契约细节见 [CONTRACT.md §9](CONTRACT.md)；回归钉在 `tests/test_ai_interface.py`；
可直接参考的真实实现：`dict-scene-engine@python` 的 `plugins/ai_gen.py`（commit `d1a538b`）。

### 脚手架与发行（P2）

```bash
dse plugin new my-ai --root ./my-game     # 生成 plugins/my_ai.py + tests/test_my_ai.py + 片段
```

- 15 个内置插件全部声明 `config_schema`；`dse doctor` 会在启动前**静态校验配置**
  （拼写/类型/枚举错误直接点名，退出码 1），不必等 `ctx.start()`；
- **本地加载**：`dse.yml` 写 `- id: plugins.my_ai.MyAiService`，工程根进 `PYTHONPATH`；
- **打包发行**：在 `pyproject.toml` 声明 entry point，装包即可被发现（`dse doctor` 列出，加载失败记为问题不静默）：

```toml
[project.entry-points."dse_core.plugins"]
my-ai = "plugins.my_ai:MyAiService"
```

## AI 工具链（P3：生成 / 解释 / 测试 / 翻译）

**离线 stub 是默认 provider**：CI 断网、无密钥也能跑全链路。接真实模型只需一个 OpenAI 兼容端点：

```bash
export DSE_AI_BASE_URL=http://127.0.0.1:8010/v1   # 本地 llama.cpp / vLLM / peasy-ai serve 均可
export DSE_AI_MODEL=hf-local-4b
export DSE_AI_API_KEY=...                          # 可选，只读环境变量，不进仓/存档/telemetry
dse ai generate spec.yml --root .
```

`PackSpec`（`spec.yml`）只描述要什么：`id / name / targetScenes / tone / state / endings / requires / seed`。
生成物**不直接落内容目录**：

```
provider → scan（禁 import/函数调用/下划线/路径穿越）
        → validate_pack → validate_scenes → find_dangling
        → dse check → dse traverse → dse coverage
        → 全过才写 content/<id>.yml + 自动挂 scenes.packs + 补 state.initial
```

门禁失败**什么都不写**；`--force` 也只写 `.drafts/<id>.draft.yml` 供排查。同一 `spec + seed` 结构可复现。
`dse ai test` 用 `shortest_path` 生成每个结局的脚本骨架；`dse ai i18n` 只补译值、保留已有翻译；
`dse explain` 用确定性规则把报错翻成人话（不依赖模型）。

## 运行时 AI 叙事（P6：`mode: ai-dialogue`）

```yaml
# 场景：AI 只产文本，流转仍由 onEnd / fallback 两条静态边决定
talk:
  mode: ai-dialogue
  text: 雾里有人说话。
  aiDialogue:
    prompt: 玩家在雾夜听到有人低语。
    fallback: fog-end       # provider 失败/超时/超预算 → 静态兜底
    onEnd: hall             # 对话结束（或输入 quit）→ 静态去向
    maxTurns: 3
    stateKey: ai.last
```

```yaml
# dse.yml：provider / 模型 / 预算；key 只读 DSE_AI_API_KEY
- id: ai-narrator
  config:
    provider: stub          # stub / openai / local / auto
    model: hf-local-4b
    budget: 20000           # 单局 token 上限
    timeout: 90
    seed: 42
    cache: true
```

- 卸载插件自动撤销 provider/缓存（`self.effect`）；`ai/fallback` 事件可被音效/UI 订阅；
- `ai.last` 存最近一段，`ai.summary` 存最近 6 行；PII 在 provider 层统一清洗；
- `dse check / traverse / coverage` 按静态边校验，AI 不可用时全部结局仍可覆盖。

## 宿主接入（P7）

`dse serve` 起 HTTP API + SSE Web；`SessionRunner` 让每个会话独立 isolate 子域。
IO 契约（`stream / render_choice / async_ask / session_bind`）、插件注册、存档目录
对齐方式见 [docs/HOSTING.md](docs/HOSTING.md)。

## 多会话与可观测（P5）

```python
from dse_engine import Context

ctx = Context(root=".")                      # log_format="json" 可切结构化日志
session = ctx.isolate("state", events=True)  # 独立服务实例 + 独立事件命名空间
session.use(StateService, {"initial": {}}).start()

ctx.enable_trace(events=["scene/enter"], sample=0.1)  # 按事件名采样
```

- 默认 `isolate()` 共享事件总线；`events=True` 才隔离（嵌套子域继承最近的隔离祖先）；
- 每会话独立服务实例，10 并发会话状态互不串；子域 dispose 后监听器/引用归零；
- `dse inspect --json` 输出实时 fiber 快照；`dse doctor --live` 显示实时状态；
- 1000 场景基线：`python scripts/bench_runtime.py --scenes 1000`（CI 内也跑，`SKIP_BENCH=1` 可跳）。

## 与 Node 版的关系

- Node 版已于 2026-12-01 并入 `novel-generator` 作只读历史归档（`dse-js-legacy/`），
  远端与本地均已删除（见文首）；本仓是 dse-core 目前**唯一活跃实现**。
  内容格式不互通（YAML ↔ ESM），历史移植路线图作为沿革留在 PLAN.md。
- **已知边界**：内容用了某模式但没装对应插件时，引擎**响亮报错**（而非 Node 版的静默回退）——`dse doctor` 可静态交叉核对。

## 安全模型

- 内容包是数据；表达式求值禁调用与下划线属性访问。P0 起追加资源上限：节点数 ≤ 300、
  嵌套深度 ≤ 18、整数字面量位长 ≤ 63、幂运算指数 ≤ 256 且结果位长 ≤ 4096
  （挡 `9**9**9` 自伤）；属性访问仅限状态命名空间对象（挡 `'x'.upper` 恒真）。
- 内容包、存档目录路径均限制在工程目录内（**loader 统一入口** + 运行时装配链双保险）；
  确需外部共享包 / 外部存档目录时用 `dse --allow-external-packs <命令>` 或
  `DSE_ALLOW_EXTERNAL_PACKS=1` 显式放行（见 STATUS.md）。
- `traverse` 对 `mode` 场景只验证**静态出边结构**，不结算战斗/经营/对话插件逻辑；
  `coverage` 对这类场景的覆盖口径是结构可达，不等价于玩法链路端到端验证（P4 对齐项，明文边界）。

## SKILL.md 渐进披露（借鉴 OpenFilm）

`dse_core/skilldocs.py` 提供读取「入口 + 子技能」说明书的纯函数原语：

```python
from dse_core.skilldocs import load_skill_dir, subskill_links, read_subskill

doc = load_skill_dir("skills/dse")      # 校验 frontmatter.name 与目录名一致
for link in subskill_links(doc):
    print(link, read_subskill(doc, link)[:80])
```

- 入口 `SKILL.md` 只带 `name` / `description` 并负责选路；子技能按需读，不一次塞满上下文；
- `read_subskill` 允许 `../shared.md` 这类同级共享手册，但拒绝逃出 `skills/` 根；
- 只做文本读取与路径校验，不执行内容、不启动引擎。

`tests/test_skilldocs.py`（5 项）钉住 frontmatter 校验、目录名一致、链接解析与越界拒绝。
约定借鉴自 OpenFilm 的 `SKILL.md` 分层，未复制其代码。

## 开发

```bash
python -m pip install -e ".[dev]"        # 引擎 + pytest/build/twine
PYTHONPATH=src python -m pytest -q       # 全量测试（含 dse_engine 内核单测）
bash scripts/ci.sh                       # 完整门禁：pytest + check/traverse/coverage + build + twine + 版本核对
python scripts/build_kernel_wheel.py     # 产出并验证 DSEngine 独立 wheel（100 次启停）
```

源码布局：`src/dse_engine/`（内核，零 dse 依赖）· `src/dse_core/`（内容应用层）·
`tests/test_engine_kernel.py`（内核独立测试，不 import dse_core）。

## License

MIT · Copyright (c) 2026 全哥 (siwpan)
