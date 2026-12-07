"""单文件 HTML 播放器导出（P7，对标 Twine 的单文件发布）。

把一个 normal 模式的场景工程导出为零依赖的单文件 HTML：内嵌场景字典 JSON +
浏览器端 JS 解释器（插值 / 条件选项 / extraText / onEnter / onExit / do 效果 /
加权随机 goto / @restart），双击即玩、可直接发 itch.io 或静态托管。

**能力边界（响亮告知，不静默降级）**：

- 非 normal 模式场景（battle / trade / diary / dialogue）由 Python 插件接管，
  浏览器端无插件运行时 —— 导出时逐条警告。0.7.0 起不再「到此为止」：
  按内容包声明的 ``onWin/onLose/onFlee/onEnd/onExit`` 生成「阅读版只读出口」，
  明确标注**不结算插件逻辑**，让读者能继续往下看而非卡死在半途。
  完整可玩入口仍是 Python 侧 ``dse play``。
- 条件表达式在浏览器端经「Python → JS 语法翻译 + Function 求值」执行：
  支持比较 / and-or-not / 算术 / 点路径与下标；不支持 ``//`` 整除与函数调用
  （引擎侧本来就不允许调用）。导出播放器**信任内容包表达式**（与 Twine 相同
  的信任模型），不要在导出工程里引用不可信内容包。
- 加权随机在浏览器端用 Math.random（无 seed 复现语义；seed 仅引擎侧有效）。
"""

from __future__ import annotations

import json
import re

from .modes import mode_block_key


def py_expr_to_js(expr: str) -> str:
    """把引擎的 Python 条件表达式翻译成 JS 等价式（白名单语法的子集直译）。"""
    s = str(expr)
    for py, js in (("True", "true"), ("False", "false"), ("None", "null"),
                   ("and", "&&"), ("or", "||")):
        s = re.sub(rf"\b{py}\b", js, s)
    s = re.sub(r"\bnot\s+", "!", s)  # "not x" → "!x"（吃掉原空格）
    if "//" in s:
        raise ValueError(f'表达式含 Python 整除 "//"，导出播放器不支持: {expr!r}')
    return s


#: 非 normal 模式 → (声明字段, 阅读版按钮文案)。只认内容包自己声明的流转目标，
#: 不猜测插件内部结算结果；没有声明就不给按钮，避免制造「假可玩」。
_MODE_EXIT_FIELDS: dict[str, tuple[tuple[str, str], ...]] = {
    "battle": (("onWin", "战斗·胜"), ("onLose", "战斗·败"), ("onFlee", "战斗·撤")),
    "trade": (("onEnd", "交易结束"),),
    "dialogue": (("onEnd", "谈话结束"),),
    "diary": (("onExit", "合上日记"),),
    "ai-dialogue": (("onEnd", "结束对话"), ("fallback", "AI 兜底")),
}


def mode_reading_exits(scenes: dict) -> dict[str, list[dict]]:
    """抽取非 normal 场景的「阅读版只读出口」：{场景ID: [{label, to}, ...]}。

    目标必须来自内容包声明（battle.onWin 等或场景自身 choice.goto），
    且是普通场景 ID（排除 @ 特殊目标）；同目标去重，保持声明顺序。
    """
    result: dict[str, list[dict]] = {}
    for scene_id, scene in scenes.items():
        if not isinstance(scene, dict):
            continue
        mode = scene.get("mode") or "normal"
        if mode == "normal":
            continue
        exits: list[dict] = []
        cfg = scene.get(mode_block_key(mode)) or {}
        if isinstance(cfg, dict):
            for key, label in _MODE_EXIT_FIELDS.get(mode, ()):
                target = cfg.get(key)
                if isinstance(target, str) and target and not target.startswith("@"):
                    exits.append({"label": label, "to": target})
        for choice in scene.get("choices") or []:
            if not isinstance(choice, dict):
                continue
            target = choice.get("goto")
            if isinstance(target, str) and target and not target.startswith("@"):
                exits.append({"label": str(choice.get("text") or "继续"), "to": target})
        seen: set[str] = set()
        unique: list[dict] = []
        for item in exits:
            if item["to"] in seen:
                continue
            seen.add(item["to"])
            unique.append(item)
        if unique:
            result[scene_id] = unique
    return result


def find_unsupported(scenes: dict) -> list[str]:
    """导出前静态扫描：返回 (mode 场景 / 不可译表达式) 警告列表。"""
    warnings: list[str] = []
    reading = mode_reading_exits(scenes)
    for scene_id, scene in scenes.items():
        if not isinstance(scene, dict):
            continue
        mode = scene.get("mode") or "normal"
        if mode != "normal":
            if scene_id in reading:
                warnings.append(
                    f"#{scene_id}: mode={mode} 浏览器端不结算插件逻辑，"
                    f"导出为「阅读版」只读出口（{len(reading[scene_id])} 条），不是可玩版"
                )
            else:
                warnings.append(
                    f"#{scene_id}: mode={mode} 浏览器端无插件接管，且无声明出口，将停留在此场景"
                )
        exprs = [c.get("if") for c in scene.get("choices") or [] if isinstance(c, dict)]
        exprs += [seg.get("if") for seg in scene.get("extraText") or [] if isinstance(seg, dict)]
        for expr in exprs:
            if expr:
                try:
                    py_expr_to_js(expr)
                except ValueError as exc:
                    warnings.append(f"#{scene_id}: {exc}")
    return warnings


_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
  body { max-width: 42em; margin: 2em auto; padding: 0 1em; background: #faf8f5;
         color: #2b2b2b; font-family: "Georgia", "Songti SC", serif; line-height: 1.8; }
  h1 { font-size: 1.3em; border-bottom: 1px solid #ccc; padding-bottom: .4em; }
  #text { white-space: pre-wrap; margin: 1.2em 0; }
  .choice { display: block; margin: .5em 0; padding: .6em 1em; background: #fff;
            border: 1px solid #d8d2c8; border-radius: 6px; cursor: pointer;
            text-align: left; font-size: 1em; font-family: inherit; width: 100%; }
  .choice:hover { background: #f0ebe2; border-color: #b8b0a0; }
  #ending { color: #888; font-style: italic; }
  footer { margin-top: 3em; font-size: .8em; color: #aaa; }
</style>
</head>
<body>
<h1 id="title"></h1>
<div id="text"></div>
<div id="choices"></div>
<div id="ending"></div>
<footer>dse-core 单文件导出 · 字典场景引擎</footer>
<script>
// 注：不能用 "use strict" —— strict 模式禁用 with，而条件表达式求值依赖 with(S) 作用域
const GAME = __DATA__;

let state = JSON.parse(JSON.stringify(GAME.initial));
let current = GAME.entry;
let pendingExit = null;
let callStack = [];   // P8 tunnels：{call: x} 压栈 / @return 弹栈
let history = [];     // P9 rollback：{scene, state} 快照栈（上限 50）

function getPath(path) {
  let obj = state;
  for (const key of String(path).split(".")) {
    if (obj === null || typeof obj !== "object" || !(key in obj)) return null;
    obj = obj[key];
  }
  return obj;
}
function setPath(path, value) {
  const keys = String(path).split(".");
  let obj = state;
  for (const key of keys.slice(0, -1)) {
    if (typeof obj[key] !== "object" || obj[key] === null) obj[key] = {};
    obj = obj[key];
  }
  obj[keys[keys.length - 1]] = value;
}
function applyEffects(effects) {
  if (!effects) return;
  for (const [path, value] of Object.entries(effects)) {
    if (path === "emit") {  // P8：浏览器端无插件宿主，事件记录日志即尽力而为
      console.info("[dse] emit:", value);
      continue;
    }
    const cur = getPath(path);
    const isNum = (v) => typeof v === "number";
    setPath(path, isNum(value) && isNum(cur) ? cur + value : value);
  }
}
// 0.7.0：与 Python 侧 state.bounds 同口径的数值护栏（max 可引用另一字段路径）
function clampState() {
  for (const [path, spec] of Object.entries(GAME.bounds || {})) {
    const cur = getPath(path);
    if (typeof cur !== "number") continue;
    const lo = typeof spec.min === "number" ? spec.min : null;
    let hi = typeof spec.max === "number" ? spec.max
             : (typeof spec.max === "string" ? getPath(spec.max) : null);
    let v = cur;
    if (lo !== null) v = Math.max(v, lo);
    if (hi !== null && typeof hi === "number") v = Math.min(v, hi);
    if (v !== cur) setPath(path, v);
  }
}
// 0.7.0：与 Python 侧 state.fatal 同口径的失败分支（条件表达式同源）
function fatalTarget() {
  for (const rule of (GAME.fatal || [])) {
    if (rule.when && rule.goto && checkExpr(rule.when)) return rule.goto;
  }
  return null;
}
function interpolate(text) {
  return String(text == null ? "" : text).replace(/\\{([\\w.$]+)\\}/g, (m, p) => {
    const v = getPath(p);
    return v === null || v === undefined ? m : String(v);
  });
}
function checkExpr(expr) {
  if (!expr) return true;
  try {
    return !!(new Function("S", "with(S){ return (" + expr + "); }"))(state);
  } catch (e) { console.warn("条件求值失败:", expr, e); return false; }
}
function pickWeighted(options) {
  const total = options.reduce((s, o) => s + (o.weight || 1), 0);
  let pick = Math.random() * total;
  for (const o of options) { pick -= (o.weight || 1); if (pick < 0) return o.to; }
  return options[options.length - 1].to;
}

function render() {
  // P9 rollback 快照：抢在一切状态变更之前（与引擎 0a 口径一致）
  history.push({ scene: current, state: JSON.parse(JSON.stringify(state)) });
  if (history.length > 50) history.shift();

  if (pendingExit !== null) {           // 旧场景 onExit 结算
    const old = GAME.scenes[pendingExit];
    pendingExit = null;
    if (old) applyEffects(old.onExit);
  }
  clampState();                          // 0.7.0：结算后统一钳制
  const fatal = fatalTarget();           // 0.7.0：失败分支，进入下一场景之前改道
  if (fatal && fatal !== current) { current = fatal; pendingExit = null; }
  const scene = GAME.scenes[current];
  if (!scene) { document.getElementById("text").textContent = "（场景缺失: " + current + "）"; return; }
  // P8：visits 内建计数（先于 onEnter，与引擎口径一致）
  state.visits = state.visits || {};
  state.visits[current] = (typeof state.visits[current] === "number" ? state.visits[current] : 0) + 1;
  applyEffects(scene.onEnter);
  clampState();                          // 0.7.0：onEnter 效果也要过护栏

  const mode = scene.mode || "normal";
  // P9 文本变体：cycle 按 visits 轮转，shuffle 随机（进入即渲染一体，无重绘闪烁问题）
  let text = scene.text || "";
  if (Array.isArray(scene.variants) && scene.variants.length > 0) {
    if (scene.variantMode === "cycle") {
      text = scene.variants[(state.visits[current] - 1) % scene.variants.length];
    } else {
      text = scene.variants[Math.floor(Math.random() * scene.variants.length)];
    }
  }
  for (const seg of scene.extraText || []) {
    if (checkExpr(seg.if)) text += "\\n" + (seg.text || "");
  }
  document.getElementById("title").textContent = interpolate(scene.title || current);
  document.getElementById("text").textContent = interpolate(text);

  const box = document.getElementById("choices");
  box.innerHTML = "";
  document.getElementById("ending").textContent = "";

  if (mode !== "normal") {
    const exits = (GAME.readingExits || {})[current] || [];
    document.getElementById("ending").textContent =
      "（阅读版：此场景使用 " + mode + " 模式，浏览器端不结算插件逻辑；"
      + "下列出口只用于继续阅读，不代表战斗/交易/谈判的真实结果）";
    exits.forEach((e) => {
      const btn = document.createElement("button");
      btn.className = "choice";
      btn.textContent = "「阅读版」" + e.label + " →";
      btn.onclick = () => { pendingExit = current; current = e.to; render(); };
      box.appendChild(btn);
    });
    addRestart(box);
    addRollback(box);
    return;
  }
  const onceSeen = new Set(state.onceSeen || []);
  // P8：保留原始序号（once 缺省键 = 场景#原始序号），过滤后不能丢
  const choices = (scene.choices || [])
    .map((c, i) => ({ c, i }))
    .filter(({ c, i }) => checkExpr(c.if)
      && !(c.once && onceSeen.has(typeof c.once === "string" ? c.once : current + "#" + i)));
  if (choices.length === 0) {
    document.getElementById("ending").textContent = "（完）";
    addRestart(box);
    addRollback(box);
    return;
  }
  choices.forEach(({ c: choice, i: origIndex }) => {
    const btn = document.createElement("button");
    btn.className = "choice";
    btn.textContent = interpolate(choice.text);
    btn.onclick = () => {
      applyEffects(choice.do);
      clampState();                    // 0.7.0：do 效果也要过护栏
      if (choice.once) {
        const key = typeof choice.once === "string" ? choice.once : current + "#" + origIndex;
        state.onceSeen = state.onceSeen || [];
        if (!state.onceSeen.includes(key)) state.onceSeen.push(key);
      }
      let goto = choice.goto;
      if (Array.isArray(goto)) goto = pickWeighted(goto);
      if (goto && typeof goto === "object") {  // P8 tunnels：{call: x} 压栈
        callStack.push(current);
        goto = goto.call;
      }
      if (goto === "@restart") {
        state = JSON.parse(JSON.stringify(GAME.initial));
        callStack = [];
        current = GAME.entry;
      } else if (goto === "@return") {
        if (callStack.length === 0) {
          document.getElementById("ending").textContent = "（@return 调用栈为空 —— 内容错误）";
          return;
        }
        pendingExit = current;
        current = callStack.pop();
      } else if (typeof goto === "string" && goto.startsWith("@loop:")) {
        callStack = [];
        current = goto.slice(6);
      } else if (typeof goto === "string") {
        pendingExit = current;
        current = goto;
      }
      render();
    };
    box.appendChild(btn);
  });
  addRollback(box);
}
function addRestart(box) {
  const btn = document.createElement("button");
  btn.className = "choice";
  btn.textContent = "再来一次";
  btn.onclick = () => {
    state = JSON.parse(JSON.stringify(GAME.initial));
    pendingExit = null;
    callStack = [];
    history = [];
    current = GAME.entry;
    render();
  };
  box.appendChild(btn);
}
// P9 rollback：有多于一个历史点时提供回滚入口（Ren'Py 式时间回溯）
function addRollback(box) {
  if (history.length < 2) return;
  const btn = document.createElement("button");
  btn.className = "choice";
  btn.textContent = "↩ 回滚一步";
  btn.onclick = () => {
    history.pop();                    // 弹掉当前场景快照
    const top = history[history.length - 1];
    state = JSON.parse(JSON.stringify(top.state));
    pendingExit = null;
    callStack = [];
    current = top.scene;
    render();
  };
  box.appendChild(btn);
}
render();
</script>
</body>
</html>
"""


_AI_PANEL = """
<section id="ai-panel" style="margin-top:2rem;border-top:1px solid #444;padding-top:1rem">
  <h3>AI 续写（可选）</h3>
  <p style="font-size:.9em;color:#aaa">
    密钥只保存在本页内存，<b>不写入文件</b>；AI 只产文本，<b>不参与场景流转</b>。
    无 key / 端点不可用时自动降级为静态阅读。
  </p>
  <input id="ai-endpoint" placeholder="http://127.0.0.1:8010/v1" style="width:100%;margin:.2rem 0">
  <input id="ai-model" placeholder="model（如 hf-local-4b）" style="width:100%;margin:.2rem 0">
  <input id="ai-key" type="password" placeholder="API key（可留空）" style="width:100%;margin:.2rem 0">
  <textarea id="ai-prompt" style="width:100%;height:4rem;margin:.2rem 0">续写当前场景，2-3 句，留悬念。</textarea>
  <button onclick="aiGenerate()">生成</button>
  <pre id="ai-out" style="white-space:pre-wrap;color:#ddd"></pre>
</section>
<script>
async function aiGenerate() {
  const endpoint = (document.getElementById('ai-endpoint').value || '').replace(/\\/$/, '');
  const key = document.getElementById('ai-key').value;
  const model = document.getElementById('ai-model').value || 'dse-ai';
  const prompt = document.getElementById('ai-prompt').value;
  const out = document.getElementById('ai-out');
  if (!endpoint) { out.textContent = '（未填端点，保持静态阅读）'; return; }
  out.textContent = '生成中…';
  try {
    const response = await fetch(endpoint + '/chat/completions', {
      method: 'POST',
      headers: Object.assign({'Content-Type': 'application/json'},
                             key ? {'Authorization': 'Bearer ' + key} : {}),
      body: JSON.stringify({model: model, messages: [{role: 'user', content: prompt}],
                            temperature: 0.8, stream: false})
    });
    if (!response.ok) throw new Error('HTTP ' + response.status);
    const data = await response.json();
    out.textContent = (data.choices && data.choices[0] && data.choices[0].message
                       && data.choices[0].message.content) || '（空响应）';
  } catch (error) {
    out.textContent = '（AI 不可用，已降级为静态阅读：' + error.message + '）';
  }
}
</script>
"""


def render_html(scenes: dict, entry: str, initial: dict, title: str = "字典场景引擎",
                *, bounds: dict | None = None, fatal: list | None = None,
                ai: bool = False) -> str:
    """生成单文件 HTML 播放器文本。

    0.7.0：``bounds`` / ``fatal`` 来自 dse.yml 的 state 插件配置，内嵌进播放器，
    让阅读版与 Python 侧共用同一套数值护栏与失败分支口径。不可译的 fatal 条件
    保守置为 false（宁可不触发，也不在阅读版里制造虚假死亡）。
    """
    fatal_js: list[dict] = []
    for rule in fatal or []:
        if not (isinstance(rule, dict) and rule.get("when") and rule.get("goto")):
            continue
        try:
            when = py_expr_to_js(str(rule["when"]))
        except ValueError:
            when = "false"
        fatal_js.append({"when": when, "goto": str(rule["goto"])})
    data = {
        "scenes": scenes,
        "entry": entry,
        "initial": initial or {},
        "bounds": bounds or {},
        "fatal": fatal_js,
        "readingExits": mode_reading_exits(scenes),
    }
    payload = json.dumps(data, ensure_ascii=False)
    html = _TEMPLATE.replace("__TITLE__", str(title)).replace("__DATA__", payload)
    if ai:
        # 默认导出保持零依赖静态版；--ai 只追加一个可选面板，不改变场景/流转数据
        html = html.replace("</body>", _AI_PANEL + "</body>")
    return html
