# 宿主接入指南（P7）

三种宿主共用 `SessionRunner`：一个会话 = 一个 `isolate` 子域（独立 scenes/state/engine）
+ 一个 IO 适配器。内容包、插件、存档机制都不变。

## 1. 替换 IO（契约）

```python
class MyIO:
    def print(self, text=""): ...        # 必选
    def blank(self): ...                  # 必选
    def ask(self, prompt="> "): ...       # 同步输入；无输入时返回 "quit"
    def stream(self, text): ...           # P6：流式输出（逐行/逐块）
    def render_choice(self, i, text): ... # P7：选项渲染（按钮/卡片）
    def async_ask(self, prompt="> "): ... # P7：异步输入（默认转 ask）
    def session_bind(self, session_id): ...# P7：会话绑定（日志/存档分槽）
    def wake(self, text=""): ...          # 可选：注入输入打断等待
```

`ConsoleIO` 提供全部默认实现；宿主只需覆盖关心的部分。接入后通过
`child.services["io"] = MyIO()` 替换（参考 `host/runner.py`）。

## 2. 三种骨架

| 宿主 | 入口 | 说明 |
|---|---|---|
| HTTP API | `POST /run {"script": "1,2"}` | 一次性跑完，返回 `final_scene/exit_code/transcript/choices` |
| SSE Web | `GET /events?script=1,2` | 每行 `event: line`，结束 `event: end`（含最终场景） |
| Discord | `DiscordAdapter.run_script([...])` | 只做消息格式/命令解析；token 由宿主环境提供，本仓不内置、不发网络 |

```bash
dse serve --root ./my-game --port 8765
# 浏览器打开 http://127.0.0.1:8765/
```

## 3. 第三方插件

与 CLI 相同：`dse.yml` 写 `模块.类名`（工程根进 `PYTHONPATH`），或安装带
`dse_core.plugins` entry point 的发行物；宿主无需额外注册。

## 4. 存档目录

沿用既有 `DSE_SAVE_DIR`（最高优先级）> `dse.yml` 的 `save.dir` > `./saves` 口径。
多会话宿主建议每会话绑定独立目录（`session_bind` 后由宿主拼路径），避免槽位串档。

## 5. 一致性验收

`tests/test_host_p7.py` 用同一内容包 + 同一脚本跑 Console / API / SSE / Discord，
断言四端 `final_scene` 完全一致；新增宿主必须先过这条对照测试。
