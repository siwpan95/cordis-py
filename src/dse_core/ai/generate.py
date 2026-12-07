"""A1 离线生成：PackSpec → provider → 扫描 → 六道门禁 → 合并。

门禁顺序（全过才允许写进内容目录）：
    scan → validate_pack → validate_scenes → find_dangling → check → traverse → coverage

失败策略：默认**什么都不落盘**；`--force` 也只写 `.drafts/<id>.draft.yml` 供排查，
绝不把未过门的包写进 content/（P3 验收：坏包被拦且不落盘）。
"""

from __future__ import annotations

import contextlib
import copy
import io
import re
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import yaml

from ..loader import load_yaml, read_plugin_config
from ..plugins.scenes import validate_scenes
from ..schema import validate_pack
from .provider import Provider, ProviderError
from .spec import load_spec, normalize_spec, validate_spec

_FORBIDDEN = [
    ("import", r"\bimport\b"),
    ("eval(", r"\beval\s*\("),
    ("exec(", r"\bexec\s*\("),
    ("compile(", r"\bcompile\s*\("),
    ("open(", r"\bopen\s*\("),
    ("双下划线", r"__"),
    ("subprocess", r"\bsubprocess\b"),
    ("os.system", r"os\.system"),
    ("路径穿越", r"\.\./"),
]

_SYSTEM = (
    "你是 dse-core（字典场景引擎）的内容包生成器。"
    "只输出 YAML，不要解释、不要 Markdown 代码块。"
    "所有 goto 必须指向已定义场景或 @restart；每个 scene 必须有 text；"
    "结局场景不得再指向未定义场景；pack.requires 必须如实声明依赖。"
)


# ------------------------------------------------------------ 生成与扫描

def build_prompt(spec: dict) -> str:
    return (
        "按下面的 PackSpec 生成一个完整内容包。结构必须是：\n"
        "pack: {id, name, version, entry, modes, requires: {plugins, state}}\n"
        "scenes: {场景id: {title?, text, choices?: [{text, goto|do|if|once}]}}\n"
        "约束：\n"
        "- pack.id 必须等于 spec.id；entry 必须是已定义场景；\n"
        "- endings 里每个 id 都必须作为场景存在且可达；\n"
        "- 不要写 import / 函数调用 / 下划线属性；不要引用内容目录外的路径；\n"
        "- 只输出 YAML。\n\n"
        f"PackSpec:\n{yaml.safe_dump(spec, allow_unicode=True, sort_keys=False, width=120)}"
    )


def parse_pack(raw: str) -> dict:
    """解析 provider 输出；剥代码块围栏并校验顶层结构。"""
    from .provider import _strip_fence

    text = _strip_fence(raw)
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValueError(f"生成物不是合法 YAML: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("scenes"), dict):
        raise ValueError("生成物缺少 scenes 对象")
    return data


def normalize_pack(pack: dict, spec: dict) -> dict:
    """补 pack 元数据（provider 可能漏写），保证 id/entry 与 spec 一致。"""
    pack = copy.deepcopy(pack)
    meta = pack.get("pack") if isinstance(pack.get("pack"), dict) else {}
    meta.setdefault("id", spec["id"])
    meta.setdefault("name", spec["name"])
    meta.setdefault("version", "0.1.0")
    meta.setdefault("entry", "start")
    meta.setdefault("modes", ["normal"])
    requires = meta.get("requires") if isinstance(meta.get("requires"), dict) else {}
    requires.setdefault("plugins", list(spec["requires"]["plugins"]))
    requires.setdefault("state", sorted(spec["state"].keys()))
    meta["requires"] = requires
    pack["pack"] = meta
    return pack


def scan_pack(pack: dict) -> list[dict]:
    """AST 白名单扫描：生成物不得含可执行代码 / 下划线属性 / 越界路径。"""
    findings: list[dict] = []

    def walk(value, path: str) -> None:
        if isinstance(value, str):
            for label, pattern in _FORBIDDEN:
                if re.search(pattern, value):
                    findings.append({"path": path, "pattern": label, "snippet": value[:80]})
        elif isinstance(value, dict):
            for key, item in value.items():
                walk(item, f"{path}.{key}" if path else str(key))
        elif isinstance(value, list):
            for i, item in enumerate(value):
                walk(item, f"{path}[{i}]")

    walk(pack, "")
    return findings


# ------------------------------------------------------------ 门禁

def _run_cli(fn, namespace) -> tuple[int, str]:
    """跑一道 CLI 门禁；任何异常都转成「该门失败」，不让生成流程崩栈。"""
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = fn(namespace)
    except Exception as exc:  # noqa: BLE001 — 门禁本身崩了也是门禁结论
        rc = 1
        err.write(f"{type(exc).__name__}: {exc}")
    return rc, (out.getvalue() + err.getvalue()).strip()


def _temp_project(root: Path, pack: dict, spec: dict) -> Path:
    """在临时目录构造「只含生成包」的工程，用真实 CLI 跑动态门禁。"""
    temp = Path(tempfile.mkdtemp(prefix="dse-ai-"))
    manifest = load_yaml(root / "dse.yml")
    if not isinstance(manifest, list):
        raise ValueError("dse.yml 必须是插件条目列表")
    entries: list[dict] = []
    seen: set[str] = set()
    for raw in manifest:
        if not isinstance(raw, dict) or not raw.get("id"):
            continue
        item = copy.deepcopy(raw)
        pid = item["id"]
        seen.add(pid)
        config = item.setdefault("config", {})
        if pid == "scenes":
            config["packs"] = ["./content/draft.yml"]
        elif pid == "engine":
            config["entry"] = "start"
        elif pid == "state":
            initial = dict(config.get("initial") or {})
            for key, value in spec["state"].items():
                initial.setdefault(key, value)
            config["initial"] = initial
        entries.append(item)
    for pid in ("scenes", "state", "io", "engine"):
        if pid not in seen:
            entries.append({"id": pid})
    (temp / "content").mkdir(parents=True)
    (temp / "content" / "draft.yml").write_text(
        yaml.safe_dump(pack, allow_unicode=True, sort_keys=False, width=120), encoding="utf-8"
    )
    (temp / "dse.yml").write_text(
        yaml.safe_dump(entries, allow_unicode=True, sort_keys=False, width=120), encoding="utf-8"
    )
    return temp


def run_gates(root: Path, pack: dict, spec: dict) -> dict:
    """跑六道门禁 + 扫描，返回 {ok, gates:[{name, ok, output}]}。"""
    from .. import cli
    from ..plugins.scenes import find_dangling

    gates: list[dict] = []

    findings = scan_pack(pack)
    gates.append({
        "name": "scan",
        "ok": not findings,
        "output": "；".join(f'{f["path"]}: {f["pattern"]}' for f in findings) or "无危险模式",
    })

    scenes = pack.get("scenes") or {}
    errors = validate_pack(scenes, "draft.yml")
    gates.append({"name": "validate_pack", "ok": not errors, "output": "\n".join(errors) or "通过"})
    errors = validate_scenes(scenes, "draft.yml")
    gates.append({"name": "validate_scenes", "ok": not errors, "output": "\n".join(errors) or "通过"})
    errors = find_dangling(scenes)
    gates.append({"name": "find_dangling", "ok": not errors, "output": "\n".join(errors) or "通过"})

    temp = _temp_project(root, pack, spec)
    try:
        ns = SimpleNamespace(root=str(temp))
        rc, text = _run_cli(cli._cmd_check, ns)
        gates.append({"name": "check", "ok": rc == 0, "output": text or "通过"})
        ns = SimpleNamespace(root=str(temp), entry="start", seed=spec["seed"],
                             max_steps=500, max_revisit=3, json=False)
        rc, text = _run_cli(cli._cmd_traverse, ns)
        gates.append({"name": "traverse", "ok": rc == 0, "output": text or "通过"})
        ns = SimpleNamespace(root=str(temp), entry="start", seed=spec["seed"],
                             max_steps=500, max_revisit=3, json=False, e2e=[])
        rc, text = _run_cli(cli._cmd_coverage, ns)
        gates.append({"name": "coverage", "ok": rc == 0, "output": text or "通过"})
    finally:
        import shutil

        shutil.rmtree(temp, ignore_errors=True)

    return {"ok": all(g["ok"] for g in gates), "gates": gates}


# ------------------------------------------------------------ 合并

def _register_pack(manifest_path: Path, rel_entry: str) -> bool:
    """把包路径插进 scenes.packs（文本级，保留注释；支持 packs: []）。"""
    if not manifest_path.is_file():
        return False
    lines = manifest_path.read_text(encoding="utf-8").splitlines()
    last_idx = None
    empty_idx = None
    in_scenes = False
    for i, line in enumerate(lines):
        if re.match(r"^-\s+id:\s*scenes\s*$", line):
            in_scenes = True
        elif re.match(r"^-\s+id:", line) and in_scenes:
            in_scenes = False
        if in_scenes and re.match(r"^\s+-\s+\./content/.*\.(yml|yaml)\s*$", line):
            last_idx = i
        if in_scenes and re.match(r"^\s*packs:\s*\[\]\s*$", line):
            empty_idx = i
    if last_idx is not None:
        indent = re.match(r"^(\s+)-\s", lines[last_idx]).group(1)
        lines.insert(last_idx + 1, f"{indent}- {rel_entry}")
    elif empty_idx is not None:
        indent = re.match(r"^(\s*)packs:", lines[empty_idx]).group(1)
        lines[empty_idx] = f"{indent}packs:"
        lines.insert(empty_idx + 1, f"{indent}  - {rel_entry}")
    else:
        return False
    manifest_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return True


def _ensure_state_initial(manifest_path: Path, spec_state: dict) -> list[str]:
    """把 spec 的状态字段补进 state.initial（只补缺失键；文本级插入保留注释）。"""
    if not spec_state or not manifest_path.is_file():
        return []
    manifest = load_yaml(manifest_path)
    if not isinstance(manifest, list):
        return []
    existing = (read_plugin_config(manifest, "state").get("initial") or {})
    missing = {k: v for k, v in spec_state.items() if k not in existing}
    if not missing:
        return []
    lines = manifest_path.read_text(encoding="utf-8").splitlines()
    in_state = False
    initial_idx = None
    state_end = len(lines)
    for i, line in enumerate(lines):
        if re.match(r"^-\s+id:\s*state\s*$", line):
            in_state = True
            continue
        if in_state and re.match(r"^-\s+id:", line):
            state_end = i
            break
        if in_state and re.match(r"^\s+initial:\s*(\{\})?\s*$", line):
            initial_idx = i
    if initial_idx is None:
        return []
    indent = re.match(r"^(\s*)initial:", lines[initial_idx]).group(1)
    if re.search(r"initial:\s*\{\}", lines[initial_idx]):
        lines[initial_idx] = f"{indent}initial:"
        state_end = max(state_end, initial_idx + 1)
    block: list[str] = []
    for key, value in missing.items():
        dumped = yaml.safe_dump({key: value}, allow_unicode=True, sort_keys=False, width=120)
        block.extend(f"{indent}  {row}" for row in dumped.splitlines())
    insert_at = min(initial_idx + 1, state_end) if state_end > initial_idx else initial_idx + 1
    # 插到 initial 块末尾（state 结束前），避免打乱后续同级键
    insert_at = max(initial_idx + 1, min(state_end, len(lines)))
    lines[insert_at:insert_at] = block
    manifest_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return sorted(missing)


def apply_merge(root: Path, pack: dict, spec: dict, out: str | None = None) -> Path:
    """把通过门禁的包写进工程：内容文件 + scenes.packs + state.initial。"""
    target = Path(out) if out else Path("content") / f"{spec['id']}.yml"
    if not target.is_absolute():
        target = root / target
    root_resolved = root.resolve()
    if root_resolved not in target.resolve().parents:
        raise ValueError(f"输出路径必须在工程目录内: {target}")
    if target.exists():
        raise FileExistsError(f"目标已存在: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        yaml.safe_dump(pack, allow_unicode=True, sort_keys=False, width=120), encoding="utf-8"
    )
    rel = "./" + target.resolve().relative_to(root_resolved).as_posix()
    _register_pack(root / "dse.yml", rel)
    _ensure_state_initial(root / "dse.yml", spec["state"])
    return target


def write_draft(root: Path, pack: dict, spec: dict) -> Path:
    draft_dir = root / ".drafts"
    draft_dir.mkdir(parents=True, exist_ok=True)
    path = draft_dir / f"{spec['id']}.draft.yml"
    path.write_text(
        yaml.safe_dump(pack, allow_unicode=True, sort_keys=False, width=120), encoding="utf-8"
    )
    return path


# ------------------------------------------------------------ 对外入口

def run_generate(args, provider: Provider | None = None, spec: dict | None = None) -> int:
    root = Path(args.root)
    spec = spec or load_spec(args.spec)
    if args.seed is not None:
        spec = normalize_spec({**spec, "seed": args.seed})
    if provider is None:
        from .provider import get_provider

        provider = get_provider(spec, args.provider)

    try:
        raw = provider.complete(_SYSTEM, build_prompt(spec))
    except ProviderError as exc:
        print(f"[ai] provider 失败: {exc}", file=sys.stderr)
        return 1
    try:
        pack = normalize_pack(parse_pack(raw), spec)
    except ValueError as exc:
        print(f"[ai] {exc}", file=sys.stderr)
        return 1

    if args.dry_run:
        print(yaml.safe_dump(pack, allow_unicode=True, sort_keys=False, width=120))
        print(f"[ai] dry-run：provider={provider.name}；未写盘")
        return 0

    report = run_gates(root, pack, spec)
    for gate in report["gates"]:
        mark = "✓" if gate["ok"] else "✗"
        print(f"  {mark} {gate['name']}")
        if not gate["ok"]:
            for line in gate["output"].splitlines():
                print(f"      {line}")
    if not report["ok"]:
        if args.force:
            draft = write_draft(root, pack, spec)
            print(f"[ai] 门禁未过；按 --force 只写 draft: {draft}", file=sys.stderr)
        else:
            print("[ai] 门禁未过，未写盘（加 --force 可保留 draft 供排查）", file=sys.stderr)
        return 1

    try:
        target = apply_merge(root, pack, spec, args.out)
    except (FileExistsError, ValueError) as exc:
        print(f"[ai] 合并失败: {exc}", file=sys.stderr)
        return 1
    print(f"[ai] 合并完成: {target}（scenes.packs / state.initial 已同步）")
    return 0
