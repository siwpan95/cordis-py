# 发版仪式（1.0 收官）

> 当前状态：**1.0.0 已于 2026-12-07 发布**（PyPI `dse-core` + `dse-engine`，
> tag `v1.0.0`，Gitee Release）。下次发版重复本文流程；版本号、tag、PyPI 仍属需授权动作。

## 1. 发版前检查（全部必须绿）

```bash
bash scripts/ci.sh                 # pytest + 三道内容门 + build + twine + 内核 wheel + 1000 场景基线 + 版本核对
python -m venv /tmp/dse-clean && /tmp/dse-clean/bin/pip install dist/dse_core-<ver>-py3-none-any.whl
/tmp/dse-clean/bin/dse play --root <一个示例工程> --input "1,quit"   # 干净环境试玩
```

另外人工确认：
- README 命令清单与 `dse --help` 一致（当前 19 个）；
- CHANGELOG 顶部版本与 `pyproject.toml` / `dse_core.sdk.__version__` 一致；
- `pkm.entry.yml` 覆盖 README / STATUS / PLAN / ROADMAP / CONTRACT / CHANGELOG / docs。

## 2. 版本与 tag

1. 升版本（`pyproject.toml` + `sdk.__version__`）并提交；
2. `python scripts/check_version.py` 通过（发版前 tag 尚未存在时允许 `--allow-missing-tag`，按脚本提示）；
3. 打 annotated tag：`git tag -a v<ver> -m "dse-core <ver>"`；
4. 推送分支与 tag（**需授权**）：`git push origin <branch> --tags`。

tag 策略：一次发版一个 annotated tag，tag 一旦推送不改不删；旧 tag 保留完整历史。

## 3. PyPI（需授权）

凭据按用户既有口径从本机受管存储读取；**不在命令行/日志/仓内出现 token**。
发布顺序（若同时发内核独立包）：
1. `twine upload dist/kernel/dse_engine-*.whl`（dse-engine，若本次决定独立发行）；
2. `twine upload dist/dse_core-*.whl dist/dse_core-*.tar.gz`；
3. `pip install dse-core==<ver>` 在干净 venv 复验 `dse --version` 与示例游玩；
4. 更新 Gitee Release 说明（指向 CHANGELOG）。

## 4. 回滚

- PyPI 不允许覆盖同版本：出错只能 yank 后发 patch 版；
- tag 不删；在 CHANGELOG 记录问题与替代版本；
- 运行时代码回滚用 `git revert`，禁止 `reset --hard` 推远端。

## 5. 1.0.0 发布记录（2026-12-07，已完成）

- [x] 1.0.0 版本号升级提交（`2cecb92`）
- [x] `v1.0.0` annotated tag 创建与推送
- [x] PyPI 上传：`dse-core 1.0.0`（wheel + sdist）、`dse-engine 0.1.0`（wheel）
- [x] Gitee Release：https://gitee.com/siwpan/CORDIS-PY/releases/tag/v1.0.0
- [x] 干净 venv 从 PyPI 安装复验（示例 check/play；内核 100 启停）

下次发版前把本节改成新的待授权清单。
