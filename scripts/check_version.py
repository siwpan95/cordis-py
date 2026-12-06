"""版本三方核对：pyproject.toml / sdk.__version__ / 最新 annotated tag。

发版前与 CI 里都跑这一条，堵住 PLAN §7.4 记录过的「版本号只改工作树没随提交入库」漂移。
退出码：一致 0；任一处不一致 / tag 缺失 / tag 非 annotated → 1。
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _read_version(path: Path, pattern: str) -> str | None:
    if not path.is_file():
        return None
    match = re.search(pattern, path.read_text(encoding="utf-8"), re.MULTILINE)
    return match.group(1) if match else None


def pyproject_version() -> str | None:
    return _read_version(ROOT / "pyproject.toml", r'^version\s*=\s*"([^"]+)"')


def sdk_version() -> str | None:
    return _read_version(ROOT / "src" / "dse_core" / "sdk.py", r'^__version__\s*=\s*"([^"]+)"')


def latest_tag() -> str | None:
    try:
        result = subprocess.run(
            ["git", "describe", "--tags", "--abbrev=0"],
            cwd=ROOT, capture_output=True, text=True, check=True,
        )
        return result.stdout.strip() or None
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None


def tag_is_annotated(tag: str) -> bool:
    try:
        result = subprocess.run(
            ["git", "cat-file", "-t", tag], cwd=ROOT, capture_output=True, text=True, check=True
        )
        return result.stdout.strip() == "tag"
    except (subprocess.CalledProcessError, FileNotFoundError):
        return False


def main() -> int:
    py = pyproject_version()
    sdk = sdk_version()
    tag = latest_tag()
    problems: list[str] = []

    if not py:
        problems.append("pyproject.toml 里找不到 version")
    if not sdk:
        problems.append("src/dse_core/sdk.py 里找不到 __version__")
    if py and sdk and py != sdk:
        problems.append(f"版本号不一致: pyproject={py} / sdk={sdk}")
    if not tag:
        problems.append("找不到任何可达的 git tag（需 annotated tag v<version>）")
    elif py and tag != f"v{py}":
        problems.append(f"最新 tag 与版本不符: tag={tag} / 期望 v{py}")
    elif not tag_is_annotated(tag):
        problems.append(f"tag {tag} 不是 annotated tag")

    if problems:
        for item in problems:
            print(f"[version] ✗ {item}", file=sys.stderr)
        return 1
    print(f"[version] ✓ 三方一致: {py}（tag {tag}，annotated）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
