"""P5 性能基线：1000 场景工程的装配 / check / traverse / dispose 耗时。

用法：python scripts/bench_runtime.py [--scenes 1000] [--json dist/bench.json]
阈值是**宽松回归线**（不是性能目标）：默认装配 15s / check 15s / traverse 30s / dispose 10s。
数值随机器与 Python 版本变化，CI/文档引用时必须标注机器与时点。
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import yaml

from dse_core import cli, sdk
from dse_core.traverse import traverse


def build_project(root: Path, scenes_n: int) -> None:
    scenes = {}
    for i in range(scenes_n):
        sid = f"n{i}"
        scenes[sid] = (
            {"text": "终"}
            if i == scenes_n - 1
            else {"text": f"第 {i} 步", "choices": [{"text": "继续", "goto": f"n{i + 1}"}]}
        )
    pack = {"pack": {"id": "bench", "name": "bench", "version": "0.1.0", "entry": "n0"}, "scenes": scenes}
    (root / "content").mkdir(parents=True, exist_ok=True)
    (root / "content" / "bench.yml").write_text(
        yaml.safe_dump(pack, allow_unicode=True), encoding="utf-8"
    )
    (root / "dse.yml").write_text(
        "- id: scenes\n  config:\n    packs: [./content/bench.yml]\n- id: state\n- id: io\n- id: engine\n",
        encoding="utf-8",
    )


def _timed(fn):
    started = time.perf_counter()
    value = fn()
    return time.perf_counter() - started, value


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenes", type=int, default=1000)
    parser.add_argument("--json", help="把结果写入 JSON 文件")
    parser.add_argument("--max-assemble", type=float, default=15.0)
    parser.add_argument("--max-check", type=float, default=15.0)
    parser.add_argument("--max-traverse", type=float, default=30.0)
    args = parser.parse_args()

    with tempfile.TemporaryDirectory(prefix="dse-bench-") as tmp:
        root = Path(tmp)
        build_project(root, args.scenes)

        def assemble():
            return sdk.create_engine(root)

        t_assemble, ctx = _timed(assemble)

        def check():
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = cli._cmd_check(SimpleNamespace(root=str(root)))
            return rc

        t_check, check_rc = _timed(check)

        def walk():
            return traverse(ctx, entry="n0", max_steps=args.scenes + 100)

        t_traverse, trace = _timed(walk)

        t_dispose, _ = _timed(ctx.dispose)

    rows = [
        ("scenes", args.scenes, ""),
        ("assemble", t_assemble, f"{args.max_assemble}s"),
        ("check", t_check, f"{args.max_check}s"),
        ("traverse", t_traverse, f"{args.max_traverse}s"),
        ("dispose", t_dispose, "10s"),
        ("visited", len(trace.visited), ""),
        ("truncated", len(trace.truncated), ""),
        ("errors", len(trace.errors), ""),
    ]
    print(f"=== dse runtime bench（scenes={args.scenes}）===")
    for name, value, limit in rows:
        shown = f"{value:.3f}s" if isinstance(value, float) else str(value)
        print(f"  {name:<10} {shown:>10}   {('阈值 ' + limit) if limit else ''}")
    print(f"  check_rc   {check_rc:>10}")

    payload = {name: value for name, value, _limit in rows}
    payload["check_rc"] = check_rc
    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"written: {args.json}")

    failures = []
    if t_assemble > args.max_assemble:
        failures.append(f"assemble {t_assemble:.2f}s > {args.max_assemble}s")
    if t_check > args.max_check:
        failures.append(f"check {t_check:.2f}s > {args.max_check}s")
    if t_traverse > args.max_traverse:
        failures.append(f"traverse {t_traverse:.2f}s > {args.max_traverse}s")
    if check_rc != 0:
        failures.append(f"check_rc={check_rc}")
    if trace.truncated:
        failures.append(f"traverse 截断: {trace.truncated[:3]}")
    if trace.errors:
        failures.append(f"traverse errors: {trace.errors[:3]}")
    if failures:
        print("[bench] ✗ " + "; ".join(failures))
        return 1
    print("[bench] ✓ 基线通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
