# AI 接入指南（P3 / P6 / P8）

本仓的 AI 分三层，**共同铁律：AI 只产文本，不产 `goto`**；流转永远由 YAML 静态边决定，
`coverage` 因此始终有意义。

## 1. 离线生成内容包（P3）

```bash
# spec.yml: id/name/targetScenes/tone/state/endings/requires/seed
dse ai generate spec.yml --root ./my-game          # stub 离线可跑
DSE_AI_BASE_URL=http://127.0.0.1:8010/v1 \
DSE_AI_MODEL=hf-local-4b \
dse ai generate spec.yml --root ./my-game          # 接 OpenAI 兼容端点
```

门禁：`scan → validate_pack → validate_scenes → find_dangling → check → traverse → coverage`；
失败不落盘，`--force` 只写 `.drafts/`。key 只读 `DSE_AI_API_KEY`，不进仓/存档/telemetry。

## 2. 运行时 AI 叙事（P6）

```yaml
# 场景
talk:
  mode: ai-dialogue
  text: 雾里有人说话。
  aiDialogue: { fallback: fb, onEnd: done, maxTurns: 3, prompt: 雾夜低语。 }
```

```yaml
# dse.yml
- id: ai-narrator
  config: { provider: stub, budget: 20000, timeout: 90, seed: 42, cache: true }
```

- provider 失败 / 超时 / 空响应 / 超预算 → `ai/fallback` 事件 + 静态兜底场景；
- `ai.last` 存最近文本，`ai.summary` 存最近 6 行（随档）；
- 卸载插件自动撤销 provider/缓存（`self.effect`）；
- PII（手机/邮箱/身份证）在 provider 层统一清洗。

## 3. 导出端 AI（P8）

```bash
dse export-html -o game.html            # 默认：零依赖静态版
dse export-html -o game.html --ai       # 追加可选 AI 续写面板
```

- 默认导出**不含**任何 AI 代码/密钥；`--ai` 只是多一个面板，场景数据与流转不变；
- 密钥由玩家在页面里自填（只存内存），**绝不内嵌 HTML**；无 key / 端点不可用时降级为静态阅读；
- 浏览器侧 AI 输出只显示在面板里，**不参与流转**（导出播放器信任内容包表达式，这是另一条独立声明）。

## 4. 本地模型 / 兼容端点

任何 OpenAI 兼容 `/v1/chat/completions` 都可：llama.cpp、vLLM、peasy-ai serve 等。

```bash
export DSE_AI_BASE_URL=http://127.0.0.1:8010/v1
export DSE_AI_MODEL=hf-local-4b
export DSE_AI_API_KEY=...      # 可选
```

`DSE_AI_PROVIDER=stub` 强制离线；CI 断网无密钥全绿。
