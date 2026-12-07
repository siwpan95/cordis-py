"""离线 stub 生成器：同一 spec + seed → 结构完全可复现的内容包。

生成的图结构保证：入口可达全部中间场景，最后一个中间场景连到**每一个**结局，
因此 `dse check / traverse / coverage` 必然全过；它验证的是「工具链与门禁」，
不是「内容质量」——后者仍需人工 review（P3 风险声明）。
"""

from __future__ import annotations

import random

_OPENERS = [
    "风从门缝里挤进来，灯影晃了一下。",
    "远处传来一声闷响，像是什么东西合上了。",
    "空气里有股旧纸和铁锈混在一起的味道。",
    "你没有立刻往前走，先听了一会儿。",
]
_MIDDLES = [
    "路在脚下分岔，两边都看不到尽头。",
    "有人在你身后停下脚步，没有出声。",
    "墙上的字被磨掉了一半，只剩下最后的笔画。",
    "你数了数呼吸，决定再往前一步。",
]
_CLOSERS = [
    "你停在原地，等一个不会来的答案。",
    "回声散了，四周重新安静下来。",
]


def build_pack(spec: dict) -> dict:
    """按 PackSpec 生成一个最小可玩、可遍历、结局全覆盖的包（确定性）。"""
    rng = random.Random(spec["seed"])
    endings = spec["endings"]
    target = max(len(endings) + 2, int(spec["targetScenes"]))
    mid_count = max(1, min(200 - len(endings) - 1, target - len(endings) - 1))
    mid_ids = [f"s{i}" for i in range(1, mid_count + 1)]
    scenes: dict = {}

    first = mid_ids[0]
    scenes["start"] = {
        "title": spec["name"],
        "text": f"{spec['tone']}。{rng.choice(_OPENERS)}",
        "choices": [{"text": "往里走", "goto": first}],
    }

    for i, sid in enumerate(mid_ids):
        mid = {
            "title": f"第 {i + 1} 幕",
            "text": f"{spec['tone']}。{rng.choice(_MIDDLES)}",
            "choices": [],
        }
        if i + 1 < mid_count:
            mid["choices"].append({"text": "继续", "goto": mid_ids[i + 1]})
        if i == mid_count - 1:
            for ending in endings:  # 最后一个中间场景连到所有结局，保证覆盖
                mid["choices"].append({"text": f"走向：{ending['intent'][:12]}", "goto": ending["id"]})
        else:
            ending = endings[i % len(endings)]  # 沿途也留出口，制造分支
            mid["choices"].append({"text": f"转向：{ending['intent'][:12]}", "goto": ending["id"]})
        scenes[sid] = mid

    for ending in endings:
        scenes[ending["id"]] = {
            "title": f"结局 · {ending['id']}",
            "text": f"{rng.choice(_CLOSERS)}（{ending['intent']}）",
            "choices": [{"text": "再来一次", "goto": "@restart"}],
        }

    return {
        "pack": {
            "id": spec["id"],
            "name": spec["name"],
            "version": "0.1.0",
            "entry": "start",
            "modes": ["normal"],
            "requires": {
                "plugins": list(spec["requires"]["plugins"]),
                "state": sorted(spec["state"].keys()),
            },
        },
        "scenes": scenes,
    }
