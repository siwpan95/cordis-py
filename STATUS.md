# dse-core 现状（STATUS）

> **口径约定**：本文件是当前开发状态的单一事实源。[PLAN.md](PLAN.md) 为历史立项/发布实录（归档不改），
> [ROADMAP.md](ROADMAP.md) 为 P0–P8 三主线路线，[CONTRACT.md](CONTRACT.md) 为内核契约草案，
> [P1-GAP.md](P1-GAP.md) 为 P1 现状/方案差距与回写对象清单。
> 文中「跨机通用」项来自仓库内容本身；「本机时点」项仅在标注 `@SIWPAN` 时成立，
> 换机 / 换运行时版本 / 重装机后须现场复测。命令示例中的 `<PYTHON>` 指任意满足 `requires-python` 的解释器。

## 1. 身份与版本

| 项 | 值 | 性质 |
|---|---|---|
| PyPI 发行名 / 导入名 / CLI | `dse-core` / `dse_core` / `dse`（**已发布 0.7.0**；`cordis-py` 是仓名不是包名） | 跨机通用 |
| 当前版本 | 0.7.0（PyPI latest = `pyproject.toml` = `sdk.__version__` 三处对齐） | 跨机通用（时点：2026-12-07） |
| v0.7.0 annotated tag | 指向 `49af9ce`（0.7.0 功能定型提交，不含后续文档提交） | 跨机通用（git 对象） |
| 分支 | `p1-core-engine`（与 origin 同步） | 跨机通用（git 状态） |
| 许可 / Python | MIT / `>=3.10` | 跨机通用 |
| 运行时依赖 | PyYAML + jsonschema（dev 另需 pytest / build / twine） | 跨机通用 |

## 2. 基线与质量门

| 项 | 值 |
|---|---|
| pytest | **244 passed**（226 历史基线 + 18 条 P0 加固回归） |
| selfcheck | 6/6 `[ok]`（无头：AST 白名单 / 状态契约 / 图分析 / manifest / 脚本 e2e） |
| `dse check` | 7 场景 / 3 结局（可达 3），退出码 0 |
| `dse traverse` | 访问 7 场景 / 9 边 / 3 结局 / 39 条完整路径，1 条预期截断（start 自环） |
| `dse coverage` | 3 结局全 `[T]`，缺来源 0，退出码 0 |
| 插件 / CLI | 15 个内置插件 / 15 个 CLI 子命令 |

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
- 0.x 内保持 `from dse_core import ...` 与 15 个 CLI 命令语义不回退；破坏性变更只放 1.0 并附迁移脚本。

## 6. 下一步与待拍板

> **现阶段真实需求**（全哥 2026-12-07 纠正）：不是先抽内核包，而是**回写与接口/插件对齐**。
> 差距、三套运行时形态对照、ai-dacao 回写清单与重排建议见 [P1-GAP.md](P1-GAP.md)。

1. **内核包名**（待拍板；此前"cordis-py 名字可用"的论证作废）：`dse-core` 已占用且是本仓发行名，独立内核包另起何名需确认。
2. **上游口径已锁定**：Cordis **rc13**（`cordis@4.0.0-rc.13`），不追 rc14 的 `std:` 命名空间；对齐矩阵按 rc13 逐条给结论。
3. **AI 确定性口径**：AI 只产文本、不产 `goto`；流转仍由 YAML 静态边 + `engine.rng` 决定，`coverage` 保持有效。
4. **provider 首版范围已定**：OpenAI 兼容 HTTP + 离线 stub，零厂商 SDK——依据 peasy-ai 已有的
   `POST /v1/chat/completions`（SSE）端点与 `agent ai` 的 stdlib `urllib` 消费先例；
   质量判定走 ai-dacao 的 `peasy.quality.v1` 判别式模型，不交给 LLM 自评。

P1 重排：**P1-a 契约冻结 + rc13 对齐矩阵 → P1-b 回写 ai-dacao 检查链 → P1-c 内核抽包 + shim + 内核单测 → P1-d provider 层**。
