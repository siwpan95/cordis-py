"""最小 Web 页面（P7 骨架）：脚本输入 + EventSource 流式输出，零前端依赖。"""

PAGE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>dse host</title>
<style>
  body { font-family: system-ui, sans-serif; max-width: 780px; margin: 2rem auto; padding: 0 1rem; }
  textarea { width: 100%; height: 5rem; font-family: ui-monospace, monospace; }
  pre { background: #111; color: #ddd; padding: 1rem; min-height: 12rem; white-space: pre-wrap; }
  button { padding: .4rem 1rem; margin: .5rem 0; }
</style>
</head>
<body>
<h1>dse host</h1>
<p>输入脚本（逗号分隔，如 <code>1,2,quit</code>），流式查看同一内容包在宿主里的运行结果。</p>
<textarea id="script">1,1</textarea>
<button id="run">运行</button>
<pre id="out"></pre>
<script>
const out = document.getElementById("out");
document.getElementById("run").onclick = () => {
  out.textContent = "";
  const script = encodeURIComponent(document.getElementById("script").value);
  const es = new EventSource(`/events?script=${script}`);
  es.addEventListener("line", (e) => {
    out.textContent += JSON.parse(e.data).line + "\\n";
    out.scrollTop = out.scrollHeight;
  });
  es.addEventListener("end", (e) => {
    const data = JSON.parse(e.data);
    out.textContent += `\\n[会话结束] 最终场景: ${data.final_scene}\\n`;
    es.close();
  });
  es.addEventListener("error", () => es.close());
};
</script>
</body>
</html>
"""
